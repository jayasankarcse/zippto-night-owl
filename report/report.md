# Zippto Night Owl: are late-night orders making or losing money?

*Data Analyst (Gen AI) · Round 2 · Dashboard: <https://zippto-night-owl-jayasankar.streamlit.app> · Code: <https://github.com/jayasankarcse/zippto-night-owl>*

## CFO memo (1 page)

**To:** CFO · **Re:** Midnight-to-4 AM delivery, 8 weeks after launch (28 Sep to 22 Nov 2026)

**Decision.** Keep night delivery **only in Bengaluru and Mumbai**, at the **Rs 25 night fee**. **Pause nights in Gurugram and Hyderabad** (or test 2 night stores per city instead of 4). **Do not roll out free night delivery.** End the experiment now. Its effect has worn off.

**Evidence 1: nights lose money today, and the cause is the fixed store cost.**
A night order earns Rs 48.71 after rider (Rs 58) and packaging (Rs 7). The Rs 2,300 store-night cost then takes Rs 70.23 per order, so the final margin is **−Rs 21.52 per night order**. A day order makes **+Rs 97.17**. Over 8 weeks, nights lost **Rs 6.3 lakh** while day orders made Rs 1.40 crore. This means nights are a volume problem, not a pricing problem.

**Evidence 2: only Bengaluru and Mumbai have the volume to cover a store-night.**
At the Rs 25 fee, a store-night breaks even at **about 37 orders**. Bengaluru (45 per store-night) and Mumbai (40) clear that bar. If every user paid Rs 25, they would make **+Rs 10.67** and **+Rs 4.52** per night order. Gurugram (23) and Hyderabad (23) cannot clear it: they make **−Rs 37** per night order even at full fee, and are the two most negative cities (Q7: Hyderabad −Rs 52.14). Keeping only Bengaluru and Mumbai at the Rs 25 fee turns about **−Rs 11,300 per night into about +Rs 2,600 per night**.

**Evidence 3: free delivery buys orders it doesn't keep, and it builds no habit.**
The randomised test covered 42,000 users, with a clean 50/50 split and balanced pre-launch behaviour. Free delivery raised night orders per user by **+14.9%** (95% CI +10.0% to +19.7%). But:
- the lift **fell from +37% in week 9 to 0% in week 16**, a novelty effect (trend −4.3 points per week, p = 0.002);
- it brought **no new night customers** (conversion +1.7%, CI −2.1% to +5.4%);
- it cut night margin per assigned user by **31%**;
- it **did not raise day ordering** (+1.0%, CI −0.8% to +2.7%).

Total margin per user (day plus night) is **Rs 7.47 lower** under free delivery (p = 0.02). The "habit" Growth expected does not show up in the data.

**Risks and what would change the call.**
1. **The Bengaluru and Mumbai margin is thin.** It is about Rs 5–11 per order. A 15% rise in night rider cost (+Rs 8.70 per order) or a 10% drop in volume would erase Mumbai's margin and roughly halve Bengaluru's. Review monthly, and if volume falls, shut a store rather than the city.
2. **Refunds are not in the brief's margin.** The night refund rate is 2.72% against 1.81% for day. If refunded goods are lost outright, night margin falls to −Rs 34.44.
3. **Short window.** We have 8 weeks of nights, and the trend is −1.4% per week. Forecast for weeks 17–20 is about 3,300–3,500 night orders per week.
4. **Strategic value not measured.** 86% of night customers order again at night, a loyal niche. Pausing Gurugram and Hyderabad could push them to competitors. That cost is not in this data.

\newpage

## 1. Data and method

- **Source:** 340,249 raw order rows over 16 weeks (3 Aug to 22 Nov 2026), plus customers, stores, riders, experiment assignment and the cost sheet.
- **Stack:** DuckDB SQL (`sql/01_clean.sql`, `02_economics.sql`, `03_questions.sql`), run by `src/pipeline.py`. Statistics are in Python (`src/experiment.py`, `src/bonus.py`). The dashboard is Streamlit with an "ask the data" chat on Claude (`streamlit_app.py`, `src/ask_data.py`).
- **Independent check:** `src/verify.py` recomputes 11 answers in pandas straight from the raw CSV, without reusing any SQL. All 11 match.
- **Definitions** follow `questions.md`:
  - night = 00:00–04:00 IST;
  - since launch = on or after 28 Sep 2026, 00:00 IST;
  - cleaned, delivered orders only.

## 2. Data quality (M1)

| # | Issue | Rows affected | Fix | Rows before → after |
|---|---|---:|---|---|
| 1 | City spellings: 13 raw values (`Bombay`, `mumbai`, `BLR`, `Bangalore`, `bengaluru␠`, `Gurgaon`, `Hyd`, `hyderabad␠` …) | 102,359 | lower + trim, map to 4 cities through an explicit `city_map` table | 340,249 → 340,249 |
| 2 | UTC and IST mixed: `legacy_pos` writes UTC (`…T13:17:47Z`), `app` writes IST | 102,224 | UTC + 5h30m, applied before any night/day split | 340,249 → 340,249 |
| 2b | Why #2 matters: delivered orders that would flip night↔day without the fix | 15,779 | (fixed by #2) | – |
| 3 | Duplicate order rows: 3,702 order_ids appear twice: 1,133 exact copies, 1,022 copies that differ only in city spelling, and 1,547 copies of the same order logged by both systems (one in UTC, one in IST) | 3,702 | keep 1 row per order_id, prefer the `app` copy. After the UTC fix, both copies agree on time and amount (checked) | 340,249 → 336,547 |
| 4 | Test orders: `is_test=True`, customer `C_TEST_QA`, id `T…`, GMV Rs 1. All four signals agree | 900 (917 raw incl. 17 duplicates) | drop | 336,547 → 335,647 |
| 5 | Refunds as separate negative rows (`status=REFUNDED`, id `<order>-R`, GMV < 0) | 10,005 | sum per original order into a `refund_amount` column on that order | 335,647 → (moved onto orders) |
| 5b | A refund's own timestamp falls in a different night/day or launch bucket than its order | 4,310 | attribute each refund to its **original order's** time | – |
| 6 | Cancelled orders | 8,661 | excluded (not delivered) | 335,647 − 10,005 − 8,661 = **316,981** |

**Key cleaning decision (refunds).** A refund row is not an order. It is money returned on an earlier order, and its timestamp is the refund time, often hours later. Using the refund row's own time would put 4,310 refunds in the wrong night/day or pre/post-launch bucket. So every refund is linked to its order by `order_id` and uses the order's time.

**Order of fixes.** City map → UTC fix → de-duplicate → drop tests → roll up refunds → keep delivered.

De-duplication runs **after** the time fix. That way, two copies of the same order are recognised as identical even when one was logged in UTC and the other in IST.

## 3. Unit economics (M2)

**Margin build-up** (`cost_sheet.json`):

1. GMV − discount = GMV after discounts.
2. × 22% gross margin on goods, + delivery fee = **net revenue**.
3. − rider cost (by IST hour: Rs 58 for 00–04, Rs 42 for 04–06 and 22–24, Rs 34 otherwise) − packaging (Rs 7) = **contribution before store cost**.
4. − night store cost (Rs 2,300 per night-enabled store per night, spread over that store-night's orders) = **contribution margin**.

The store-night cost is built from a calendar spine: 16 night-enabled stores × 56 nights = 896 store-nights, total Rs 20,60,800. Building it from the calendar means a store-night with zero orders still carries its cost. In this data every store-night had at least one order, but the code handles the zero case.

**Per order since launch, by hour band:**

| Hour band | Orders | GMV | Net revenue | Rider | Pack | Store | **CM / order** |
|---|---:|---:|---:|---:|---:|---:|---:|
| Night 00–04 | 29,343 | 475.08 | 113.71 | 58 | 7 | 70.23 | **−21.52** |
| Morning 06–12 | 30,545 | 573.51 | 138.61 | 34 | 7 | 0 | **97.61** |
| Afternoon 12–17 | 39,435 | 579.37 | 139.88 | 34 | 7 | 0 | **98.88** |
| Evening 17–22 | 59,747 | 573.48 | 138.58 | 34 | 7 | 0 | **97.58** |
| Late 22–24 | 14,656 | 575.48 | 139.02 | 42 | 7 | 0 | **90.02** |

**Night by city:**

| City | CM / night order | Store cost / order | Orders per store-night |
|---|---:|---:|---:|
| Hyderabad | −52.14 | 101.80 | 22.6 |
| Gurugram | −50.65 | 98.34 | 23.4 |
| Mumbai | −9.41 | 57.42 | 40.1 |
| Bengaluru | −1.77 | 51.16 | 45.0 |

Day margin is Rs 97–98 in every city.

**Are night orders margin-positive? No.** Overall they lose Rs 21.52 per order. Before the store cost they earn +Rs 48.71, so every city is positive on a variable basis. The fixed store cost is what turns them negative. Night orders are also weaker on value: AOV is 17% lower (Rs 475 vs Rs 575), and the rider costs Rs 24 more.

**Refund sensitivity** (the brief's margin definition ignores refunds):

| Period | Brief CM | − 22% margin on refunds | − full refund value |
|---|---:|---:|---:|
| Night | −21.52 | −24.36 | −34.44 |
| Day | 97.17 | 94.88 | 86.76 |

The conclusion holds under every treatment of refunds.

## 4. The 12 business questions (M3)

Each answer below comes from a labelled query in `sql/03_questions.sql`. The full answer table with SQL is in `outputs/answers.md` and on the dashboard's "12 answers" tab.

| # | Question | Answer |
|---|---|---|
| 1 | Delivered orders after cleaning (16 weeks) | **316,981** |
| 2 | Net GMV by city since launch, ranked | **1. Bengaluru Rs 3,21,23,771.74 · 2. Mumbai Rs 2,91,64,027.49 · 3. Gurugram Rs 1,70,17,372.66 · 4. Hyderabad Rs 1,68,15,852.52** |
| 3 | Night share of orders since launch | **16.89%** (29,343 of 173,726) |
| 4 | AOV since launch | **Night Rs 475.08 · Day Rs 575.30** |
| 5 | On-time % since launch | **Night 80.31% · Day 66.58%** |
| 6 | Contribution margin per order since launch | **Night −Rs 21.52 · Day +Rs 97.17** |
| 7 | Most negative CM per night order | **Hyderabad (−Rs 52.14)**; Gurugram −50.65, Mumbai −9.41, Bengaluru −1.77 |
| 8 | Night repeat rate | **85.72%** (7,687 of 8,968 night customers placed 2+) |
| 9 | Refund rate since launch | **Night 2.72% · Day 1.81%** |
| 10 | Duplicate order rows removed | **3,702** |
| 11 | Raw rows with UTC timestamps | **102,224** |
| 12 | Night orders per assigned user since launch | **Free delivery 0.7467 · Control 0.6501 · Lift +14.85%** |

On Q5: night has a 15-minute promise and day has a 10-minute promise, which explains why night shows the higher on-time rate.

## 5. Experiment readout: free night delivery vs control (M4)

**Design.**
- 42,000 customers were each assigned once, on 28 Sep, to `free_delivery` (Rs 0 night fee) or `control` (Rs 25).
- Analysis is **intention-to-treat**: every assigned user counts, whether or not they ordered.
- Per-user metrics use Welch t-tests. Ratio metrics (AOV, margin per order) use a 2,000-draw bootstrap that resamples **users**, because one user's orders are correlated.
- CIs are 95%. Lift CIs use the delta method.

**Randomisation checks.**

| Check | Free | Control | Result |
|---|---:|---:|---|
| Sample ratio | 21,098 | 20,902 | χ² p = 0.34, no mismatch |
| City mix | – | – | χ² p = 0.49 |
| Pre-launch orders per user | 3.408 | 3.414 | SMD −0.002, p = 0.83 |
| Pre-launch AOV | 575.66 | 578.49 | SMD −0.016, p = 0.13 |
| Pre-launch 22–24h orders per user | 0.343 | 0.348 | p = 0.39 |
| Tenure at launch (days) | 253.6 | 256.6 | SMD −0.026, p = 0.009 |
| Compliance: night fee actually paid | Rs 0 | Rs 25 | 100% |

The tenure gap is statistically detectable but tiny (|SMD| far below 0.1). With six checks, one at p < 0.01 is plausible by chance. Pre-period ordering, the outcome that matters, is balanced.

**Effects since launch.**

| Metric | Free | Control | Lift (95% CI) | p |
|---|---:|---:|---|---:|
| Conversion: users with ≥1 night order | 21.5% | 21.2% | +1.7% (−2.1, +5.4) | 0.38 |
| **Frequency: night orders per assigned user** | 0.747 | 0.650 | **+14.9% (+10.0, +19.7)** | <0.001 |
| Same, CUPED-adjusted (pre-period orders) | | | +14.9% (+10.0, +19.7) | <0.001 |
| Night orders per night customer | 3.47 | 3.07 | +13.0% (+10.6, +15.4) | <0.001 |
| AOV per night order | 475.54 | 474.54 | +0.2% (−0.9, +1.4) | 0.71 |
| Night margin per order before store cost | 37.26 | 61.99 | −39.9% (−41.8, −38.0) | <0.001 |
| Night margin per assigned user before store cost | 27.82 | 40.30 | −31.0% (−34.4, −27.6) | <0.001 |
| Day orders per assigned user (spillover) | 3.454 | 3.421 | +1.0% (−0.8, +2.7) | 0.28 |
| Total margin per assigned user (day + night) | 364.37 | 371.84 | −2.0% (−3.7, −0.3) | 0.02 |

**Novelty check.** Weekly lift in night orders per user, weeks 9 to 16:

**+36.6%, +27.2%, +12.0%, +14.4%, +10.2%, +12.5%, +7.5%, −0.0%**

The trend is −4.3 points per week (p = 0.002). By week 16 the effect is gone (95% CI −7.5% to +7.4%).

**What the result means.** Free delivery made existing night users order more often for a few weeks. It did not create new night customers, did not change basket size, and did not lift day ordering. Every order cost Rs 25 of margin. The store cost is fixed, so extra orders do lower the per-order store share. Even so, total night contribution per night is higher with everyone paying Rs 25 (−Rs 6,576 per night) than with everyone free (−Rs 15,934 per night).

**How this result could be wrong.**
1. **Novelty or seasonality is confounded with time.** The decay could be novelty, or a seasonal fall in night demand hitting the free group harder. Both groups ran over the same weeks, which limits this, but 8 weeks is short.
2. **Interference.** Both groups share the same riders and stores. If extra free-delivery orders slowed service, the control group was harmed too, which would bias the lift up. Night on-time is about 80% in every city, so there is no sign of strain.
3. **A margin per order bootstrap p of 0.0005 is the floor of 2,000 draws.** The real p is smaller. This doesn't change the conclusion.
4. **Multiple comparisons.** We tested 9 effects. The key ones (frequency, margin, novelty trend) clear p < 0.01. Conversion and spillover are null, not "small positive".
5. **Only a Rs 25 vs Rs 0 contrast was tested.** A smaller discount, a first-order-only offer or a city-targeted offer might behave differently.

## 6. Dashboard (M5)

The dashboard runs on Streamlit at <https://zippto-night-owl-jayasankar.streamlit.app>.

**Filters:** city, hour band, week range and experiment group.

**Tabs:**
- **Overview.** Orders, GMV, AOV, margin per order, repeat rate and on-time %, plus weekly night vs day trends and margin by hour.
- **Drill-down.** City → store → night-by-night orders against the break-even line.
- **Unit economics.** Waterfalls, city and break-even tables, refund sensitivity.
- **Experiment.** Forest plot of lifts with CIs, weekly novelty chart, balance table.
- **12 answers.** Each answer with its SQL.
- **Data quality.** The cleaning log.
- **Forecast & bonus.** The 4-week forecast and the day-spillover result.
- **Ask the data.** The chat.

## 7. Bonus

- **Do night users order more during the day too? No.**
  - Descriptive: customers who became night users changed their day ordering by −0.4% from pre- to post-launch. Customers who never ordered at night changed by +1.1%.
  - Causal (randomised): free night delivery moved day orders per user by +1.0% (CI −0.8% to +2.7%, n.s.).
- **4-week night demand forecast.**
  - The model is log(daily night orders) = trend + day-of-week, fitted on the 56 post-launch nights.
  - Forecast: week 17 ≈ 3,442 (95% band 3,099–3,823), week 18 ≈ 3,395, week 19 ≈ 3,348, week 20 ≈ 3,302 night orders.
  - Backtest on the last 2 weeks: the model scored 4.4% MAPE and the naive "repeat last week" scored 3.5%. **The naive forecast won** (≈3,538 per week). I report the model as the downside case and the naive as the base case.
  - Neither forecast reaches 37 orders per store-night in Gurugram or Hyderabad.
- **"Ask the data" chat.** Claude (`claude-opus-5-5`) turns a question into DuckDB SQL through a `run_sql` tool, and the app runs it on the cleaned tables. The connection is read-only and locked: no file or network access, SELECT only, 200-row cap, at most 6 queries per question. Every query is shown under the answer, so each number can be checked.

## 8. AI judgment (M7)

**Where AI helped.**
- I used Claude Code as a pair analyst. It profiled the raw data and drafted the DuckDB cleaning and margin SQL.
- It wrote the statistics code (Welch tests, user-level bootstrap, CUPED, weekly novelty regression) and scaffolded the Streamlit dashboard.
- It built the "ask the data" chat, which itself runs on Claude.
- I made the analytical calls: the definitions, the cleaning rules, what counts as cost, and the decision in the memo. I checked every number before it went into this report.

**How I checked it.**
1. **Two independent implementations.** `src/verify.py` recomputes 11 of the 12 answers in pandas from the raw CSV, with none of the SQL reused. All match to the cent.
2. **Assertions inside the pipeline.** The pipeline stops if:
   - a city is unmapped or a timestamp fails to parse;
   - two copies of an order disagree on time after the UTC fix;
   - the four test-order signals disagree;
   - a refund has no original order.
3. **Sanity checks against the business story.**
   - After the UTC fix there are zero night orders before launch, which is right because nights only started on 28 Sep.
   - Every treatment night order shows a Rs 0 fee and every control order Rs 25, so the treatment was actually delivered.
4. **Checking where the obvious approach breaks.** A refund row carries the time of the refund, not of the order. Before computing any refund figure, I counted how many refunds would land in a different night/day or pre/post-launch bucket if bucketed by their own timestamp: 4,310. So each refund is attributed to its original order instead.

**Where AI was wrong.**
1. **The discount check.** In early profiling the AI flagged 163 "delivered orders where discount > GMV" and proposed logging them as a pricing issue ("flat Rs 75 coupon on small baskets"). That was wrong: all 163 were test orders (GMV Rs 1). After test orders were removed, the count was 0. I caught it because the data-quality log printed 0 for that line, so I removed the claim.
2. **The forecast model.** The AI's first forecast (trend + weekday regression) looked rigorous. But on a 2-week backtest it lost to a naive "same as last week" forecast (4.4% vs 3.5% MAPE). If I had not added the benchmark, I would have reported the weaker model as the forecast.
3. **The deployed dashboard crashed.** The AI-written dashboard passed every local test, then crashed on its first deploy to Streamlit Cloud with a DuckDB `ResourceInUseException`. It shared one database connection across all visitors' sessions, and that connection can only run one query at a time. Locally only one session ever ran, so it never showed up. I fixed it with one cursor per query and confirmed the fix with eight threads querying at once.
4. **Raw errors shown to viewers.** The AI's chat code passed API errors straight to the screen. When the API account had no credit, a viewer saw "credit balance is too low … request_id …", which is confusing and exposes internal detail. I replaced it with a plain "temporarily unavailable" note that points to the 12-answers tab, and tested it with an invalid key.

## 9. Reproduce

```
pip install -r requirements.txt
python src/pipeline.py      # clean, economics, data-quality log, 12 answers, parquet exports
python src/experiment.py    # experiment readout
python src/bonus.py         # spillover, forecast, break-even
python src/verify.py        # independent pandas check
streamlit run streamlit_app.py
```
