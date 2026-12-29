"""Flask web server and REST API for Weather-Triggered AIOps Campaign Agent (P4)."""

from __future__ import annotations

import csv
import io
import os
import threading
import time
from collections import defaultdict, deque
from dataclasses import replace
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from flask import Flask, Response, jsonify, render_template, request

from app.agent import generate_promo_copy, get_gemini_config, run_assistant_chat, run_decision_agent
from app.data_loader import (
    DataValidationError,
    get_segment_drilldown,
    load_dataset,
    validate_policy,
)
from app.engine import build_campaign_preview
from app.session_store import CampaignSession, SessionError, SessionStore

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = BASE_DIR / "data"


class SlidingWindowRateLimiter:
    """Simple thread-safe rate limiter for public demo endpoints."""

    def __init__(self, max_requests: int = 40, window_seconds: int = 60):
        self._max = max_requests
        self._window = window_seconds
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.time()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > self._window:
                q.popleft()
            if len(q) >= self._max:
                return False
            q.append(now)
            return True


def _parse_dec(raw: Any, field: str) -> Decimal:
    if isinstance(raw, bool) or raw is None or str(raw).strip() == "":
        raise DataValidationError(f"Invalid value for {field}.", code="INVALID_NUMBER")
    try:
        d = Decimal(str(raw).strip())
    except (InvalidOperation, ValueError) as exc:
        raise DataValidationError(f"Invalid value for {field}: {raw!r}", code="INVALID_NUMBER") from exc
    if not d.is_finite():
        raise DataValidationError(f"Non-finite value for {field}.", code="INVALID_NUMBER")
    return d


def _serialize_session(session: CampaignSession, dataset_digest: str) -> dict[str, Any]:
    gcfg = get_gemini_config()
    pending = session.pending_decision
    if pending:
        mode = pending["mode"]
        mode_label = pending["mode_label"]
    else:
        mode = "ready"
        mode_label = "Ready to analyze"
    ev = session.last_evaluation or {}
    preview = build_campaign_preview(
        winner=ev.get("winner"),
        forecast=session.forecast.to_dict(),
        target_label=ev.get("target_group_label") or "Weather-matched buyers",
        receipts=session.receipts,
        revision=session.revision,
        no_campaign=bool(ev.get("no_campaign_recommended")),
    ) if ev else None
    return {
        "session_id": session.session_id,
        "revision": session.revision,
        "mode": mode,
        "mode_label": mode_label,
        "fallback_reason": pending.get("fallback_reason") if pending else None,
        "objective": session.objective,
        "target_segment_override": session.target_segment_override,
        "decision": pending,
        "forecast": session.forecast.to_dict(),
        "policy": session.policy.to_dict(),
        "segments": session.last_segments,
        "evaluation": session.last_evaluation,
        "campaign_preview": preview,
        "tool_receipts": list(session.last_tool_receipts),
        "change_summary": session.change_summary,
        "previous_snapshot": session.previous_snapshot,
        "receipts": list(session.receipts),
        "timeline": list(session.timeline),
        "assistant_history": list(session.assistant_history[-20:]),
        "rejected_ids": sorted(session.rejected_ids),
        "fixture_digest": dataset_digest,
        "gemini_config": {
            "sdk_installed": gcfg["sdk_installed"],
            "project_configured": bool(gcfg["project"]),
            "location": gcfg["location"],
            "model": gcfg["model"],
        },
    }


def _same_origin_allowed() -> bool:
    """Reject cross-site state-changing POST requests when Origin or Referer is supplied."""
    origin = request.headers.get("Origin")
    referer = request.headers.get("Referer")
    host = request.host.split(":")[0].lower()
    host_full = request.host.lower()
    if origin:
        parsed = urlparse(origin)
        if parsed.netloc.lower() != host_full and (parsed.hostname or "").lower() != host:
            return False
    elif referer:
        parsed = urlparse(referer)
        if parsed.netloc.lower() != host_full and (parsed.hostname or "").lower() != host:
            return False
    return True


def create_app(
    data_dir: Path | str | None = None,
    model_step_fn=None,
    rate_limit_max: int = 60,
) -> Flask:
    """Application factory so tests can inject temp fixtures or fake model adapters."""
    app = Flask(
        __name__,
        template_folder=str(Path(__file__).resolve().parent / "templates"),
        static_folder=str(Path(__file__).resolve().parent / "static"),
    )
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024  # 64 KB payload cap
    app.config["JSON_SORT_KEYS"] = False

    resolved_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    dataset = load_dataset(resolved_dir)
    store = SessionStore()
    limiter = SlidingWindowRateLimiter(max_requests=rate_limit_max, window_seconds=60)

    app.extensions["dataset"] = dataset
    app.extensions["store"] = store
    app.extensions["model_step_fn"] = model_step_fn

    @app.after_request
    def add_security_headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self'; "
            "img-src 'self' data:; "
            "connect-src 'self'; "
            "base-uri 'self'; "
            "form-action 'self'; "
            "frame-ancestors 'none'"
        )
        return resp

    def _require_same_origin():
        if not _same_origin_allowed():
            return jsonify({"error": "Cross-origin state change blocked.", "code": "CROSS_ORIGIN_BLOCKED"}), 403
        return None

    def _get_json_body() -> dict[str, Any]:
        body = request.get_json(silent=True)
        if body is None:
            return {}
        if not isinstance(body, dict):
            raise DataValidationError("Request body must be a JSON object.", code="INVALID_JSON")
        return body

    def _check_rate_limit(session_key: str):
        client_ip = request.headers.get("X-Forwarded-For", request.remote_addr or "local").split(",")[0].strip()
        if not limiter.allow(f"{client_ip}:{session_key}"):
            return jsonify({"error": "Too many requests. Please wait a moment and retry.", "code": "RATE_LIMITED"}), 429
        return None

    @app.errorhandler(SessionError)
    def handle_session_error(exc: SessionError):
        return jsonify({"error": str(exc), "code": exc.code, **exc.details}), exc.status_code

    @app.errorhandler(DataValidationError)
    def handle_validation_error(exc: DataValidationError):
        return jsonify({"error": str(exc), "code": exc.code, **exc.details}), 400

    @app.errorhandler(413)
    def handle_payload_too_large(_exc):
        return jsonify({"error": "Request payload exceeds 64 KB limit.", "code": "PAYLOAD_TOO_LARGE"}), 413

    @app.route("/healthz", methods=["GET"])
    def healthz():
        gcfg = get_gemini_config()
        return jsonify(
            {
                "status": "ok",
                "merchant_id": dataset.policy.merchant_id,
                "merchant_name": dataset.policy.merchant_name,
                "customers": len(dataset.customers_by_id),
                "sales": len(dataset.sales),
                "history_days": len(dataset.history),
                "fixture_digest": dataset.fixture_digest,
                "gemini_configured": gcfg["configured"],
                "gemini_sdk_installed": gcfg["sdk_installed"],
                "gemini_model": gcfg["model"],
            }
        )

    @app.route("/favicon.ico", methods=["GET"])
    def favicon():
        return Response(status=204)

    @app.route("/", methods=["GET"])
    def index():
        return render_template("index.html", merchant_name=dataset.policy.merchant_name)

    @app.route("/api/state", methods=["GET"])
    def api_state():
        sid = request.args.get("session_id", "").strip()
        if sid:
            session = store.get(sid)
        else:
            session = store.create(dataset.policy, dataset.forecast)
        return jsonify(_serialize_session(session, dataset.fixture_digest))

    @app.route("/api/drilldown", methods=["GET"])
    def api_drilldown():
        sid = request.args.get("session_id", "").strip()
        session = store.get(sid)
        group_id = request.args.get("group_id", "").strip()
        try:
            limit = int(request.args.get("limit", "25"))
            offset = int(request.args.get("offset", "0"))
        except ValueError as exc:
            raise DataValidationError("limit and offset must be integers.", code="INVALID_NUMBER") from exc
        data = get_segment_drilldown(
            dataset=dataset,
            forecast_condition=session.forecast.condition,
            group_id=group_id,
            limit=limit,
            offset=offset,
        )
        return jsonify(data)

    @app.route("/api/analyze", methods=["POST"])
    def api_analyze():
        blocked = _require_same_origin()
        if blocked:
            return blocked
        body = _get_json_body()
        sid = str(body.get("session_id") or "").strip()
        rl = _check_rate_limit(sid or "new")
        if rl:
            return rl
        session = store.get(sid) if sid else store.create(dataset.policy, dataset.forecast)
        simulate_timeout = bool(body.get("simulate_timeout", False))
        with store.lock():
            run_decision_agent(
                dataset=dataset,
                session=session,
                model_step_fn=app.extensions["model_step_fn"],
                simulate_timeout=simulate_timeout,
            )
            payload = _serialize_session(session, dataset.fixture_digest)
        return jsonify(payload)

    @app.route("/api/forecast", methods=["POST"])
    def api_forecast():
        blocked = _require_same_origin()
        if blocked:
            return blocked
        body = _get_json_body()
        sid = str(body.get("session_id") or "").strip()
        rl = _check_rate_limit(sid)
        if rl:
            return rl
        session = store.get(sid)
        target = str(body.get("event") or "toggle").strip().lower()
        if target == "replacement" or (target == "toggle" and session.forecast.condition == dataset.forecast.condition):
            new_evt = dataset.replacement
        elif target == "baseline" or (target == "toggle" and session.forecast.condition != dataset.forecast.condition):
            new_evt = dataset.forecast
        else:
            raise DataValidationError("event must be 'toggle', 'replacement', or 'baseline'.", code="INVALID_EVENT")

        with store.lock():
            store.apply_forecast_change(session, new_evt)
            run_decision_agent(
                dataset=dataset,
                session=session,
                model_step_fn=app.extensions["model_step_fn"],
                simulate_timeout=bool(body.get("simulate_timeout", False)),
            )
            payload = _serialize_session(session, dataset.fixture_digest)
        return jsonify(payload)

    @app.route("/api/reject", methods=["POST"])
    def api_reject():
        blocked = _require_same_origin()
        if blocked:
            return blocked
        body = _get_json_body()
        sid = str(body.get("session_id") or "").strip()
        rl = _check_rate_limit(sid)
        if rl:
            return rl
        session = store.get(sid)

        reason = str(body.get("reason") or "Rejected by merchant — apply tighter limits.").strip()
        rejected_in = body.get("candidate_ids")
        if rejected_in is None:
            # Reject current active original/pending offers so fresh alternatives are generated
            curr_eval = session.last_evaluation or {}
            rejected_ids = [o["candidate_id"] for o in curr_eval.get("offers", [])]
            if not rejected_ids and session.pending_decision and session.pending_decision.get("candidate_id"):
                rejected_ids = [session.pending_decision["candidate_id"]]
        elif isinstance(rejected_in, list):
            rejected_ids = [str(x).strip() for x in rejected_in if str(x).strip()]
        else:
            raise DataValidationError("candidate_ids must be a list.", code="INVALID_SCHEMA")

        # Validate updated policy limits while preserving unchanged fields
        cur = session.policy.to_dict()
        updated_raw = {
            **cur,
            "budget_pkr": str(_parse_dec(body["budget_pkr"], "budget_pkr")) if "budget_pkr" in body else cur["budget_pkr"],
            "max_discount_pct": (
                str(_parse_dec(body["max_discount_pct"], "max_discount_pct"))
                if "max_discount_pct" in body
                else cur["max_discount_pct"]
            ),
            "min_margin_pct": (
                str(_parse_dec(body["min_margin_pct"], "min_margin_pct"))
                if "min_margin_pct" in body
                else cur["min_margin_pct"]
            ),
        }
        new_policy = validate_policy(updated_raw)

        with store.lock():
            store.apply_rejection(session, reason=reason, rejected_candidate_ids=rejected_ids, new_policy=new_policy)
            run_decision_agent(
                dataset=dataset,
                session=session,
                model_step_fn=app.extensions["model_step_fn"],
                simulate_timeout=bool(body.get("simulate_timeout", False)),
            )
            payload = _serialize_session(session, dataset.fixture_digest)
        return jsonify(payload)

    @app.route("/api/limits", methods=["POST"])
    def api_limits():
        blocked = _require_same_origin()
        if blocked:
            return blocked
        body = _get_json_body()
        sid = str(body.get("session_id") or "").strip()
        rl = _check_rate_limit(sid)
        if rl:
            return rl
        session = store.get(sid)

        cur = session.policy.to_dict()
        updated_raw = {
            **cur,
            "budget_pkr": str(_parse_dec(body["budget_pkr"], "budget_pkr")) if "budget_pkr" in body else cur["budget_pkr"],
            "max_discount_pct": (
                str(_parse_dec(body["max_discount_pct"], "max_discount_pct"))
                if "max_discount_pct" in body
                else cur["max_discount_pct"]
            ),
            "min_margin_pct": (
                str(_parse_dec(body["min_margin_pct"], "min_margin_pct"))
                if "min_margin_pct" in body
                else cur["min_margin_pct"]
            ),
            "regular_price_pkr": (
                str(_parse_dec(body["regular_price_pkr"], "regular_price_pkr"))
                if "regular_price_pkr" in body
                else cur["regular_price_pkr"]
            ),
            "base_cost_pkr": (
                str(_parse_dec(body["base_cost_pkr"], "base_cost_pkr"))
                if "base_cost_pkr" in body
                else cur["base_cost_pkr"]
            ),
        }
        new_policy = validate_policy(updated_raw)
        objective = None
        if "objective" in body and body["objective"] is not None:
            raw_obj = str(body["objective"]).strip().lower()
            if raw_obj not in ("balanced", "maximize_profit", "grow_volume"):
                raise DataValidationError(
                    "objective must be 'balanced', 'maximize_profit', or 'grow_volume'.",
                    code="INVALID_OBJECTIVE",
                )
            objective = raw_obj

        update_seg = False
        seg_override = None
        if "target_group_id" in body:
            update_seg = True
            raw_seg = str(body.get("target_group_id") or "").strip()
            if raw_seg and raw_seg != "auto":
                if raw_seg not in ("rainy_day_buyers", "sunny_day_buyers", "neutral"):
                    raise DataValidationError("Invalid target_group_id.", code="INVALID_SEGMENT")
                seg_override = raw_seg
            else:
                seg_override = None

        label = str(body.get("label") or "Merchant controls updated")[:80]

        with store.lock():
            store.update_limits(
                session,
                new_policy=new_policy,
                label=label,
                objective=objective,
                target_segment_override=seg_override,
                update_segment_override=update_seg,
            )
            run_decision_agent(
                dataset=dataset,
                session=session,
                model_step_fn=app.extensions["model_step_fn"],
                simulate_timeout=bool(body.get("simulate_timeout", False)),
            )
            payload = _serialize_session(session, dataset.fixture_digest)
        return jsonify(payload)

    @app.route("/api/approve", methods=["POST"])
    def api_approve():
        blocked = _require_same_origin()
        if blocked:
            return blocked
        body = _get_json_body()
        sid = str(body.get("session_id") or "").strip()
        session = store.get(sid)

        candidate_id = str(body.get("candidate_id") or "").strip()
        if not candidate_id:
            raise DataValidationError("candidate_id is required.", code="MISSING_CANDIDATE")
        try:
            revision = int(body.get("revision"))
        except (TypeError, ValueError) as exc:
            raise DataValidationError("Valid integer revision is required.", code="INVALID_REVISION") from exc

        with store.lock():
            # Recompute constraints fresh against current session state before accepting!
            from app.data_loader import analyze_segments
            from app.engine import evaluate_offers

            seg = analyze_segments(dataset, session.forecast.condition)
            if seg["status"] != "ok" or not seg.get("winner"):
                raise SessionError(
                    "Insufficient weather history to approve a campaign.",
                    code="INSUFFICIENT_DATA",
                    status_code=409,
                )
            fresh_eval = evaluate_offers(
                policy=session.policy,
                weather_condition=session.forecast.condition,
                target_segment=seg["winner"],
                matching_days=seg["matching_days"],
                rejected_ids=session.rejected_ids,
                force_revised=session.force_revised,
                objective=session.objective,
            )
            match = next((o for o in fresh_eval["offers"] if o["candidate_id"] == candidate_id), None)
            if not match or not match["feasible"]:
                raise SessionError(
                    "Candidate is no longer feasible under current server-verified constraints.",
                    code="INFEASIBLE_OFFER",
                    status_code=409,
                )
            receipt, created_new = store.record_approval(
                session=session,
                candidate_id=candidate_id,
                expected_revision=revision,
                verified_offer=match,
                target_group_label=seg["winner"]["label"],
            )
            payload = _serialize_session(session, dataset.fixture_digest)
            payload["receipt"] = receipt
            payload["duplicate_blocked"] = not created_new
            payload["receipts_count"] = len(session.receipts)

        status_code = 200 if created_new else 409
        return jsonify(payload), status_code

    @app.route("/api/assistant", methods=["POST"])
    def api_assistant():
        blocked = _require_same_origin()
        if blocked:
            return blocked
        body = _get_json_body()
        sid = str(body.get("session_id") or "").strip()
        rl = _check_rate_limit(f"assistant:{sid}")
        if rl:
            return rl
        session = store.get(sid)
        msg = str(body.get("message") or "").strip()
        if not msg:
            raise DataValidationError("Please enter a question for the merchant assistant.", code="EMPTY_MESSAGE")

        with store.lock():
            resp = run_assistant_chat(dataset=dataset, session=session, message=msg)
            session.assistant_history.append({"role": "user", "text": msg[:600], "timestamp": resp["timestamp"]})
            session.assistant_history.append({
                "role": "assistant",
                "text": resp["reply"],
                "mode": resp["mode"],
                "mode_label": resp["mode_label"],
                "timestamp": resp["timestamp"],
            })
            if len(session.assistant_history) > 30:
                session.assistant_history = session.assistant_history[-30:]
            payload = {
                **resp,
                "assistant_history": list(session.assistant_history[-20:]),
            }
        return jsonify(payload)

    @app.route("/api/copy", methods=["POST"])
    def api_copy():
        blocked = _require_same_origin()
        if blocked:
            return blocked
        body = _get_json_body()
        sid = str(body.get("session_id") or "").strip()
        rl = _check_rate_limit(f"copy:{sid}")
        if rl:
            return rl
        session = store.get(sid)
        with store.lock():
            preview = generate_promo_copy(session=session, merchant_name=dataset.policy.merchant_name)
        return jsonify(preview)

    @app.route("/api/export/csv", methods=["GET"])
    def api_export_csv():
        sid = request.args.get("session_id", "").strip()
        session = store.get(sid)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "Revision", "Forecast", "Date", "Objective", "Candidate ID", "Offer Name",
            "Status", "Discount %", "Reachable Buyers", "Capped Reserve PKR", "Margin %",
            "Expected Revenue PKR", "Discount Cost PKR", "Expected Contribution PKR",
            "No-Offer Contribution PKR", "Incremental Delta PKR", "Break-Even Lift %",
            "Budget Utilization %", "Financial Risk",
        ])
        ev = session.last_evaluation or {}
        for o in (ev.get("offers") or []) + (ev.get("rejected_originals") or []):
            writer.writerow([
                session.revision,
                session.forecast.condition,
                session.forecast.date,
                session.objective,
                o.get("candidate_id"),
                o.get("name"),
                o.get("status_label"),
                o.get("discount_pct"),
                o.get("reachable_customers"),
                o.get("capped_reserve_pkr"),
                o.get("margin_pct"),
                o.get("expected_revenue_pkr"),
                o.get("discount_cost_pkr"),
                o.get("expected_contribution_pkr"),
                o.get("no_offer_contribution_pkr"),
                o.get("contribution_delta_pkr"),
                o.get("break_even_lift_pct"),
                o.get("budget_utilization_pct"),
                o.get("financial_risk"),
            ])
        csv_data = buf.getvalue()
        return Response(
            csv_data,
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="weather-campaign-rev{session.revision}.csv"'},
        )

    @app.route("/api/reset", methods=["POST"])
    def api_reset():
        blocked = _require_same_origin()
        if blocked:
            return blocked
        body = _get_json_body()
        sid = str(body.get("session_id") or "").strip() or None
        session = store.reset(session_id=sid, policy=replace(dataset.policy), forecast=dataset.forecast)
        return jsonify(_serialize_session(session, dataset.fixture_digest))

    @app.route("/api/simulate_expire", methods=["POST"])
    def api_simulate_expire():
        blocked = _require_same_origin()
        if blocked:
            return blocked
        body = _get_json_body()
        sid = str(body.get("session_id") or "").strip()
        if sid:
            store.expire_now(sid)
        return jsonify({"expired": True, "message": "Session expired for demo verification."})

    return app


app = create_app()


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8080"))
    debug = os.getenv("FLASK_DEBUG", "0").strip().lower() in ("1", "true", "yes")
    app.run(host="0.0.0.0", port=port, debug=debug)
