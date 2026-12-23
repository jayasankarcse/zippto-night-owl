"""
Independent check of the SQL answers, written in pandas from the RAW csv
without reusing any SQL. If both paths agree, the cleaning logic is not an
artefact of one implementation.

    python src/verify.py      (after src/pipeline.py)
"""
from pathlib import Path
import json

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"

raw = pd.read_csv(RAW / "orders.csv", dtype=str)
cost = json.loads((RAW / "cost_sheet.json").read_text())
rider = pd.read_csv(RAW / "cost_rider_by_hour.csv").set_index("hour").rider_cost_per_order
stores = pd.read_csv(RAW / "stores.csv")
assign = pd.read_csv(RAW / "experiment_assignment.csv")

utc = raw.created_at.str.endswith("Z")
ts = pd.Series(pd.NaT, index=raw.index, dtype="datetime64[ns]")
ts[utc] = pd.to_datetime(raw.created_at[utc], format="%Y-%m-%dT%H:%M:%SZ") + pd.Timedelta(minutes=330)
ts[~utc] = pd.to_datetime(raw.created_at[~utc], format="%Y-%m-%d %H:%M:%S")
df = raw.assign(ts=ts)
for c in ["gmv", "discount", "delivery_fee", "delivered_minutes"]:
    df[c] = df[c].astype(float)
df["promised_minutes"] = df.promised_minutes.astype(int)

n_dup = len(df) - df.order_id.nunique()
df = df.sort_values("source_system").drop_duplicates("order_id")   # 'app' sorts before 'legacy_pos'
df = df[df.is_test != "True"]
ref = df[df.status == "REFUNDED"].assign(order_id=lambda d: d.order_id.str.replace("-R", "", regex=False))
ref = ref.groupby("order_id").gmv.sum().mul(-1)
d = df[df.status == "DELIVERED"].copy()
d["refund"] = d.order_id.map(ref).fillna(0)
d["night"] = d.ts.dt.hour < 4
d["post"] = d.ts >= "2026-09-28"
p = d[d.post]
p_night = p[p.night]

d["cm_var"] = (cost["gross_margin_on_goods"] * (d.gmv - d.discount) + d.delivery_fee
               - d.ts.dt.hour.map(rider) - cost["packaging_cost_per_order"])
nights = pd.date_range("2026-09-28", d.ts.dt.normalize().max())
store_cost = stores.night_enabled.sum() * len(nights) * cost["night_store_cost_per_store_per_night_inr"]
pn = d[d.post & d.night]
pd_ = d[d.post & ~d.night]

per_user = pn.merge(assign, on="customer_id").groupby("experiment_group").size() / assign.groupby("experiment_group").size()

checks = {
    "Q1 delivered orders": len(d),
    "Q3 night share %": round(100 * len(p_night) / len(p), 2),
    "Q4 night AOV": round(p_night.gmv.mean(), 2),
    "Q5 night on-time %": round(100 * (p_night.delivered_minutes <= p_night.promised_minutes).mean(), 2),
    "Q6 night CM/order": round((pn.cm_var.sum() - store_cost) / len(pn), 2),
    "Q6 day CM/order": round(pd_.cm_var.mean(), 2),
    "Q8 night repeat %": round(100 * (p_night.groupby("customer_id").size() >= 2).mean(), 2),
    "Q9 night refund %": round(100 * p_night.refund.sum() / p_night.gmv.sum(), 2),
    "Q10 duplicates": n_dup,
    "Q11 UTC rows": int(utc.sum()),
    "Q12 lift %": round(100 * (per_user["free_delivery"] / per_user["control"] - 1), 2),
}
sql = json.loads((ROOT / "outputs" / "answers.json").read_text())
sql_vals = {
    "Q1 delivered orders": sql["Q1"]["result"][0]["delivered_orders"],
    "Q3 night share %": sql["Q3"]["result"][0]["night_share_pct"],
    "Q4 night AOV": sql["Q4"]["result"][0]["aov_gmv"],
    "Q5 night on-time %": sql["Q5"]["result"][0]["on_time_pct"],
    "Q6 night CM/order": sql["Q6"]["result"][0]["cm_per_order"],
    "Q6 day CM/order": sql["Q6"]["result"][1]["cm_per_order"],
    "Q8 night repeat %": sql["Q8"]["result"][0]["night_repeat_rate_pct"],
    "Q9 night refund %": sql["Q9"]["result"][0]["refund_rate_pct"],
    "Q10 duplicates": sql["Q10"]["result"][0]["duplicate_rows_removed"],
    "Q11 UTC rows": sql["Q11"]["result"][0]["raw_rows_in_utc"],
    "Q12 lift %": sql["Q12"]["result"][0]["lift_vs_control_pct"],
}
ok = True
for k, v in checks.items():
    same = np.isclose(float(v), float(sql_vals[k]), atol=0.011)
    ok &= same
    print(f"{'OK ' if same else 'DIFF'} {k:22s} pandas={v}  sql={sql_vals[k]}")
print("ALL MATCH" if ok else "MISMATCH FOUND")
