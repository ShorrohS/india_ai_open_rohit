---
title: Tomato Ads Analytics & AI Analyst
emoji: 🍅
colorFrom: red
colorTo: gray
sdk: docker
app_port: 7860
pinned: false
---

# Tomato Ads — Incrementality, Root-Cause & Read-Only AI Analyst

End-to-end analytics project evaluating **Tomato Boost** restaurant advertising across **6 months (6 Apr – 4 Oct 2026, 9 cities, 1.66M raw rows)**, isolating true causal incrementality from the staggered city rollout, diagnosing the Week-21 Kolkata GMV drop, and serving **dual interactive dashboards + a read-only AI Analyst (`POST /api/ask`) + a 2-page PDF readout**.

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
├── Dockerfile                # Hugging Face Spaces deployment (port 7860, auto-builds tomato.db)
├── .env.example              # Free-tier GROQ_API_KEY / GEMINI_API_KEY template
├── requirements.txt
├── etl/
│   ├── build_db.py           # Bronze -> Silver -> Gold SQLite warehouse (dim_*, fct_*, mart_*)
│   ├── run_tests.py          # 30 automated unique / not_null / FK / accepted_values / contract tests
│   └── run_questions.py      # Runs sql/q01.sql..q15.sql and writes reports/answers_table.md
├── semantic/
│   ├── metrics.yaml          # Single source of truth for metric definitions & ambiguity resolutions
│   ├── golden_queries.yaml   # Verified few-shot Q->SQL examples for the AI analyst
│   └── active_incidents.json # Operational incident registry (Kolkata W21 android 7.4.0)
├── sql/                      # q01.sql .. q15.sql matching reports/answers_table.md
├── analysis/
│   ├── incrementality.py     # M3: Staggered DiD, event study, Fisher test, heterogeneity
│   ├── week21_rca.py         # M4: LMDI decomposition, segment drill-down, rain check
│   └── bonus_modules.py      # Budget optimizer, 14-day GMV forecast, robust z>5 anomaly alerts
├── app/
│   ├── sql_guard.py          # 3-layer read-only guard (regex + AST/tokenizer + SQLite mode=ro authorizer)
│   ├── agent.py              # 5-step Python AI analyst (Groq primary, Gemini-3-Flash fallback, SQL fallback)
│   ├── main.py               # FastAPI server exposing /, /api/ask, /api/dashboard/*, /report.pdf
│   └── static/index.html     # Dual dashboards (Ads Ops, Restaurant View, Bonus, AI Analyst chat)
├── eval/
│   ├── questions_20.json     # 20-question eval suite (factual, causal, RCA, ambiguous, safety)
│   └── run_eval.py           # Automated scorer writing reports/eval_report.md
└── reports/
    ├── DATA_DICTIONARY.md    # M1 schema, data quality fixes & ambiguity log
    ├── answers_table.md      # M2 generated answers (15 questions)
    ├── eval_report.md        # M6 evaluation report (20/20 offline)
    ├── executive_readout.html
    ├── executive_readout.pdf # M7 2-page Executive Readout (Page 1 = standalone CFO Memo)
    ├── incrementality.json
    ├── week21_rca.json
    └── bonus.json
```

---

## Quickstart (Local)

```bash
pip install -r requirements.txt
python etl/build_db.py --raw-dir path/to/tomato_ads_v1
python etl/run_tests.py
python etl/run_questions.py
python analysis/incrementality.py
python analysis/week21_rca.py
python analysis/bonus_modules.py
python eval/run_eval.py

# Optional free-tier LLM keys for open-ended text-to-SQL
export GROQ_API_KEY="your_groq_key"
export GEMINI_API_KEY="your_gemini_key"

uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open:
- Dashboards & AI chat: `http://127.0.0.1:8000/`
- 2-page PDF report: `http://127.0.0.1:8000/report.pdf`
- API health check: `http://127.0.0.1:8000/health`

---

## API Contract (`POST /api/ask`)

```json
Request:  {"question": "What was total GMV over the six months?"}
Response: {"answer": "Result: delivered_orders=766975, gmv_inr=440228493.0, ...", "value": 440228493.0, "sql": "SELECT ..."}
```

- **Read-only safety:** Refuses writes/DDL/DML with `value: null, sql: null` via regex gate, AST/tokenizer check, and SQLite `mode=ro` + kernel `set_authorizer`.
- **Ambiguity handling:** Asks back with `value: null, sql: null` on underspecified questions (e.g., *"What is the ROAS?"*, *"Which city is the best?"*, *"What happened last week?"*).

---

## Deploy on Hugging Face Spaces (Docker)

1. Create a new **Space** → SDK: **Docker** → **Public**.
2. Push this repo (or connect GitHub Actions / Hugging Face remote).
3. In **Settings → Variables and secrets**, add optional secrets: `GROQ_API_KEY` and `GEMINI_API_KEY`.
4. The `Dockerfile` automatically downloads the dataset, builds `data/tomato.db`, runs all 30 DQ tests, and starts FastAPI on port `7860` with zero login required.
