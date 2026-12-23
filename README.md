# Zippto Night Owl: are late-night orders making or losing money?

Data Analyst (Gen AI) · Round 2 build.

- **Live dashboard:** https://zippto-night-owl-jayasankar.streamlit.app
- **Report + CFO memo:** [`report/report.pdf`](report/report.pdf)
- **Answer table (12 questions + SQL):** [`outputs/answers.md`](outputs/answers.md)

## The answer in one line
Night orders lose **Rs 21.52 each**, while day orders make **Rs 97.17**. The cause is the fixed Rs 2,300 store-night cost.

Only Bengaluru and Mumbai have enough night volume to cover it, at about 37 orders per store-night with the Rs 25 fee. Free delivery lifted night orders by 14.9%, but the lift faded to zero by week 16 and cut margin.

## Repo map
| Path | What it does |
|---|---|
| `sql/01_clean.sql` | Raw orders → clean delivered orders: city map, UTC→IST, de-duplicate, drop tests, roll refunds onto orders |
| `sql/02_economics.sql` | Margin lines per order, store-night cost spine, M2 tables, refund sensitivity |
| `sql/03_questions.sql` | The 12 business questions, one labelled query each |
| `src/pipeline.py` | Runs the SQL; writes the data-quality log, the answer table and the parquet files for the dashboard |
| `src/experiment.py` | Experiment readout: SRM and balance, ITT effects with CIs, CUPED, user bootstrap, weekly novelty check |
| `src/bonus.py` | Day-ordering spillover, 4-week forecast with backtest, city break-even |
| `src/verify.py` | Independent pandas recomputation of 11 answers from the raw CSV |
| `src/ask_data.py` | "Ask the data": Claude writes SQL, which runs on a locked read-only DuckDB |
| `src/build_report.py` | `report/report.md` → HTML → PDF |
| `streamlit_app.py` | The dashboard |
| `data/raw/` | The dataset as supplied (v1.1) |
| `data/processed/` | Pipeline outputs read by the dashboard |
| `outputs/` | CSV, JSON and Markdown results |

## Run it
```
pip install -r requirements.txt
python src/pipeline.py
python src/experiment.py
python src/bonus.py
python src/verify.py
streamlit run streamlit_app.py
```

The chat tab needs an Anthropic API key. Locally, set `ANTHROPIC_API_KEY`. On Streamlit Community Cloud, add it under *App settings → Secrets* as `ANTHROPIC_API_KEY = "..."`. Without a key, the rest of the dashboard still works.
