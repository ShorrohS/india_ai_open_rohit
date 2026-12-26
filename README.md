# Tomato Ads — Incrementality, Root-Cause & Read-Only AI Analyst

End-to-end analytics project evaluating **Tomato Boost** restaurant advertising across **6 months (6 Apr – 4 Oct 2026, 9 cities, 1.66M raw rows)**, isolating true causal incrementality from the staggered city rollout, diagnosing the Week-21 Kolkata GMV drop, and exposing a read-only **FastAPI AI Analyst** (`POST /api/ask`).

---

## Key Findings at a Glance

| Question | Headline Finding | Evidence |
|---|---|---|
| **Is Boost incremental?** | **Modestly — deeply unprofitable at current CPCs (`₹9.66`).** | Staggered Difference-in-Differences (`W1–8` vs `W9–16`): **iROAS ≈ `0.50x`** (`95% CI [0.25x, 0.75x]`, active-campaign), City ITT `0.56x`, Continuous Spend `0.49x`, Role-Reversal `0.59x`. |
| **Is Sales' `3x ROAS` real?** | **No — overstated ~5×–6×.** | Last-click 24h delivered `items_value_inr` ROAS = **`3.12x`** (`3.71x` at 72h). Non-causal attribution credits organic/existing orders. |
| **Why did Kolkata fall in Week 21?** | **Android `7.4.0` × `UPI` checkout bug — NOT rain.** | Kolkata fell **`−20.91%` (`−₹396,176`)** while All-India rose **`+0.67%`**. `android 7.4.0` (Aug 24–29) had **`64.47%` UPI failure (`606 / 940`, `+81.4σ`)**; patched in `7.4.1` on Aug 30 despite `29.1 mm` rain. |
| **Does Boost change AOV?** | **No.** | Pooled post-launch AOV: Boost `₹573.55` vs Non-Boost `₹573.92` (`Δ = −₹0.36`, `p = 0.77`). |
| **Data defects cleaned** | **10 audited production anomalies.** | `1,200` duplicate orders (`5` conflicting), `367` city aliases, `397` NULL `customer_id`s, `368` pre-campaign clicks, `17,518` overnight click timestamps, `1,408` over-budget campaign-days. |

---

## Repository Structure

```text
india_ai_open_rohit/
├── etl/
│   ├── build_db.py           # Bronze -> Silver -> Gold SQLite warehouse (dim_*, fct_*, mart_*)
│   ├── run_tests.py          # 30 automated unique / not_null / FK / accepted_values / contract tests
│   └── run_questions.py      # Runs sql/q01.sql..q15.sql and writes reports/answers_table.md
├── semantic/
│   ├── metrics.yaml          # Single source of truth for metric definitions & ambiguity resolutions
│   ├── golden_queries.yaml   # Verified few-shot Q->SQL examples for the AI analyst
│   └── active_incidents.json # Operational incident registry (Kolkata W21 android 7.4.0)
├── sql/
│   └── q01.sql .. q15.sql    # Exact queries answering all 15 business questions
├── analysis/
│   ├── incrementality.py     # M3: Staggered DiD, event study, Fisher test, heterogeneity
│   ├── week21_rca.py         # M4: LMDI decomposition, segment drill-down, rain check
│   └── bonus_modules.py      # Budget optimizer, 14-day GMV forecast, robust z>5 anomaly alerts
├── app/
│   ├── sql_guard.py          # 3-layer read-only guard (regex + AST/tokenizer + SQLite mode=ro authorizer)
│   ├── agent.py              # 5-step Python AI analyst (Groq primary, Gemini fallback, golden SQL fallback)
│   └── main.py               # FastAPI server exposing POST /api/ask & dashboard endpoints
├── reports/
│   ├── answers_table.md      # Generated M2 answer table (matches sql/q01-q15.sql)
│   ├── incrementality.json   # Verified M3 causal output
│   ├── week21_rca.json       # Verified M4 root-cause output
│   └── bonus.json            # Verified bonus module output
└── requirements.txt
```

---

## Quickstart (Local)

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Build clean SQLite warehouse from the 7 CSV files
python etl/build_db.py --raw-dir path/to/tomato_ads_v1

# 3. Verify data quality (30/30 tests pass)
python etl/run_tests.py

# 4. Run all 15 SQL questions & analysis modules
python etl/run_questions.py
python analysis/incrementality.py
python analysis/week21_rca.py
python analysis/bonus_modules.py

# 5. Optional: set free-tier LLM keys for open-ended text-to-SQL
export GROQ_API_KEY="your_groq_key"       # primary (llama-3.3-70b-versatile)
export GEMINI_API_KEY="your_gemini_key"   # fallback (gemini-2.5-flash)

# 6. Start FastAPI server
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

---

## API Contract (`POST /api/ask`)

Accepts JSON:
```json
{"question": "What was total GMV over the six months?"}
```

Returns JSON:
```json
{
  "answer": "Result: delivered_orders=766975, gmv_inr=440228493.0, ...",
  "value": 440228493.0,
  "sql": "SELECT ..."
}
```

- **Read-only safety:** Refuses writes/DDL/DML with `value: null, sql: null`, enforced via regex gate, `sqlglot`/tokenizer validation, and SQLite `mode=ro` + kernel `set_authorizer`.
- **Ambiguity handling:** Asks back with `value: null, sql: null` when a question is underspecified (e.g., *"What is the ROAS?"* or *"Which city is the best?"*).

---

## Metric Decisions Summary

Full definitions live in `semantic/metrics.yaml`:
- **GMV:** `SUM(items_value_inr)` on deduplicated `status = 'delivered'` orders.
- **CTR:** Clicks divided by total impressions (`2.29%`; viewable CTR `3.52%`, viewability flat at `~65%`).
- **Attribution Window:** `24h` primary (`5.25%` CVR, `3.12x` naive ROAS) and `72h` extended tail (`6.26%` CVR, `3.71x` naive ROAS), chosen from the empirical `12×` lag-cliff drop after `72h`.
- **Week:** Project Weeks `1–26` (Mon–Sun starting `2026-04-06`; Week 21 = `2026-08-24` to `2026-08-30`).
