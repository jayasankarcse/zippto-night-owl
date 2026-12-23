"""
Experiment readout: free night delivery vs control (requirement M4).

    python src/experiment.py      (after src/pipeline.py)

Design facts checked in the data:
  * 42,000 customers, each assigned once on 28 Sep 2026 (launch day).
  * Treatment = Rs 0 delivery fee on night orders; control pays Rs 25.
  * Analysis is intention-to-treat: every assigned user counts in the
    denominator, whether or not they ordered at night.

Outputs (outputs/):
  experiment_balance.csv   randomisation checks
  experiment_effects.csv   effects with p-values and 95% CIs
  experiment_weekly.csv    weekly lift (novelty check)
  experiment_summary.json  headline numbers for the report and dashboard
"""
from pathlib import Path
import json

import duckdb
import numpy as np
import pandas as pd
from scipy import stats

ROOT = Path(__file__).resolve().parents[1]
PROC = ROOT / "data" / "processed"
OUT = ROOT / "outputs"
RNG = np.random.default_rng(42)
N_BOOT = 2000
T, C = "free_delivery", "control"


def load_users() -> pd.DataFrame:
    """One row per assigned user with pre- and post-launch behaviour."""
    con = duckdb.connect()
    con.execute(f"CREATE VIEW o AS SELECT * FROM '{(PROC / 'orders_econ.parquet').as_posix()}'")
    return con.execute(f"""
        SELECT
            a.customer_id, a.experiment_group, c.city,
            date_diff('day', c.signup_date, DATE '2026-09-28')          AS tenure_days,
            -- pre-launch (weeks 1-8): used for balance checks and CUPED
            COUNT(o.order_id) FILTER (WHERE NOT o.since_launch)          AS pre_orders,
            AVG(o.gmv)        FILTER (WHERE NOT o.since_launch)          AS pre_aov,
            COUNT(o.order_id) FILTER (WHERE NOT o.since_launch AND o.order_hour >= 22) AS pre_late_orders,
            -- post-launch night behaviour
            COUNT(o.order_id) FILTER (WHERE o.since_launch AND o.is_night)              AS night_orders,
            COALESCE(SUM(o.gmv) FILTER (WHERE o.since_launch AND o.is_night), 0)        AS night_gmv,
            COALESCE(SUM(o.cm_before_store) FILTER (WHERE o.since_launch AND o.is_night), 0) AS night_cm_var,
            COALESCE(SUM(o.net_revenue) FILTER (WHERE o.since_launch AND o.is_night), 0) AS night_net_rev,
            -- post-launch day behaviour (cannibalisation / halo check)
            COUNT(o.order_id) FILTER (WHERE o.since_launch AND NOT o.is_night)          AS day_orders,
            COALESCE(SUM(o.cm_before_store) FILTER (WHERE o.since_launch AND NOT o.is_night), 0) AS day_cm
        FROM '{(PROC / 'experiment_assignment.parquet').as_posix()}' a
        JOIN '{(PROC / 'customers.parquet').as_posix()}' c USING (customer_id)
        LEFT JOIN o USING (customer_id)
        GROUP BY ALL
    """).df()


# ---------------------------------------------------------------- helpers
def welch(t: np.ndarray, c: np.ndarray) -> dict:
    """Difference in means, Welch t-test, 95% CI; relative lift with delta-method CI."""
    mt, mc = t.mean(), c.mean()
    vt, vc = t.var(ddof=1) / len(t), c.var(ddof=1) / len(c)
    se = np.sqrt(vt + vc)
    diff = mt - mc
    p = stats.ttest_ind(t, c, equal_var=False).pvalue
    # delta method for the ratio mt/mc
    se_rel = np.sqrt(vt / mc**2 + (mt**2) * vc / mc**4)
    lift = mt / mc - 1
    return dict(treatment=mt, control=mc, diff=diff, diff_ci_low=diff - 1.96 * se, diff_ci_high=diff + 1.96 * se,
                lift_pct=100 * lift, lift_ci_low=100 * (lift - 1.96 * se_rel),
                lift_ci_high=100 * (lift + 1.96 * se_rel), p_value=p)


def ratio_boot(num_t, den_t, num_c, den_c) -> dict:
    """Ratio metric (e.g. AOV = sum GMV / sum orders) with a user-level bootstrap.
    Resampling users, not orders, respects that one user's orders are correlated."""
    rt, rc = num_t.sum() / den_t.sum(), num_c.sum() / den_c.sum()
    nt, nc = len(num_t), len(num_c)
    diffs = np.empty(N_BOOT)
    for b in range(N_BOOT):
        it, ic = RNG.integers(0, nt, nt), RNG.integers(0, nc, nc)
        diffs[b] = num_t[it].sum() / den_t[it].sum() - num_c[ic].sum() / den_c[ic].sum()
    lo, hi = np.percentile(diffs, [2.5, 97.5])
    p = 2 * min((diffs <= 0).mean(), (diffs >= 0).mean())
    return dict(treatment=rt, control=rc, diff=rt - rc, diff_ci_low=lo, diff_ci_high=hi,
                lift_pct=100 * (rt / rc - 1), lift_ci_low=100 * lo / rc, lift_ci_high=100 * hi / rc,
                p_value=max(p, 1 / N_BOOT))


def cuped(y: np.ndarray, x: np.ndarray) -> np.ndarray:
    """CUPED: remove the part of y explained by pre-period x (variance reduction,
    same expected treatment effect because x is measured before assignment)."""
    theta = np.cov(y, x)[0, 1] / x.var(ddof=1)
    return y - theta * (x - x.mean())


# ---------------------------------------------------------------- checks
def balance(u: pd.DataFrame) -> pd.DataFrame:
    t, c = u[u.experiment_group == T], u[u.experiment_group == C]
    rows = []
    # 1) sample ratio mismatch: was the split really 50/50?
    chi = stats.chisquare([len(t), len(c)])
    rows.append(dict(check="Sample ratio (SRM) 50/50", treatment=len(t), control=len(c),
                     smd=np.nan, p_value=chi.pvalue))
    # 2) city mix
    tab = pd.crosstab(u.city, u.experiment_group)
    rows.append(dict(check="City mix (chi-square)", treatment=np.nan, control=np.nan, smd=np.nan,
                     p_value=stats.chi2_contingency(tab).pvalue))
    for city in tab.index:
        rows.append(dict(check=f"  share in {city}", treatment=(t.city == city).mean(),
                         control=(c.city == city).mean(), smd=np.nan, p_value=np.nan))
    # 3) pre-period behaviour: standardised mean difference (|SMD| < 0.1 = balanced)
    for col, label in [("tenure_days", "Tenure at launch (days)"), ("pre_orders", "Pre-launch orders / user"),
                       ("pre_aov", "Pre-launch AOV"), ("pre_late_orders", "Pre-launch 22-24h orders / user")]:
        a, b = t[col].dropna(), c[col].dropna()
        smd = (a.mean() - b.mean()) / np.sqrt((a.var() + b.var()) / 2)
        rows.append(dict(check=label, treatment=a.mean(), control=b.mean(), smd=smd,
                         p_value=stats.ttest_ind(a, b, equal_var=False).pvalue))
    # 4) did treatment actually get free delivery? (compliance)
    con = duckdb.connect()
    comp = con.execute(f"""SELECT experiment_group, AVG(delivery_fee) fee, COUNT(*) n
                           FROM '{(PROC / 'orders_econ.parquet').as_posix()}'
                           WHERE since_launch AND is_night GROUP BY 1""").df().set_index("experiment_group")
    rows.append(dict(check="Avg night delivery fee paid (Rs)", treatment=comp.loc[T, "fee"],
                     control=comp.loc[C, "fee"], smd=np.nan, p_value=np.nan))
    return pd.DataFrame(rows)


def effects(u: pd.DataFrame) -> pd.DataFrame:
    t, c = u[u.experiment_group == T], u[u.experiment_group == C]
    res = []

    def add(metric, unit, d):
        res.append(dict(metric=metric, unit=unit, **d))

    # conversion: share of assigned users with >= 1 night order
    ct, cc = (t.night_orders > 0).astype(float).values, (c.night_orders > 0).astype(float).values
    d = welch(ct, cc)  # for a 0/1 variable this equals the two-proportion z-test (large n)
    add("Night conversion (% users with >=1 night order)", "share", d)

    # frequency (ITT): night orders per assigned user (this is Q12)
    add("Night orders per assigned user (ITT)", "orders", welch(t.night_orders.values, c.night_orders.values))
    # same, CUPED-adjusted with pre-launch orders
    y = cuped(u.night_orders.values.astype(float), u.pre_orders.values.astype(float))
    m = (u.experiment_group == T).values
    add("Night orders per assigned user, CUPED", "orders", welch(y[m], y[~m]))
    # frequency among converters
    tc, cc2 = t[t.night_orders > 0], c[c.night_orders > 0]
    add("Night orders per night customer", "orders", welch(tc.night_orders.values, cc2.night_orders.values))

    # AOV of night orders (ratio, user bootstrap)
    tn, cn = t[t.night_orders > 0], c[c.night_orders > 0]
    add("Night AOV (GMV per night order)", "Rs", ratio_boot(tn.night_gmv.values, tn.night_orders.values,
                                                          cn.night_gmv.values, cn.night_orders.values))
    # margin per night order before fixed store cost
    add("Night margin per order (before store cost)", "Rs",
        ratio_boot(tn.night_cm_var.values, tn.night_orders.values, cn.night_cm_var.values, cn.night_orders.values))
    # margin per assigned user: what the business actually earns per customer
    add("Night margin per assigned user (before store cost)", "Rs",
        welch(t.night_cm_var.values, c.night_cm_var.values))
    add("Day orders per assigned user (spillover)", "orders", welch(t.day_orders.values, c.day_orders.values))
    add("Total margin per assigned user, day + night (before store cost)", "Rs",
        welch((t.night_cm_var + t.day_cm).values, (c.night_cm_var + c.day_cm).values))
    return pd.DataFrame(res)


def weekly(u_orders: pd.DataFrame, n_t: int, n_c: int) -> pd.DataFrame:
    """Night orders per assigned user by week, weeks 9-16, with lift and CI.
    A novelty effect would show as a lift that shrinks week after week."""
    rows = []
    for wk, g in u_orders.groupby("week_no"):
        per = g.groupby(["experiment_group", "customer_id"]).size()
        tt = np.zeros(n_t); tt[: per.get(T, pd.Series()).size] = per.get(T, pd.Series()).values
        cc = np.zeros(n_c); cc[: per.get(C, pd.Series()).size] = per.get(C, pd.Series()).values
        d = welch(tt, cc)
        rows.append(dict(week_no=wk, **d))
    df = pd.DataFrame(rows)
    slope = stats.linregress(df.week_no, df.lift_pct)
    df.attrs["slope"] = dict(slope_pct_points_per_week=slope.slope, p_value=slope.pvalue)
    return df


def main() -> None:
    u = load_users()
    bal = balance(u)
    eff = effects(u)

    con = duckdb.connect()
    night = con.execute(f"""SELECT customer_id, experiment_group, week_no FROM
                            '{(PROC / 'orders_econ.parquet').as_posix()}' WHERE since_launch AND is_night""").df()
    n_t, n_c = (u.experiment_group == T).sum(), (u.experiment_group == C).sum()
    wk = weekly(night, n_t, n_c)

    # Economics of a full roll-out, per night, with store cost fixed (it does not change
    # with volume, so it cancels out when comparing the two policies).
    nights = con.execute(f"SELECT COUNT(DISTINCT night_date) FROM '{(PROC / 'store_nights.parquet').as_posix()}'").fetchone()[0]
    store_cost_per_night = con.execute(f"SELECT SUM(store_cost) FROM '{(PROC / 'store_nights.parquet').as_posix()}'").fetchone()[0] / nights
    per_user = eff.set_index("metric").loc["Night margin per assigned user (before store cost)"]
    n_users = len(u)
    scen = {}
    for name, val in [("everyone_free_delivery", per_user.treatment), ("everyone_pays_25", per_user.control)]:
        night_cm = val * n_users / nights
        scen[name] = dict(variable_cm_per_night=night_cm, store_cost_per_night=store_cost_per_night,
                          cm_per_night_after_store=night_cm - store_cost_per_night)

    summary = dict(
        n_users=int(n_users), n_treatment=int(n_t), n_control=int(n_c), nights=int(nights),
        weekly_lift_slope=wk.attrs["slope"], rollout_scenarios_per_night=scen,
    )
    OUT.mkdir(exist_ok=True)
    bal.to_csv(OUT / "experiment_balance.csv", index=False)
    eff.to_csv(OUT / "experiment_effects.csv", index=False)
    wk.to_csv(OUT / "experiment_weekly.csv", index=False)
    (OUT / "experiment_summary.json").write_text(json.dumps(summary, indent=2, default=float), encoding="utf-8")

    pd.set_option("display.width", 220, "display.max_columns", 20)
    print(bal.round(4).to_string(index=False), "\n")
    print(eff.round(4).to_string(index=False), "\n")
    print(wk[["week_no", "treatment", "control", "lift_pct", "lift_ci_low", "lift_ci_high", "p_value"]].round(3).to_string(index=False))
    print(json.dumps(summary, indent=2, default=float))


if __name__ == "__main__":
    main()
