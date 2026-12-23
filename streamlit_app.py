"""
Zippto Night Owl dashboard (requirement M5) + "ask the data" chat (bonus).

    streamlit run streamlit_app.py

Reads only the files that src/pipeline.py, src/experiment.py and src/bonus.py
write (data/processed/*.parquet and outputs/*), so the dashboard shows exactly
the numbers in the report.
"""
from pathlib import Path
import json
import os
import sys

import duckdb
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parent
PROC, OUT = ROOT / "data" / "processed", ROOT / "outputs"
sys.path.insert(0, str(ROOT / "src"))

# colour roles (validated default palette: slot 1 blue, slot 2 orange; diverging blue/red)
NIGHT, DAY = "#257de0", "#f47230"
TREAT, CTRL = "#257de0", "#f47230"
POS, NEG = "#257de0", "#ec4647"
GROUP_COLORS = {"free_delivery": TREAT, "control": CTRL}
PERIOD_COLORS = {"night": NIGHT, "day": DAY}

st.set_page_config(page_title="Zippto Night Owl", page_icon="🦉", layout="wide")


# ------------------------------------------------------------------ data
@st.cache_resource
def db() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute(f"CREATE TABLE orders AS SELECT * FROM read_parquet('{(PROC / 'orders_econ.parquet').as_posix()}')")
    con.execute(f"CREATE TABLE store_nights AS SELECT * FROM read_parquet('{(PROC / 'store_nights.parquet').as_posix()}')")
    return con


@st.cache_data
def csv(name: str) -> pd.DataFrame:
    return pd.read_csv(OUT / name)


@st.cache_data
def js(name: str) -> dict:
    return json.loads((OUT / name).read_text(encoding="utf-8"))


def q(sql: str, params: list | None = None) -> pd.DataFrame:
    # One cursor per query: the cached connection is shared by every visitor's
    # session thread, and a single DuckDB connection cannot run two queries at once.
    return db().cursor().execute(sql, params or []).df()


def base_layout(fig, height=340, y_title=None):
    fig.update_layout(height=height, margin=dict(l=10, r=10, t=40, b=10), plot_bgcolor="white",
                      legend=dict(orientation="h", y=1.12, x=0, title_text=""), hovermode="x unified")
    fig.update_xaxes(showgrid=False)
    fig.update_yaxes(gridcolor="#ececec", zerolinecolor="#bdbdbd", title=y_title)
    return fig


# ------------------------------------------------------------------ filters
st.sidebar.title("🦉 Zippto Night Owl")
st.sidebar.caption("Filters apply to the Overview and Drill-down tabs.")
cities = ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]
bands = q("SELECT DISTINCT hour_band FROM orders ORDER BY 1").hour_band.tolist()
f_city = st.sidebar.multiselect("City", cities, default=cities)
f_band = st.sidebar.multiselect("Hour band", bands, default=bands)
f_week = st.sidebar.slider("Week (1 = 3 Aug, launch = week 9)", 1, 16, (9, 16))
f_group = st.sidebar.multiselect("Experiment group", ["free_delivery", "control"],
                                 default=["free_delivery", "control"])

WHERE = ("city IN (SELECT unnest(?)) AND hour_band IN (SELECT unnest(?)) "
         "AND week_no BETWEEN ? AND ? AND experiment_group IN (SELECT unnest(?))")
PARAMS = [f_city or cities, f_band or bands, f_week[0], f_week[1], f_group or ["free_delivery", "control"]]

# store-night cost with no orders is not in any order row; add it back when nights are in view
night_in_view = any(b.startswith("1 Night") for b in PARAMS[1]) and len(PARAMS[4]) == 2
unalloc = q("SELECT COALESCE(SUM(store_cost),0) c FROM store_nights WHERE night_orders = 0 "
            "AND city IN (SELECT unnest(?)) AND week_no BETWEEN ? AND ?",
            [PARAMS[0], f_week[0], f_week[1]]).c[0] if night_in_view else 0.0

st.title("Are late-night orders making or losing money?")
st.caption("Cleaned, delivered orders · times in IST · night = 00:00-04:00 · launch = 28 Sep 2026 (week 9)")

tabs = st.tabs(["Overview", "Drill-down", "Unit economics", "Experiment", "12 answers",
                "Data quality", "Forecast & bonus", "💬 Ask the data"])

# ================================================================== OVERVIEW
with tabs[0]:
    k = q(f"""SELECT COUNT(*) orders, SUM(gmv) gmv, AVG(gmv) aov,
                     (SUM(contribution_margin) - ?) / COUNT(*) cm_per_order,
                     100*AVG(on_time::INT) on_time
              FROM orders WHERE {WHERE}""", [unalloc] + PARAMS).iloc[0]
    rep = q(f"""SELECT 100.0*COUNT(*) FILTER (WHERE n>=2)/COUNT(*) r FROM
                (SELECT customer_id, COUNT(*) n FROM orders WHERE {WHERE} GROUP BY 1)""", PARAMS).r[0]
    if k.orders == 0:
        st.warning("No orders match these filters.")
    else:
        c = st.columns(3) + st.columns(3)
        c[0].metric("Orders", f"{k.orders:,.0f}")
        c[1].metric("GMV", f"Rs {k.gmv/1e7:,.2f} Cr")
        c[2].metric("AOV", f"Rs {k.aov:,.0f}")
        c[3].metric("Margin / order", f"Rs {k.cm_per_order:,.2f}")
        c[4].metric("Repeat rate", f"{rep:.1f}%", help="Customers with 2+ orders in the current selection")
        c[5].metric("On-time", f"{k.on_time:.1f}%")

        wk = q(f"""SELECT week_no, CASE WHEN is_night THEN 'night' ELSE 'day' END period,
                          COUNT(*) orders, AVG(contribution_margin) cm_per_order
                   FROM orders WHERE {WHERE} GROUP BY ALL ORDER BY 1""", PARAMS)
        a, b = st.columns(2)
        fig = px.bar(wk, x="week_no", y="orders", color="period", color_discrete_map=PERIOD_COLORS,
                     title="Orders per week, night vs day")
        fig.update_traces(marker_line_width=0)
        a.plotly_chart(base_layout(fig, y_title="orders"), width="stretch")
        fig = px.line(wk, x="week_no", y="cm_per_order", color="period", color_discrete_map=PERIOD_COLORS,
                      markers=True, title="Contribution margin per order (Rs) by week")
        fig.add_hline(y=0, line_color="#7a7a7a", line_width=1)
        fig.update_traces(line_width=2, marker_size=8)
        b.plotly_chart(base_layout(fig, y_title="Rs per order"), width="stretch")

        hr = q(f"""SELECT order_hour, COUNT(*) orders, AVG(contribution_margin) cm,
                          100*AVG(on_time::INT) on_time
                   FROM orders WHERE {WHERE} GROUP BY 1 ORDER BY 1""", PARAMS)
        hr["sign"] = hr.cm.apply(lambda v: "positive" if v >= 0 else "negative")
        fig = px.bar(hr, x="order_hour", y="cm", color="sign",
                     color_discrete_map={"positive": POS, "negative": NEG},
                     hover_data={"orders": ":,", "on_time": ":.1f", "sign": False},
                     title="Margin per order by hour of day (Rs)")
        fig.update_layout(showlegend=False)
        st.plotly_chart(base_layout(fig, 300, "Rs per order"), width="stretch")
        st.caption("Night margin includes each order's share of the Rs 2,300 store-night cost.")

# ================================================================== DRILL-DOWN
with tabs[1]:
    st.subheader("City → store → night")
    by_city = q(f"""SELECT city, COUNT(*) orders, ROUND(SUM(gmv)) gmv, ROUND(AVG(gmv),2) aov,
                           ROUND(SUM(contribution_margin)/COUNT(*),2) cm_per_order,
                           ROUND(100*AVG(on_time::INT),1) on_time_pct,
                           ROUND(100*SUM(refund_amount)/SUM(gmv),2) refund_rate_pct
                    FROM orders WHERE {WHERE} GROUP BY 1 ORDER BY gmv DESC""", PARAMS)
    st.dataframe(by_city, hide_index=True, width="stretch")
    pick = st.selectbox("Drill into a city", by_city.city.tolist() or cities)
    by_store = q(f"""SELECT store_id, COUNT(*) orders, COUNT(*) FILTER (WHERE is_night) night_orders,
                            ROUND(AVG(gmv),2) aov, ROUND(SUM(contribution_margin)/COUNT(*),2) cm_per_order,
                            ROUND(SUM(contribution_margin) FILTER (WHERE is_night)
                                  / NULLIF(COUNT(*) FILTER (WHERE is_night),0),2) night_cm_per_order,
                            ROUND(100*AVG(on_time::INT),1) on_time_pct
                     FROM orders WHERE {WHERE} AND city = ? GROUP BY 1 ORDER BY 1""", PARAMS + [pick])
    st.dataframe(by_store, hide_index=True, width="stretch")
    stores_with_nights = by_store[by_store.night_orders > 0].store_id.tolist()
    if stores_with_nights:
        s = st.selectbox("Drill into a night-enabled store", stores_with_nights)
        sn = q("""SELECT night_date, night_orders, store_cost,
                         night_orders * 1.0 night_orders_f FROM store_nights
                  WHERE store_id = ? AND week_no BETWEEN ? AND ? ORDER BY 1""", [s, f_week[0], f_week[1]])
        be = csv("city_breakeven.csv").set_index("city").loc[pick, "breakeven_orders_fee25"]
        fig = px.bar(sn, x="night_date", y="night_orders", title=f"{s}: orders per night vs break-even")
        fig.update_traces(marker_color=NIGHT, marker_line_width=0)
        fig.add_hline(y=be, line_dash="dash", line_color="#191919",
                      annotation_text=f"break-even at Rs 25 fee ≈ {be:.0f} orders", annotation_position="top left")
        st.plotly_chart(base_layout(fig, 320, "night orders"), width="stretch")
    else:
        st.info("No night orders for this city under the current filters (night-enabled stores are 00-03).")

# ================================================================== UNIT ECONOMICS
with tabs[2]:
    st.subheader("Margin build-up per order since launch (M2)")
    hb = csv("m2_by_hour_band.csv")
    night, day = hb.iloc[0], hb[hb.hour_band != hb.iloc[0].hour_band]
    day_w = (day[["orders"]].values * day.drop(columns=["hour_band", "orders"]).values).sum(0) / day.orders.sum()
    day_row = dict(zip(day.drop(columns=["hour_band", "orders"]).columns, day_w))
    c1, c2 = st.columns(2)
    for col, row, label in [(c1, night, "Night"), (c2, day_row, "Day")]:
        steps = [("GMV", row["gmv_per_order"], "absolute"),
                 ("Discount", -row["discount_per_order"], "relative"),
                 ("Cost of goods (78%)", -(row["gmv_per_order"] - row["discount_per_order"] - row["goods_margin_per_order"]), "relative"),
                 ("Delivery fee", row["delivery_fee_per_order"], "relative"),
                 ("Net revenue", row["net_revenue_per_order"], "total"),
                 ("Rider", -row["rider_cost_per_order"], "relative"),
                 ("Packaging", -row["packaging_per_order"], "relative"),
                 ("Store-night cost", -row["store_cost_per_order"], "relative"),
                 ("Contribution margin", row["cm_per_order"], "total")]
        fig = go.Figure(go.Waterfall(x=[s[0] for s in steps], y=[s[1] for s in steps],
                                     measure=[s[2] for s in steps],
                                     text=[f"{s[1]:,.1f}" for s in steps], textposition="outside",
                                     increasing=dict(marker_color=POS), decreasing=dict(marker_color=NEG),
                                     totals=dict(marker_color="#666666"), connector=dict(line_color="#bdbdbd")))
        fig.update_layout(title=f"{label}: Rs {row['cm_per_order']:,.2f}/order", showlegend=False)
        col.plotly_chart(base_layout(fig, 420, "Rs per order"), width="stretch")
    st.markdown("**By hour band**")
    st.dataframe(hb, hide_index=True, width="stretch")
    st.markdown("**Refund sensitivity** (the brief's margin ignores refunds; two bounds)")
    st.dataframe(csv("m2_refund_sensitivity.csv"), hide_index=True, width="stretch")
    st.markdown("**By city (night vs day)**")
    st.dataframe(csv("m2_by_city.csv"), hide_index=True, width="stretch")
    st.markdown("**Store-night break-even** (Rs 2,300 fixed cost ÷ margin per order before store cost)")
    st.dataframe(csv("city_breakeven.csv"), hide_index=True, width="stretch")

# ================================================================== EXPERIMENT
with tabs[3]:
    st.subheader("Free night delivery vs control (M4)")
    eff, bal, wkl = csv("experiment_effects.csv"), csv("experiment_balance.csv"), csv("experiment_weekly.csv")
    summ = js("experiment_summary.json")
    st.markdown(f"**{summ['n_treatment']:,}** free-delivery vs **{summ['n_control']:,}** control users, "
                "assigned once on 28 Sep. Intention-to-treat: every assigned user counts.")
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=eff.lift_pct, y=eff.metric, mode="markers", marker=dict(size=10, color=TREAT),
                             error_x=dict(type="data", symmetric=False, array=eff.lift_ci_high - eff.lift_pct,
                                          arrayminus=eff.lift_pct - eff.lift_ci_low, color=TREAT, thickness=2),
                             customdata=eff[["p_value"]], hovertemplate="%{y}<br>lift %{x:.1f}%<br>p = %{customdata[0]:.4f}<extra></extra>"))
    fig.add_vline(x=0, line_color="#7a7a7a")
    fig.update_layout(title="Lift vs control with 95% CI (%)", hovermode="closest")
    fig.update_yaxes(autorange="reversed")
    st.plotly_chart(base_layout(fig, 420), width="stretch")
    st.dataframe(eff.round(4), hide_index=True, width="stretch")

    fig = go.Figure()
    fig.add_trace(go.Scatter(x=list(wkl.week_no) + list(wkl.week_no[::-1]),
                             y=list(wkl.lift_ci_high) + list(wkl.lift_ci_low[::-1]), fill="toself",
                             fillcolor="rgba(37,125,224,0.15)", line=dict(width=0), hoverinfo="skip", name="95% CI"))
    fig.add_trace(go.Scatter(x=wkl.week_no, y=wkl.lift_pct, mode="lines+markers", name="weekly lift",
                             line=dict(color=TREAT, width=2), marker=dict(size=8)))
    fig.add_hline(y=0, line_color="#7a7a7a")
    sl = summ["weekly_lift_slope"]
    fig.update_layout(title=f"Novelty check: lift in night orders/user by week "
                            f"(trend {sl['slope_pct_points_per_week']:.1f} pts/week, p = {sl['p_value']:.3f})")
    st.plotly_chart(base_layout(fig, 340, "lift %"), width="stretch")
    st.markdown("**Randomisation checks**")
    st.dataframe(bal.round(4), hide_index=True, width="stretch")
    sc = summ["rollout_scenarios_per_night"]
    st.markdown(f"**Roll-out economics per night (all 42k users, store cost fixed at Rs {sc['everyone_pays_25']['store_cost_per_night']:,.0f}):** "
                f"everyone pays Rs 25 → Rs {sc['everyone_pays_25']['cm_per_night_after_store']:,.0f}/night; "
                f"everyone free → Rs {sc['everyone_free_delivery']['cm_per_night_after_store']:,.0f}/night.")

# ================================================================== 12 ANSWERS
with tabs[4]:
    st.subheader("The 12 business questions (M3)")
    ans = js("answers.json")
    for qid, a in ans.items():
        with st.expander(f"{qid}. {a['title']}", expanded=True):
            st.dataframe(pd.DataFrame(a["result"]), hide_index=True, width="stretch")
            st.code(a["sql"], language="sql")

# ================================================================== DATA QUALITY
with tabs[5]:
    st.subheader("Data quality log (M1)")
    st.dataframe(csv("data_quality_log.csv"), hide_index=True, width="stretch")
    st.markdown("Raw 340,249 rows → **316,981** cleaned delivered orders. "
                "Order of fixes: city map → UTC→IST → de-duplicate → drop tests → roll refunds onto orders → drop cancelled.")

# ================================================================== FORECAST & BONUS
with tabs[6]:
    st.subheader("4-week night demand forecast (weeks 17-20)")
    act, fcd, fcw, meta = csv("night_daily_actuals.csv"), csv("forecast_daily.csv"), csv("forecast_weekly.csv"), js("forecast_meta.json")
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=act.night_date, y=act.orders, name="actual", line=dict(color=NIGHT, width=2)))
    fig.add_trace(go.Scatter(x=list(fcd.night_date) + list(fcd.night_date[::-1]), y=list(fcd.hi95) + list(fcd.lo95[::-1]),
                             fill="toself", fillcolor="rgba(244,114,48,0.15)", line=dict(width=0), name="95% interval", hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=fcd.night_date, y=fcd.forecast, name="forecast (trend + weekday)", line=dict(color=DAY, width=2)))
    fig.add_trace(go.Scatter(x=fcd.night_date, y=fcd.naive, name="naive (repeat last week)", line=dict(color="#666666", width=2, dash="dot")))
    st.plotly_chart(base_layout(fig, 360, "night orders"), width="stretch")
    st.dataframe(fcw.round(0), hide_index=True)
    st.caption(f"Model {meta['model']}: trend {meta['trend_pct_per_week']:.1f}%/week. Backtest on the last 2 weeks: "
               f"MAPE {meta['backtest_mape_model_pct']:.1f}% (model) vs {meta['backtest_mape_naive_pct']:.1f}% (naive). "
               "The naive forecast won the backtest, so read the model as the downside case.")
    st.subheader("Do night users order more during the day too?")
    st.dataframe(csv("bonus_day_spillover.csv").round(3), hide_index=True)
    spill = csv("experiment_effects.csv").set_index("metric").loc["Day orders per assigned user (spillover)"]
    st.markdown(f"Causal check from the experiment: free night delivery changed day orders per user by "
                f"**{spill.lift_pct:+.1f}%** (95% CI {spill.lift_ci_low:+.1f}% to {spill.lift_ci_high:+.1f}%, p = {spill.p_value:.2f}). "
                "No evidence of a day-time habit effect.")

# ================================================================== ASK THE DATA
CHAT_UNAVAILABLE = ("The chat is temporarily unavailable (the AI service could not be reached for this "
                    "deployment). Every other tab works, and all 12 answers with their SQL are on the "
                    "**12 answers** tab.")


def chat_error_message(exc: Exception) -> tuple[str, bool]:
    """Turn an API error into a short message for the viewer.
    Returns (message, disable_chat_for_this_session). Account problems (no credit, bad
    key, no access) won't fix themselves within a visit, so the chat input is hidden;
    rate limits and outages are temporary, so the viewer may try again."""
    import anthropic
    if isinstance(exc, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
        return CHAT_UNAVAILABLE, True
    if isinstance(exc, anthropic.BadRequestError) and "credit balance" in str(exc).lower():
        return CHAT_UNAVAILABLE, True
    if isinstance(exc, (anthropic.RateLimitError, anthropic.InternalServerError, anthropic.APIConnectionError)):
        return "The AI service is busy right now. Please try again in a minute.", False
    return "Sorry, that question could not be answered. Try rephrasing it.", False

with tabs[7]:
    st.subheader("💬 Ask the data")
    st.caption("Claude writes DuckDB SQL, the app runs it read-only on the cleaned tables, and Claude "
               "answers from the result. Every query is shown so you can check the numbers.")
    try:
        key = st.secrets.get("ANTHROPIC_API_KEY")
    except Exception:  # no secrets file locally
        key = None
    if key:
        os.environ["ANTHROPIC_API_KEY"] = key
    if not os.environ.get("ANTHROPIC_API_KEY"):
        st.info("Chat is off: no ANTHROPIC_API_KEY is set for this deployment.")
    elif st.session_state.get("chat_down"):
        st.warning(CHAT_UNAVAILABLE)
    else:
        from ask_data import ask, make_readonly_db

        @st.cache_resource
        def chat_db():
            return make_readonly_db()

        st.session_state.setdefault("chat", [])
        examples = ["Which store has the worst night margin per order?",
                    "What is the night on-time % by city since launch?",
                    "How did night orders per week change after week 12 by experiment group?"]
        ex = st.columns(len(examples))
        clicked = next((e for i, e in enumerate(examples) if ex[i].button(e, width="stretch")), None)
        for turn in st.session_state.chat:
            with st.chat_message(turn["role"]):
                st.markdown(turn["content"])
                for qq in turn.get("queries", []):
                    with st.expander(f"SQL: {qq['purpose']}"):
                        st.code(qq["sql"], language="sql")
        prompt = st.chat_input("Ask about orders, margin, cities, the experiment...") or clicked
        if prompt:
            with st.chat_message("user"):
                st.markdown(prompt)
            with st.chat_message("assistant"), st.spinner("Querying..."):
                history = [{"role": t["role"], "content": t["content"]} for t in st.session_state.chat[-6:]]
                try:
                    out = ask(prompt, chat_db(), history)
                except Exception as exc:
                    print(f"chat error: {type(exc).__name__}: {exc}", flush=True)  # full detail in the app logs only
                    message, disable = chat_error_message(exc)
                    st.session_state.chat_down = st.session_state.get("chat_down") or disable
                    st.warning(message)
                    st.stop()  # don't record the failed turn in the chat history
                st.markdown(out["answer"])
                for qq in out["queries"]:
                    with st.expander(f"SQL: {qq['purpose']}"):
                        st.code(qq["sql"], language="sql")
                        if qq["df"] is not None:
                            st.dataframe(qq["df"], hide_index=True)
            st.session_state.chat += [{"role": "user", "content": prompt},
                                      {"role": "assistant", "content": out["answer"],
                                       "queries": [{"purpose": x["purpose"], "sql": x["sql"]} for x in out["queries"]]}]
