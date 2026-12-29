# Weather-Triggered AIOps Campaign Agent
## Product brief for Gemini and Antigravity

A Peshawar café owner needs to decide which offer to run tomorrow without overspending. A forecast change can make the original audience and menu irrelevant. The agent watches a simulated forecast event, checks purchase patterns, compares two offers and requests a merchant decision. This is the custom Category 2 challenge from Untitled, Idea 4.

**Submission copy**  
A Peshawar café agent uses mock forecasts and purchase history to recommend a weather-specific offer within the merchant’s budget and margin limits. When the forecast or merchant’s terms change, it shows what changed, recalculates the options and waits for approval before simulating a campaign.

## Evidence and targeting

Included data is original synthetic demo material. See data/merchant_config.json for PKR prices and limits. Join customers.csv to sales.csv by customer_id, then sales dates to weather_mock.json history. Filter by merchant. Forecast and replacement describe the same day. Keep them separate from history.

With the balanced ten rainy and ten sunny days, classify buyers with at least four purchases and ≥65% rainy orders as Rainy-day buyers, ≥65% sunny as Sunny-day buyers, others as Neutral. For unequal exposure compare rates per observed day before computing shares. Keep unknown history separate when a weather type has no observations. Show orders, distinct customers, sales sum, average ticket and orders per weather day per group. Show contributing IDs and dates on drill-down. Rank eligible groups by matching-weather orders per observed day per customer, then sample size. Explain why the runner-up lost. If history is insufficient, ask for data. Never hardcode group IDs or infer weather sensitivity from names.

## Two proposals and a fair comparison

Rain brings a hot-drink combo at 15% off (A) versus a chai bundle at 10% off with an add-on (B). Sunshine changes them to iced coffee and a lemonade bundle. Both use the same regular price. After refusal generate new alternatives within the new cap, for example 8% and 5%. Show the rejected originals. Never label 10% compliant with an 8% cap.

Use integer paisa or Decimal. Round discount to paisa once per sale. Limit one redemption per targeted customer. For price P, cost C, extra cost E (zero for A), rate d as a fraction and N targeted customers:

- Net price = P × (1 − d). Contribution = net price − C − E. Margin = contribution / net price. Block nonpositive net price.
- Worst-case budget per redemption = P × d + E. Reserve N × this cost. If needed, cap reachable audience at floor(budget / unit cost), disclose the reduction and apply an enforceable coupon count. At zero unit cost avoid division by zero. Reject zero reach, negative inputs and broken limits.
- Require discount ≤ cap, reserve ≤ budget, margin ≥ minimum. Show all violations on the original full audience before any resize. Apply constraints before ranking.
- Estimate baseline orders from matching segment orders per matching day scaled by targeted fraction. For a one-day scenario assume illustrative relative lifts of 15% for A and 10% for B at original rates, scaled linearly with the new discount percentage. Label these adjustable assumptions. Expected orders = min(N, baseline × (1 + lift)). Compare expected contribution = expected orders × unit contribution. Also show the same audience’s no-offer contribution and difference. Warn if the deal reduces contribution. Allow the owner to decline. Rank feasible deals by expected contribution then lower reserve. Never call a simulated lift measured or guaranteed.

**Arithmetic checks for the supplied fixture**  
P = 1,500, C = 825, E for B = 30. On 300 buyers A reserves Rs 67,500, exceeding Rs 50,000. It can reach 222 for Rs 49,950. B reserves Rs 54,000, reaching 277 for Rs 49,860. Margins are 450/1,275 and 495/1,350. At Rs 30,000 and 8%, A at 8% reaches 250, B at 5% reaches 285. These are test expectations, never stored decisions.

## Merchant screen

Use one calm, high-contrast dashboard. Lead with forecast, date, recommended action and a short reason. Show the three groups, then two comparable cards aligned by reach, reserve, margin, expected orders and contribution. Use a labeled chart with a table alternative. Keep “Show the math” and a real activity timeline within reach. Show changed values side by side. Offer Analyze, Forecast changed, Reject & revise, Approve simulation, and Reset. Include loading, retry, empty history, no feasible offer and expired session states. Use PKR formatting, clear focus, text labels and stacked mobile cards. No unrelated landing page.
