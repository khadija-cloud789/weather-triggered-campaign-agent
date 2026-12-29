"""Thread-safe bounded in-memory session store with revisions, audit log, and receipts (P3)."""

from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from app.data_loader import ForecastEvent, MerchantPolicy

DEFAULT_TTL_SECONDS = 3600
DEFAULT_MAX_SESSIONS = 200


class SessionError(ValueError):
    """Base error for session lookups and state conflicts."""

    def __init__(self, message: str, code: str = "SESSION_ERROR", status_code: int = 400, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.details = details or {}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class CampaignSession:
    session_id: str
    revision: int
    policy: MerchantPolicy
    forecast: ForecastEvent
    created_at: float
    updated_at: float
    expires_at: float
    rejected_ids: set[str] = field(default_factory=set)
    rejection_notes: list[dict[str, Any]] = field(default_factory=list)
    force_revised: bool = False
    pending_decision: dict[str, Any] | None = None
    last_segments: dict[str, Any] | None = None
    last_evaluation: dict[str, Any] | None = None
    last_segments_condition: str | None = None
    previous_snapshot: dict[str, Any] | None = None
    change_summary: dict[str, Any] | None = None
    receipts: list[dict[str, Any]] = field(default_factory=list)
    timeline: list[dict[str, Any]] = field(default_factory=list)
    last_tool_receipts: list[dict[str, Any]] = field(default_factory=list)
    objective: str = "balanced"  # balanced | maximize_profit | grow_volume
    target_segment_override: str | None = None
    assistant_history: list[dict[str, Any]] = field(default_factory=list)

    def add_event(self, event_type: str, title: str, detail: str, metadata: dict[str, Any] | None = None) -> None:
        self.timeline.append(
            {
                "id": f"evt-{len(self.timeline) + 1:03d}",
                "timestamp": utc_now_iso(),
                "revision": self.revision,
                "type": event_type,
                "title": title,
                "detail": detail,
                "metadata": metadata or {},
            }
        )
        # Keep timeline bounded
        if len(self.timeline) > 100:
            self.timeline = self.timeline[-100:]

    def snapshot_summary(self) -> dict[str, Any]:
        winner_seg = (self.last_segments or {}).get("winner")
        winner_offer = (self.last_evaluation or {}).get("winner")
        return {
            "revision": self.revision,
            "forecast": self.forecast.to_dict(),
            "policy": self.policy.to_dict(),
            "target_group_id": winner_seg["group_id"] if winner_seg else None,
            "target_group_label": winner_seg["label"] if winner_seg else None,
            "offer_id": winner_offer["candidate_id"] if winner_offer else None,
            "offer_name": winner_offer["name"] if winner_offer else None,
            "offer_discount_pct": winner_offer["discount_pct"] if winner_offer else None,
            "offer_reach": winner_offer["reachable_customers"] if winner_offer else None,
            "offer_reserve_pkr": winner_offer["capped_reserve_pkr"] if winner_offer else None,
            "offer_margin_pct": winner_offer["margin_pct"] if winner_offer else None,
            "offer_expected_contribution_pkr": winner_offer["expected_contribution_pkr"] if winner_offer else None,
            "status": (self.last_evaluation or {}).get("status"),
            "rejected_ids": sorted(self.rejected_ids),
        }

    def mark_active_receipts_historical(self, reason: str) -> None:
        for r in self.receipts:
            if r.get("state") == "active_simulated":
                r["state"] = "historical"
                r["superseded_at_revision"] = self.revision
                r["superseded_reason"] = reason

    def invalidate_pending(self, reason: str) -> None:
        self.previous_snapshot = self.snapshot_summary()
        self.pending_decision = None
        self.mark_active_receipts_historical(reason)


class SessionStore:
    """Bounded thread-safe in-memory session store (single-process demo design)."""

    def __init__(self, ttl_seconds: int = DEFAULT_TTL_SECONDS, max_sessions: int = DEFAULT_MAX_SESSIONS):
        self._ttl = ttl_seconds
        self._max_sessions = max_sessions
        self._lock = threading.RLock()
        self._sessions: dict[str, CampaignSession] = {}

    def _evict_expired_locked(self, now: float) -> None:
        expired = [sid for sid, s in self._sessions.items() if s.expires_at <= now]
        for sid in expired:
            del self._sessions[sid]
        while len(self._sessions) >= self._max_sessions:
            oldest_id = min(self._sessions.items(), key=lambda item: item[1].updated_at)[0]
            del self._sessions[oldest_id]

    def create(self, policy: MerchantPolicy, forecast: ForecastEvent, session_id: str | None = None) -> CampaignSession:
        with self._lock:
            now = time.time()
            self._evict_expired_locked(now)
            sid = session_id or secrets.token_urlsafe(16)
            session = CampaignSession(
                session_id=sid,
                revision=1,
                policy=policy,
                forecast=forecast,
                created_at=now,
                updated_at=now,
                expires_at=now + self._ttl,
            )
            session.add_event(
                "session_created",
                "Session initialized",
                f"Loaded baseline {forecast.condition} forecast for {forecast.date} ({forecast.temp_c}°C) and merchant limits.",
                {"budget_pkr": str(policy.budget_pkr), "max_discount_pct": str(policy.max_discount_pct)},
            )
            self._sessions[sid] = session
            return session

    def get(self, session_id: str) -> CampaignSession:
        if not session_id or not isinstance(session_id, str):
            raise SessionError("Missing session_id.", code="MISSING_SESSION", status_code=400)
        with self._lock:
            now = time.time()
            session = self._sessions.get(session_id)
            if session is None:
                raise SessionError(
                    "Session not found or cleared after server restart. Reset to start a fresh session.",
                    code="SESSION_EXPIRED",
                    status_code=404,
                )
            if session.expires_at <= now:
                del self._sessions[session_id]
                raise SessionError(
                    "Session expired. Reset to start a fresh session.",
                    code="SESSION_EXPIRED",
                    status_code=410,
                )
            session.updated_at = now
            session.expires_at = now + self._ttl
            return session

    def expire_now(self, session_id: str) -> None:
        """Force-expire a session (used by tests and expired-session UI demo)."""
        with self._lock:
            session = self._sessions.get(session_id)
            if session:
                session.expires_at = time.time() - 1

    def lock(self) -> threading.RLock:
        return self._lock

    def reset(self, session_id: str | None, policy: MerchantPolicy, forecast: ForecastEvent) -> CampaignSession:
        with self._lock:
            if session_id and session_id in self._sessions:
                del self._sessions[session_id]
            return self.create(policy=policy, forecast=forecast, session_id=session_id if session_id else None)

    def apply_forecast_change(self, session: CampaignSession, new_forecast: ForecastEvent) -> dict[str, Any]:
        with self._lock:
            old_forecast = session.forecast
            if new_forecast.date != old_forecast.date:
                raise SessionError(
                    f"Replacement forecast date {new_forecast.date} does not match active target date {old_forecast.date}.",
                    code="FORECAST_DATE_MISMATCH",
                    status_code=400,
                )
            session.invalidate_pending(f"Forecast changed from {old_forecast.condition} to {new_forecast.condition}.")
            session.revision += 1
            session.forecast = new_forecast
            # Invalidate weather-specific segment cache so audience & menu refresh
            session.last_segments = None
            session.last_segments_condition = None
            session.last_evaluation = None
            # Keep active policy limits and any rejected IDs from the same session
            # Note: weather change switches menu so old menu IDs naturally do not match new condition
            session.force_revised = False
            session.updated_at = time.time()
            diff = {
                "type": "forecast_changed",
                "before_condition": old_forecast.condition,
                "after_condition": new_forecast.condition,
                "before_temp_c": old_forecast.temp_c,
                "after_temp_c": new_forecast.temp_c,
                "date": new_forecast.date,
                "preserved_limits": {
                    "budget_pkr": str(session.policy.budget_pkr),
                    "max_discount_pct": str(session.policy.max_discount_pct),
                    "min_margin_pct": str(session.policy.min_margin_pct),
                },
            }
            session.change_summary = diff
            session.add_event(
                "forecast_changed",
                f"Forecast changed: {old_forecast.condition.title()} → {new_forecast.condition.title()}",
                f"Same target date {new_forecast.date}; temperature {old_forecast.temp_c}°C → {new_forecast.temp_c}°C. Stale recommendation invalidated; limits preserved.",
                diff,
            )
            return diff

    def apply_rejection(
        self,
        session: CampaignSession,
        reason: str,
        rejected_candidate_ids: list[str],
        new_policy: MerchantPolicy,
    ) -> dict[str, Any]:
        with self._lock:
            old_policy = session.policy
            session.invalidate_pending("Merchant rejected proposal and updated constraints.")
            session.revision += 1
            for cid in rejected_candidate_ids:
                if cid and isinstance(cid, str):
                    session.rejected_ids.add(cid.strip())
            session.policy = new_policy
            session.force_revised = True
            session.last_evaluation = None
            note_entry = {
                "revision": session.revision,
                "timestamp": utc_now_iso(),
                "reason": reason.strip()[:300] or "Merchant requested tighter limits and revised alternatives.",
                "rejected_ids": list(rejected_candidate_ids),
            }
            session.rejection_notes.append(note_entry)
            session.updated_at = time.time()
            diff = {
                "type": "rejected_and_revised",
                "reason": note_entry["reason"],
                "rejected_ids": sorted(session.rejected_ids),
                "before_budget_pkr": str(old_policy.budget_pkr),
                "after_budget_pkr": str(new_policy.budget_pkr),
                "before_max_discount_pct": str(old_policy.max_discount_pct),
                "after_max_discount_pct": str(new_policy.max_discount_pct),
                "before_min_margin_pct": str(old_policy.min_margin_pct),
                "after_min_margin_pct": str(new_policy.min_margin_pct),
            }
            session.change_summary = diff
            session.add_event(
                "rejected",
                "Proposal rejected — replanning",
                f"Reason: {note_entry['reason']}. Budget {old_policy.budget_pkr} → {new_policy.budget_pkr} PKR; discount cap {old_policy.max_discount_pct}% → {new_policy.max_discount_pct}%.",
                diff,
            )
            return diff

    def update_limits(
        self,
        session: CampaignSession,
        new_policy: MerchantPolicy,
        label: str = "Limits updated",
        objective: str | None = None,
        target_segment_override: str | None = None,
        update_segment_override: bool = False,
    ) -> dict[str, Any]:
        with self._lock:
            old_policy = session.policy
            old_objective = session.objective
            session.invalidate_pending("Merchant updated policy limits.")
            session.revision += 1
            session.policy = new_policy
            if objective is not None:
                session.objective = objective
            if update_segment_override:
                session.target_segment_override = target_segment_override
            session.last_evaluation = None
            session.updated_at = time.time()
            diff = {
                "type": "limits_updated",
                "before_budget_pkr": str(old_policy.budget_pkr),
                "after_budget_pkr": str(new_policy.budget_pkr),
                "before_max_discount_pct": str(old_policy.max_discount_pct),
                "after_max_discount_pct": str(new_policy.max_discount_pct),
                "before_min_margin_pct": str(old_policy.min_margin_pct),
                "after_min_margin_pct": str(new_policy.min_margin_pct),
                "before_objective": old_objective,
                "after_objective": session.objective,
            }
            session.change_summary = diff
            session.add_event(
                "limits_updated",
                label,
                f"Budget {old_policy.budget_pkr} → {new_policy.budget_pkr} PKR; discount cap {old_policy.max_discount_pct}% → {new_policy.max_discount_pct}%; min margin {old_policy.min_margin_pct}% → {new_policy.min_margin_pct}%; objective: {session.objective}.",
                diff,
            )
            return diff

    def record_approval(
        self,
        session: CampaignSession,
        candidate_id: str,
        expected_revision: int,
        verified_offer: dict[str, Any],
        target_group_label: str,
    ) -> tuple[dict[str, Any], bool]:
        """Record exactly one simulated receipt for a valid revision + offer.

        Returns (receipt, created_new). Raises SessionError on stale or ineligible requests.
        """
        with self._lock:
            if expected_revision != session.revision:
                raise SessionError(
                    f"Stale revision {expected_revision}. Active revision is {session.revision}. Re-analyze before approving.",
                    code="STALE_REVISION",
                    status_code=409,
                )

            # Duplicate / repeated approval click check
            for existing in session.receipts:
                if existing["revision"] == session.revision and existing["candidate_id"] == candidate_id:
                    return existing, False

            if not session.pending_decision or session.pending_decision.get("revision") != session.revision:
                raise SessionError(
                    "No current pending recommendation for this revision.",
                    code="NO_PENDING_DECISION",
                    status_code=409,
                )

            if session.pending_decision.get("candidate_id") != candidate_id:
                # Allow approving another FEASIBLE candidate from the current evaluation only if explicitly verified
                eval_offers = (session.last_evaluation or {}).get("offers", [])
                match = next((o for o in eval_offers if o["candidate_id"] == candidate_id and o["feasible"]), None)
                if not match:
                    raise SessionError(
                        f"Candidate '{candidate_id}' is not feasible or does not belong to revision {session.revision}.",
                        code="INVALID_CANDIDATE",
                        status_code=409,
                    )
                verified_offer = match

            if not verified_offer.get("feasible"):
                raise SessionError(
                    "Cannot approve an infeasible or blocked offer.",
                    code="INFEASIBLE_OFFER",
                    status_code=409,
                )

            if candidate_id in session.rejected_ids:
                raise SessionError(
                    "Cannot approve a previously rejected offer.",
                    code="REJECTED_OFFER",
                    status_code=409,
                )

            # Defensive reserve check
            if Decimal(verified_offer["capped_reserve_pkr"]) > session.policy.budget_pkr:
                raise SessionError(
                    "Offer reserve exceeds current merchant budget.",
                    code="RESERVE_EXCEEDS_BUDGET",
                    status_code=409,
                )

            receipt = {
                "receipt_id": f"SIM-{session.session_id[:6].upper()}-R{session.revision}-{len(session.receipts) + 1:02d}",
                "session_id": session.session_id,
                "revision": session.revision,
                "state": "active_simulated",
                "simulation_only": True,
                "external_sends": 0,
                "approved_at": utc_now_iso(),
                "forecast": session.forecast.to_dict(),
                "target_group_id": (session.last_evaluation or {}).get("target_group_id"),
                "target_group_label": target_group_label,
                "candidate_id": verified_offer["candidate_id"],
                "offer_name": verified_offer["name"],
                "discount_pct": verified_offer["discount_pct"],
                "coupon_count": verified_offer["reachable_customers"],
                "full_audience_count": verified_offer["full_audience_count"],
                "reserved_budget_pkr": verified_offer["capped_reserve_pkr"],
                "budget_limit_pkr": str(session.policy.budget_pkr),
                "margin_pct": verified_offer["margin_pct"],
                "expected_contribution_pkr": verified_offer["expected_contribution_pkr"],
                "evidence_id": verified_offer["evidence_id"],
                "mode": session.pending_decision.get("mode", "local_fallback"),
                "note": "In-app simulation receipt only. Zero SMS, emails, coupons, or payments were sent.",
            }
            session.receipts.append(receipt)
            session.updated_at = time.time()
            session.add_event(
                "approved_simulation",
                f"Approved simulation: {verified_offer['name']}",
                f"Receipt {receipt['receipt_id']} issued for {receipt['coupon_count']} coupons (Rs {receipt['reserved_budget_pkr']} reserved). Zero external sends.",
                {"receipt_id": receipt["receipt_id"], "candidate_id": candidate_id, "external_sends": 0},
            )
            return receipt, True
