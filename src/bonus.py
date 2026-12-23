"""
Bonus analyses + the scenario behind the CFO decision.

    python src/bonus.py          (after src/pipeline.py)

1. Do night users order more during the day too?
   a) descriptive difference-in-differences (night users vs others, pre vs post)
   b) causal check from the experiment lives in experiment.py ("Day orders per
      assigned user (spillover)")
2. 4-week night demand forecast (weeks 17-20) with a backtest
3. City break-even: how many night orders a store-night needs to cover its
   Rs 2,300 cost, against what each city actually gets
"""
from pathlib import Path
import json

import duckdb
import numpy as np
import pandas as pd
import statsmodels.formula.api as smf

ROOT = Path(__file__).resolve().parents[1]
PROC = ROOT / "data" / "processed"
OUT = ROOT / "outputs"
ORD = (PROC / "orders_econ.parquet").as_posix()
SN = (PROC / "store_nights.parquet").as_posix()


def day_spillover(con) -> pd.DataFrame:
    """Day orders per customer per week, before vs after launch, for customers who
    became night users vs customers who never ordered at night."""
    return con.execute(f"""
        WITH night_users AS (
            SELECT DISTINCT customer_id FROM '{ORD}' WHERE is_night AND since_launch
        ),
        cust AS (
            SELECT customer_id,
                   customer_id IN (SELECT customer_id FROM night_users) AS night_user
            FROM '{(PROC / 'customers.parquet').as_posix()}'
        )
        SELECT
            CASE WHEN c.night_user THEN 'night users' ELSE 'never ordered at night' END AS segment,
            COUNT(DISTINCT c.customer_id) AS customers,
            -- 8 weeks before launch and 8 weeks after: per customer per week
            COUNT(o.order_id) FILTER (WHERE NOT o.is_night AND NOT o.since_launch) / COUNT(DISTINCT c.customer_id) / 8.0 AS day_orders_pw_pre,
            COUNT(o.order_id) FILTER (WHERE NOT o.is_night AND o.since_launch) / COUNT(DISTINCT c.customer_id) / 8.0     AS day_orders_pw_post
        FROM cust c LEFT JOIN '{ORD}' o USING (customer_id)
        GROUP BY 1 ORDER BY 1
    """).df().assign(change_pct=lambda d: 100 * (d.day_orders_pw_post / d.day_orders_pw_pre - 1))


def forecast(con) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Daily night orders since launch, modelled as
         log(orders) = a + b * day_index + day-of-week effects
    Backtest: fit on the first 6 weeks, score the last 2. Then refit on all 8
    weeks and forecast 28 nights (weeks 17-20) with 95% prediction intervals."""
    daily = con.execute(f"""
        SELECT order_date AS night_date, COUNT(*) AS orders
        FROM '{ORD}' WHERE is_night AND since_launch GROUP BY 1 ORDER BY 1""").df()
    daily["night_date"] = pd.to_datetime(daily.night_date)
    daily["t"] = np.arange(len(daily))
    daily["dow"] = daily.night_date.dt.day_name()
    daily["log_orders"] = np.log(daily.orders)
    formula = "log_orders ~ t + C(dow)"

    # backtest
    train, test = daily.iloc[:42], daily.iloc[42:]
    m_bt = smf.ols(formula, train).fit()
    pred_bt = np.exp(m_bt.predict(test))
    mape_model = float(np.mean(np.abs(pred_bt - test.orders) / test.orders) * 100)
    # naive benchmark: same weekday last week
    naive = daily.orders.shift(7).iloc[42:]
    mape_naive = float(np.mean(np.abs(naive - test.orders) / test.orders) * 100)

    # final model and forecast
    m = smf.ols(formula, daily).fit()
    future = pd.DataFrame({"night_date": pd.date_range(daily.night_date.max() + pd.Timedelta(days=1), periods=28)})
    future["t"] = np.arange(len(daily), len(daily) + 28)
    future["dow"] = future.night_date.dt.day_name()
    pr = m.get_prediction(future).summary_frame(alpha=0.05)
    future["forecast"] = np.exp(pr["mean"])
    future["lo95"] = np.exp(pr["obs_ci_lower"])
    future["hi95"] = np.exp(pr["obs_ci_upper"])
    future["week_no"] = 17 + (future.night_date - future.night_date.min()).dt.days // 7
    # seasonal-naive benchmark: every future night = same weekday in the last week
    future["naive"] = np.tile(daily.orders.iloc[-7:].values, 4)
    weekly = future.groupby("week_no").agg(forecast=("forecast", "sum"), lo95=("lo95", "sum"),
                                           hi95=("hi95", "sum"), naive=("naive", "sum")).reset_index()
    meta = dict(model=formula, trend_pct_per_week=float((np.exp(m.params["t"] * 7) - 1) * 100),
                trend_p_value=float(m.pvalues["t"]), r2=float(m.rsquared),
                backtest_mape_model_pct=mape_model, backtest_mape_naive_pct=mape_naive,
                last_actual_week_orders=int(daily.orders.iloc[-7:].sum()),
                note="weekly lo/hi are sums of daily 95% intervals: a conservative (wide) band")
    return daily, future.assign(night_date=future.night_date.dt.date), weekly, meta


def city_breakeven(con) -> pd.DataFrame:
    """Store-night break-even at the two prices the experiment tested."""
    return con.execute(f"""
        WITH sn AS (
            SELECT city, COUNT(*) AS store_nights, AVG(night_orders) AS orders_per_store_night,
                   MAX(store_cost) AS cost_per_store_night
            FROM '{SN}' GROUP BY 1
        ),
        unit AS (
            SELECT city,
                   AVG(cm_before_store) FILTER (WHERE experiment_group = 'control')       AS cm_var_fee25,
                   AVG(cm_before_store) FILTER (WHERE experiment_group = 'free_delivery') AS cm_var_free
            FROM '{ORD}' WHERE is_night AND since_launch GROUP BY 1
        )
        SELECT sn.city, sn.store_nights,
               ROUND(sn.orders_per_store_night, 1)                        AS orders_per_store_night,
               ROUND(u.cm_var_fee25, 2)                                    AS margin_per_order_before_store_fee25,
               ROUND(u.cm_var_free, 2)                                     AS margin_per_order_before_store_free,
               ROUND(sn.cost_per_store_night / u.cm_var_fee25, 1)          AS breakeven_orders_fee25,
               ROUND(sn.cost_per_store_night / u.cm_var_free, 1)           AS breakeven_orders_free,
               -- if every user paid Rs 25 at current volume (conservative: some
               -- orders would disappear without the free-delivery nudge)
               ROUND(u.cm_var_fee25 - sn.cost_per_store_night / sn.orders_per_store_night, 2)
                                                                           AS cm_per_night_order_if_fee25
        FROM sn JOIN unit u USING (city)
        ORDER BY cm_per_night_order_if_fee25 DESC
    """).df()


def main() -> None:
    con = duckdb.connect()
    spill = day_spillover(con)
    daily, fc_daily, fc_weekly, fc_meta = forecast(con)
    be = city_breakeven(con)

    spill.to_csv(OUT / "bonus_day_spillover.csv", index=False)
    daily.drop(columns=["log_orders"]).to_csv(OUT / "night_daily_actuals.csv", index=False)
    fc_daily.to_csv(OUT / "forecast_daily.csv", index=False)
    fc_weekly.to_csv(OUT / "forecast_weekly.csv", index=False)
    (OUT / "forecast_meta.json").write_text(json.dumps(fc_meta, indent=2), encoding="utf-8")
    be.to_csv(OUT / "city_breakeven.csv", index=False)

    pd.set_option("display.width", 220, "display.max_columns", 20)
    print(spill.round(3).to_string(index=False), "\n")
    print(fc_weekly.round(0).to_string(index=False), json.dumps(fc_meta, indent=1), "\n")
    print(be.to_string(index=False))


if __name__ == "__main__":
    main()
