"""
Run the whole SQL pipeline end to end.

    python src/pipeline.py        (run from the repo root)

1. sql/01_clean.sql      raw -> clean delivered orders
2. sql/02_economics.sql  margin lines per order, store-night costs
3. data quality log      outputs/data_quality_log.csv (+ .md)
4. sql/03_questions.sql  the 12 answers -> outputs/answers.md / answers.json
5. exports               data/processed/*.parquet for the dashboard
"""
from pathlib import Path
import json
import re

import duckdb

ROOT = Path(__file__).resolve().parents[1]
SQL = ROOT / "sql"
OUT = ROOT / "outputs"
PROC = ROOT / "data" / "processed"


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()  # in-memory: the pipeline rebuilds everything each run
    con.execute(f"SET file_search_path = '{ROOT.as_posix()}'")
    return con


def run_file(con, name: str) -> None:
    con.execute((SQL / name).read_text(encoding="utf-8"))


def one(con, sql: str):
    return con.execute(sql).fetchone()[0]


def data_quality_log(con) -> list[dict]:
    """Every issue with rows affected, the fix, and counts before and after."""
    raw = one(con, "SELECT COUNT(*) FROM raw_orders")
    typed = one(con, "SELECT COUNT(*) FROM orders_typed")
    dedup = one(con, "SELECT COUNT(*) FROM orders_dedup")
    no_test = one(con, "SELECT COUNT(*) FROM orders_no_test")
    clean = one(con, "SELECT COUNT(*) FROM orders_clean")

    # sanity checks: the fixes must be complete
    assert one(con, "SELECT COUNT(*) FROM orders_typed WHERE city IS NULL") == 0, "unmapped city"
    assert one(con, "SELECT COUNT(*) FROM orders_typed WHERE created_at_ist IS NULL") == 0, "bad timestamp"
    assert one(con, """SELECT COUNT(*) FROM (SELECT order_id FROM orders_typed
                       GROUP BY 1 HAVING COUNT(DISTINCT created_at_ist) > 1)""") == 0, \
        "duplicate pair disagrees on time after UTC fix"
    assert one(con, """SELECT COUNT(*) FROM orders_typed WHERE is_test <> (customer_id = 'C_TEST_QA')
                       OR is_test <> (order_id LIKE 'T%')""") == 0, "test-order signals disagree"
    assert one(con, """SELECT COUNT(*) FROM refunds r LEFT JOIN orders_clean o USING (order_id)
                       WHERE o.order_id IS NULL""") == 0, "refund without its original order"

    rows = [
        dict(issue="City spellings (13 raw values for 4 cities: 'Bombay', 'BLR', 'Gurgaon', 'hyderabad ' ...)",
             rows_affected=one(con, "SELECT COUNT(*) FROM orders_typed WHERE city_raw <> city"),
             fix="lower + trim, then map through city_map to 4 canonical names",
             rows_before=raw, rows_after=typed),
        dict(issue="UTC and IST timestamps mixed (legacy_pos writes UTC with 'Z'; app writes IST)",
             rows_affected=one(con, "SELECT COUNT(*) FROM orders_typed WHERE is_utc_raw"),
             fix="UTC rows + 5h30m; all times in IST before any night/day split",
             rows_before=typed, rows_after=typed),
        dict(issue="Delivered orders that would flip night/day if UTC were left unfixed (why it matters)",
             rows_affected=one(con, """SELECT COUNT(*) FROM orders_typed
                 WHERE status='DELIVERED' AND NOT is_test AND is_utc_raw
                 AND (hour(strptime(created_at_raw,'%Y-%m-%dT%H:%M:%SZ')) < 4)
                    <> (hour(created_at_ist) < 4)"""),
             fix="(impact check, fixed by the UTC row above)",
             rows_before=None, rows_after=None),
        dict(issue="Duplicate order rows (same order_id twice; exact copies or app + legacy_pos copies)",
             rows_affected=typed - dedup,
             fix="keep 1 row per order_id, prefer the app copy",
             rows_before=typed, rows_after=dedup),
        dict(issue="Test orders (is_test=True, customer C_TEST_QA, ids 'T...', GMV Rs 1)",
             rows_affected=dedup - no_test,
             fix="drop; all four signals agree",
             rows_before=dedup, rows_after=no_test),
        dict(issue="Refunds stored as separate negative rows (status REFUNDED, id '<order>-R')",
             rows_affected=one(con, "SELECT COUNT(*) FROM orders_no_test WHERE status='REFUNDED'"),
             fix="sum per original order -> refund_amount column; use the ORIGINAL order time",
             rows_before=no_test, rows_after=None),
        dict(issue="Refunds whose own timestamp falls in a different night/day or launch bucket",
             rows_affected=one(con, """SELECT COUNT(*) FROM orders_no_test r
                 JOIN orders_clean o ON o.order_id = replace(r.order_id,'-R','')
                 WHERE r.status='REFUNDED' AND ((hour(r.created_at_ist)<4) <> o.is_night
                   OR (r.created_at_ist >= TIMESTAMP '2026-09-28') <> o.since_launch)"""),
             fix="attribute by original order (refund_amount sits on the order row)",
             rows_before=None, rows_after=None),
        dict(issue="Cancelled orders (no delivery, no revenue)",
             rows_affected=one(con, "SELECT COUNT(*) FROM orders_no_test WHERE status='CANCELLED'"),
             fix="excluded from delivered-order analysis",
             rows_before=no_test, rows_after=clean),
    ]
    return rows


def split_questions(text: str) -> list[tuple[str, str, str]]:
    """Split 03_questions.sql into (id, title, query) on lines '-- @Qn: title'."""
    parts = re.split(r"^-- @(Q\d+): (.*)$", text, flags=re.M)
    out = []
    for i in range(1, len(parts), 3):
        out.append((parts[i], parts[i + 1].strip(), parts[i + 2].strip()))
    return out


def md_table(df) -> str:
    cols = list(df.columns)
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for row in df.itertuples(index=False):
        lines.append("| " + " | ".join(f"{v:,.2f}" if isinstance(v, float) else f"{v:,}" if isinstance(v, int) else str(v)
                                       for v in row) + " |")
    return "\n".join(lines)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    PROC.mkdir(parents=True, exist_ok=True)
    con = connect()

    print("1/5 cleaning ...")
    run_file(con, "01_clean.sql")
    print("2/5 economics ...")
    run_file(con, "02_economics.sql")

    print("3/5 data quality log ...")
    dq = data_quality_log(con)
    import pandas as pd
    dq_df = pd.DataFrame(dq)
    for col in ["rows_before", "rows_after"]:
        dq_df[col] = dq_df[col].astype("Int64")
    dq_df.to_csv(OUT / "data_quality_log.csv", index=False)
    (OUT / "data_quality_log.md").write_text(md_table(dq_df.astype(object).where(dq_df.notna(), "")), encoding="utf-8")

    print("4/5 the 12 questions ...")
    answers_md = ["# Answer table: the 12 business questions\n",
                  "Generated by `src/pipeline.py` from `sql/03_questions.sql`. Do not edit by hand.\n"]
    answers_json = {}
    for qid, title, query in split_questions((SQL / "03_questions.sql").read_text(encoding="utf-8")):
        df = con.execute(query).df()
        answers_json[qid] = {"title": title, "result": df.to_dict(orient="records"), "sql": query}
        answers_md += [f"## {qid}. {title}\n", md_table(df), "\n<details><summary>SQL</summary>\n",
                       f"```sql\n{query}\n```\n</details>\n"]
    (OUT / "answers.md").write_text("\n".join(answers_md), encoding="utf-8")
    (OUT / "answers.json").write_text(json.dumps(answers_json, indent=2, default=str), encoding="utf-8")

    for t in ["m2_by_hour_band", "m2_by_city", "m2_refund_sensitivity"]:
        con.execute(f"SELECT * FROM {t}").df().to_csv(OUT / f"{t}.csv", index=False)

    print("5/5 exports ...")
    for t in ["orders_econ", "store_nights"]:
        con.execute(f"COPY {t} TO '{(PROC / (t + '.parquet')).as_posix()}' (FORMAT parquet, COMPRESSION zstd)")
    con.execute(f"""COPY (SELECT * FROM read_csv('data/raw/experiment_assignment.csv'))
                    TO '{(PROC / 'experiment_assignment.parquet').as_posix()}' (FORMAT parquet)""")
    con.execute(f"""COPY (SELECT * FROM read_csv('data/raw/customers.csv'))
                    TO '{(PROC / 'customers.parquet').as_posix()}' (FORMAT parquet)""")
    print("done. See outputs/answers.md")


if __name__ == "__main__":
    main()
