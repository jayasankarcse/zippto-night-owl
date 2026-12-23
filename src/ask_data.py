"""
"Ask the data": a natural-language question -> Claude writes DuckDB SQL ->
we run it read-only on the cleaned tables -> Claude answers from the result.

Why a tool loop and not "let the model answer": the model never sees or
invents numbers on its own. Every figure in an answer comes from a SQL query
that the app shows to the user, so anyone can check it.

Guardrails
  * Only SELECT / WITH statements, one statement per call.
  * The DuckDB connection is in-memory, loaded from parquet, and then locked:
    enable_external_access = false (no reading or writing files, no network)
    and lock_configuration = true (the model cannot switch it back on).
  * Results are capped at 200 rows before they go back to the model.
  * At most 6 tool calls per question.
"""
from __future__ import annotations

from pathlib import Path
import json
import re

import duckdb

ROOT = Path(__file__).resolve().parents[1]
PROC = ROOT / "data" / "processed"
MODEL = "claude-opus-5-5"
MAX_TOOL_CALLS = 6
MAX_ROWS = 200

SCHEMA_DOC = """
Tables (DuckDB). All timestamps are IST. Data covers 3 Aug - 22 Nov 2026 (16 weeks).

orders  -- one row per CLEANED, DELIVERED order (dedup, test orders removed, cities fixed)
  order_id, customer_id, store_id, rider_id, city ('Bengaluru','Mumbai','Gurugram','Hyderabad'),
  created_at_ist TIMESTAMP, order_date DATE, order_hour INT (0-23),
  is_night BOOL (00:00-04:00 IST), since_launch BOOL (on/after 2026-09-28),
  week_no INT (1-16; launch = week 9),
  hour_band ('1 Night 00-04','2 Morning 06-12','3 Afternoon 12-17','4 Evening 17-22','5 Late 22-24'),
  gmv, discount, delivery_fee, promo_code, promised_minutes, delivered_minutes, on_time BOOL,
  refund_amount (>=0, refunds rolled up to the original order), is_refunded BOOL,
  experiment_group ('free_delivery','control'),
  net_revenue (=0.22*(gmv-discount)+delivery_fee), rider_cost, packaging_cost,
  cm_before_store (=net_revenue-rider_cost-packaging_cost),
  store_cost_alloc (night store cost share), contribution_margin (=cm_before_store-store_cost_alloc)

store_nights -- one row per night-enabled store per night since launch
  store_id, city, night_date, week_no, night_orders, store_cost (Rs 2,300)

assignment -- customer_id, experiment_group, assigned_at (all 2026-09-28)
customers  -- customer_id, city, signup_date

Definitions: AOV = AVG(gmv). Net GMV = SUM(gmv - refund_amount).
On-time % = AVG(on_time). Contribution margin per order = SUM(contribution_margin)/COUNT(*).
Experiment metrics per assigned user divide by the count in `assignment`, not by orderers.
"""

SYSTEM_PROMPT = f"""You are the analyst behind Zippto's Night Owl dashboard. Zippto is a
10-minute grocery app that launched midnight-to-4 AM delivery. You answer business
questions about the data below by calling the run_sql tool.

{SCHEMA_DOC}

How to work:
- Get every number you state from a run_sql result. If a question cannot be answered from
  these tables, say so plainly and say what data would be needed.
- Prefer one clear query. Round money to 2 decimals and percentages to 1 or 2.
- Answer in 2-5 short sentences for a business reader, lead with the number, and add one
  line of caveat when the result is easy to misread (for example store cost is a fixed
  cost, or a difference that may not be statistically significant).
- Money is Indian rupees; write it as Rs."""

RUN_SQL_TOOL = {
    "name": "run_sql",
    "description": ("Run one read-only DuckDB SELECT (or WITH ... SELECT) query against the "
                    "tables orders, store_nights, assignment, customers. Returns up to "
                    f"{MAX_ROWS} rows as JSON. Use it for every number you report."),
    "input_schema": {
        "type": "object",
        "properties": {
            "sql": {"type": "string", "description": "A single SELECT or WITH query."},
            "purpose": {"type": "string", "description": "One short line: what this query answers."},
        },
        "required": ["sql", "purpose"],
        "additionalProperties": False,
    },
    "strict": True,
}


def make_readonly_db() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    for name, file in [("orders", "orders_econ"), ("store_nights", "store_nights"),
                       ("assignment", "experiment_assignment"), ("customers", "customers")]:
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM read_parquet('{(PROC / (file + '.parquet')).as_posix()}')")
    con.execute("SET enable_external_access = false")
    con.execute("SET lock_configuration = true")
    return con


_ALLOWED = re.compile(r"^\s*(select|with)\b", re.I)


def run_sql(con: duckdb.DuckDBPyConnection, sql: str) -> tuple[bool, str, object]:
    """Returns (ok, text_for_model, dataframe_or_None)."""
    stmt = sql.strip().rstrip(";")
    if not _ALLOWED.match(stmt) or ";" in stmt:
        return False, "Error: only a single SELECT or WITH query is allowed.", None
    try:
        df = con.cursor().execute(stmt).df()  # own cursor: the connection is shared across sessions
    except Exception as exc:  # DuckDB errors go back to the model so it can fix the query
        return False, f"Error: {exc}", None
    shown = df.head(MAX_ROWS)
    payload = {"row_count": len(df), "rows": json.loads(shown.to_json(orient="records", date_format="iso"))}
    if len(df) > MAX_ROWS:
        payload["note"] = f"truncated to the first {MAX_ROWS} rows"
    return True, json.dumps(payload, default=str), shown


def ask(question: str, con: duckdb.DuckDBPyConnection, history: list | None = None) -> dict:
    """Answer one question. Returns {"answer": str, "queries": [{"purpose","sql","ok","df"}]}.
    `history` is a list of earlier {"role","content"} text turns for follow-ups."""
    import anthropic  # imported here so the dashboard still runs without the package/key

    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY (Streamlit secrets set it)
    messages = list(history or []) + [{"role": "user", "content": question}]
    queries = []

    for _ in range(MAX_TOOL_CALLS + 1):
        response = client.beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            system=SYSTEM_PROMPT,
            tools=[RUN_SQL_TOOL],
            messages=messages,
            thinking={"type": "adaptive"},
            output_config={"effort": "medium"},
            # if a safety classifier declines, the API retries on a fallback model in the same call
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if response.stop_reason == "refusal":
            return {"answer": "The model declined to answer this question.", "queries": queries}
        if response.stop_reason != "tool_use":
            text = "\n".join(b.text for b in response.content if b.type == "text").strip()
            return {"answer": text or "(no answer)", "queries": queries}

        messages.append({"role": "assistant", "content": response.content})
        results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            sql = block.input.get("sql", "")
            ok, text, df = run_sql(con, sql)
            queries.append({"purpose": block.input.get("purpose", ""), "sql": sql, "ok": ok, "df": df})
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": text,
                            "is_error": not ok})
        if len(queries) >= MAX_TOOL_CALLS:
            results.append({"type": "text", "text": "Tool budget reached. Answer now from the results you have."})
        messages.append({"role": "user", "content": results})

    return {"answer": "Stopped: too many tool calls for one question.", "queries": queries}


if __name__ == "__main__":  # quick test: python src/ask_data.py "your question"
    import sys
    db = make_readonly_db()
    out = ask(" ".join(sys.argv[1:]) or "What is the night on-time % by city since launch?", db)
    for q in out["queries"]:
        print("--", q["purpose"], "\n", q["sql"], "\n", q["df"])
    print(out["answer"])
