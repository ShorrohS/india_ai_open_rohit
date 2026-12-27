"""
Step 6B: Simple 5-Step Python AI Analyst Pipeline (no heavy frameworks).

Flow:
  1. Safety check      -> refuse writes/DDL/DML before touching LLM or DB.
  2. Ambiguity check   -> ask back (value=null, sql=null) when question is unclear.
  3. Route & context   -> causal DiD tool / Week-21 RCA tool / SQL synthesizer.
  4. Validate & run    -> read-only SQLite + up to 3 self-correction retries on error.
  5. Format response   -> exact {"answer", "value", "sql"} JSON contract.

LLM Priority (all free tiers):
  1. Groq API   (GROQ_API_KEY)   -> llama-3.3-70b-versatile
  2. Gemini API (GEMINI_API_KEY) -> gemini-2.5-flash
  3. Deterministic golden-SQL matcher when no API key is configured.
"""

import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import httpx
import yaml

from app.sql_guard import execute_readonly_query, is_write_request

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "tomato.db"
SEMANTIC_DIR = ROOT / "semantic"
REPORTS_DIR = ROOT / "reports"


def _load_dotenv(env_path: Path) -> None:
    """Zero-dependency .env loader (never overrides real environment/HF Secrets)."""
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv(ROOT / ".env")

SCHEMA_SUMMARY = """
SQLite tables (read-only):
- dim_restaurants(restaurant_id, name, city, cuisine, rating, avg_item_price, onboarded_at, is_early_cohort, is_advertiser, city_launch_date)
- dim_campaigns(campaign_id, restaurant_id, start_date, end_date, cpc_bid_inr, daily_budget_inr, objective)
- dim_calendar(date, city, week_num, rain_mm, is_festival, festival_name)
- fct_orders(order_id, restaurant_id, customer_id, city, raw_city, order_ts, order_date, week_num, platform, app_version, payment_method, items_value_inr, delivery_fee_inr, discount_inr, status, is_null_customer, is_city_alias_fixed)
- fct_ad_clicks(click_id, restaurant_id, customer_id, campaign_id, city, click_ts, click_date, week_num, cost_inr, platform, is_pre_campaign, is_overnight_click)
- fct_ad_impressions(campaign_id, restaurant_id, city, date, week_num, impressions, viewable_impressions, is_pre_campaign)
- fct_sessions(city, date, week_num, platform, app_version, sessions)
- fct_attribution(click_id, campaign_id, restaurant_id, customer_id, city, click_ts, cost_inr, order_id, order_ts, status, items_value_inr, delivery_fee_inr, discount_inr, lag_hours, is_last_click_deliv_24h, is_last_click_deliv_72h, is_last_click_deliv_7d, is_last_click_deliv_30d, is_last_click_all_7d)
- mart_restaurant_week(restaurant_id, city, cuisine, rating, is_early_cohort, is_advertiser, week_num, order_attempts, delivered_orders, cancelled_orders, payment_failed_orders, gmv_inr, clicks, ad_spend_inr, rain_mm, festival_days)
- dq_summary(check_name, count_value, action_taken)

Rules:
- ALL rows in dim_campaigns, fct_ad_clicks, fct_ad_impressions, and fct_attribution are Boost ads — NEVER filter WHERE objective = 'Boost'!
- dim_campaigns.objective values: 'orders', 'visibility'.
- fct_orders.status values: 'delivered', 'cancelled', 'payment_failed'.
- fct_orders.payment_method values: 'UPI', 'card', 'COD', 'wallet'.
- fct_orders.platform values: 'android', 'ios', 'web' (ad_clicks is mobile-only: 'android', 'ios').
- dim_restaurants.cuisine values: 'Biryani', 'Chinese', 'Desserts', 'Healthy', 'North Indian', 'Pizza', 'South Indian', 'Street Food'.
- 9 canonical cities: Ahmedabad, Bengaluru, Chennai, Delhi, Hyderabad, Jaipur, Kolkata, Mumbai, Pune.
- Project Week 1 starts Mon 2026-04-06 (Week 21 = 2026-08-24 to 2026-08-30).
- GMV = SUM(items_value_inr) WHERE status = 'delivered' on fct_orders.
- For click-to-order conversion rate, query fct_attribution WHERE status = 'delivered' AND lag_hours <= 24 divided by (SELECT COUNT(*) FROM fct_ad_clicks).
- Use NULLIF(denominator, 0) for ratios and ROUND(..., 4) for numeric outputs.
- Alias percentage/rate outputs with _pct or _rate.
- Always output valid SQLite SELECT or WITH SQL only.
"""


def _load_yaml(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


METRICS = _load_yaml(SEMANTIC_DIR / "metrics.yaml")
GOLDEN_EXAMPLES = _load_yaml(SEMANTIC_DIR / "golden_queries.yaml").get("examples", [])
INCIDENTS = _load_json(SEMANTIC_DIR / "active_incidents.json")


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower())) - {
        "the", "a", "an", "is", "are", "was", "were", "of", "in", "on", "to", "for", "and", "or", "by", "what", "which", "how"
    }


def retrieve_golden_examples(question: str, top_k: int = 4) -> list[dict[str, str]]:
    """Simple keyword-overlap retriever (no vector DB needed)."""
    qt = _tokens(question)
    scored = []
    for ex in GOLDEN_EXAMPLES:
        overlap = len(qt & _tokens(ex["question"]))
        scored.append((overlap, ex))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [ex for _, ex in scored[:top_k]]


def check_ambiguity(question: str) -> str | None:
    """Catch genuinely underspecified questions and ask back instead of guessing."""
    q = question.lower().strip()
    if len(q.split()) <= 2 and not any(k in q for k in ("gmv", "ctr", "spend", "advertiser")):
        return "Could you be more specific? For example, ask about GMV, CTR, conversion rate, ad spend, ROAS, or Week 21 in Kolkata."

    # "What is ROAS?" without specifying sales/attributed vs incremental/causal.
    if "roas" in q and not any(k in q for k in ("sales", "incremental", "iroas", "causal", "naive", "24h", "72h", "7d", "last-click", "last click", "did", "true", "real", "attributed")):
        return "Do you mean Sales-style attributed ROAS (last-click 24h ≈ 3.12x, 72h ≈ 3.71x) or causal incremental ROAS from the staggered rollout (≈ 0.50x)?"

    # "Best city" / "top city" / "Which city is the best?" without a metric.
    if re.search(r"\b(best|top|worst|lowest|highest)\b", q) and re.search(r"\b(city|cities|restaurant|restaurants|cuisine|cuisines)\b", q):
        if not any(k in q for k in ("gmv", "ctr", "cvr", "convert", "conversion", "spend", "spent", "order", "roas", "revenue", "rating", "fail", "cancel", "aov")):
            return "Which metric should I rank by — GMV, CTR, conversion rate, ad spend, order count, or payment failure rate?"

    # "Which orders / what is the revenue" without period when ambiguous.
    if re.search(r"\b(this|last)\s+(week|month)\b", q) and not any(k in q for k in ("week 20", "week 21", "w20", "w21")):
        return "This dataset covers 6 Apr to 4 Oct 2026 (Weeks 1–26). Which specific week number or date range would you like?"

    return None


def _call_groq(system_prompt: str, user_prompt: str) -> str | None:
    key = os.getenv("GROQ_API_KEY", "").strip()
    if not key:
        return None
    url = "https://api.groq.com/openai/v1/chat/completions"
    payload = {
        "model": os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile"),
        "temperature": 0,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    resp = httpx.post(url, headers={"Authorization": f"Bearer {key}"}, json=payload, timeout=20.0)
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"].strip()


def _call_gemini(system_prompt: str, user_prompt: str) -> str | None:
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        return None
    model = os.getenv("GEMINI_MODEL", "gemini-3-flash-preview")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    payload = {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"parts": [{"text": user_prompt}]}],
        "generationConfig": {"temperature": 0},
    }
    resp = httpx.post(url, json=payload, timeout=15.0)
    resp.raise_for_status()
    return resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()


def call_llm(system_prompt: str, user_prompt: str) -> tuple[str | None, str]:
    """Try Groq free tier first, fall back to Gemini free tier."""
    for provider, fn in (("groq", _call_groq), ("gemini", _call_gemini)):
        try:
            text = fn(system_prompt, user_prompt)
            if text:
                return text, provider
        except Exception:
            continue
    return None, "none"


def _extract_sql(text: str) -> str:
    """Strip markdown ```sql fences if the LLM included them."""
    m = re.search(r"```(?:sql)?\s*(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)
    return (m.group(1) if m else text).strip().rstrip(";")


def _match_deterministic_sql(question: str) -> str | None:
    """Fallback matcher against our verified q01-q15 SQL files when no LLM key is set."""
    q = question.lower()
    mapping = [
        (["top 10%", "top 10 percent", "concentration", "share of all ad spend"], "q13.sql"),
        (["total gmv", "overall gmv", "gmv over the six", "gmv over 6"], "q01.sql"),
        (["how many restaurant", "ran boost", "advertisers"], "q02.sql"),
        (["overall ctr", "click-through rate", "ctr of boost"], "q03.sql"),
        (["share of boost clicks", "clicks led to an order", "conversion rate"], "q04.sql"),
        (["total ad spend", "total spend", "how much was spent"], "q05.sql"),
        (["sales", "roas"], "q06.sql"),
        (["city", "highest ctr"], "q07.sql"),
        (["cuisine", "convert"], "q08.sql"),
        (["aov", "average order value"], "q09.sql"),
        (["lowest gmv", "kolkata"], "q10.sql"),
        (["cancelled", "failed at payment", "payment_failed"], "q11.sql"),
        (["spent the most", "top spending restaurant"], "q12.sql"),
        (["all-india", "india gmv", "week 21", "week 20"], "q14.sql"),
        (["distinct customers", "clicked an ad and then ordered"], "q15.sql"),
    ]
    sql_dir = ROOT / "sql"
    for keywords, fname in mapping:
        if all(kw in q for kw in keywords[:1]) and (len(keywords) == 1 or any(kw in q for kw in keywords[1:])):
            p = sql_dir / fname
            if p.exists():
                return p.read_text(encoding="utf-8")
    # Also check high-overlap golden examples
    qt = _tokens(q)
    best_score, best_sql = 0, None
    for ex in GOLDEN_EXAMPLES:
        s = len(qt & _tokens(ex["question"]))
        if s > best_score:
            best_score, best_sql = s, ex["sql"]
    return best_sql if best_score >= 2 else None


def _handle_causal_question(question: str) -> dict[str, Any]:
    inc = _load_json(REPORTS_DIR / "incrementality.json")
    adv = inc["clean_did_w1_16"]["adv_active_iroas"]
    itt = inc["clean_did_w1_16"]["city_itt_iroas"]
    naive = inc["naive_sales_roas"]["roas_24h_last_click"]
    rev = inc["role_reversal_w9_16_vs_w17_26"]
    pre_p = inc["parallel_trends"]["city_itt"]["pre_trends_gmv_p"]
    sql = (
        "SELECT is_early_cohort, is_advertiser, week_num, "
        "ROUND(AVG(delivered_orders), 2) AS avg_orders, ROUND(AVG(gmv_inr), 2) AS avg_gmv "
        "FROM mart_restaurant_week WHERE week_num <= 16 "
        "GROUP BY is_early_cohort, is_advertiser, week_num ORDER BY week_num"
    )
    answer = (
        f"Boost is modestly incremental, NOT 3x: clean staggered-rollout DiD (Weeks 1–8 vs 9–16) estimates "
        f"incremental ROAS at {adv['point']:.2f}x (95% CI [{adv['ci_low']:.2f}x, {adv['ci_high']:.2f}x], "
        f"active-campaign model; City ITT = {itt['point']:.2f}x; Role-reversal = {rev['iroas_point']:.2f}x), "
        f"compared with Sales' naive 24h last-click ROAS of {naive:.2f}x. Parallel trends hold "
        f"(joint pre-trend Wald p = {pre_p:.2f} for City ITT GMV)."
    )
    return {"answer": answer, "value": adv["point"], "sql": sql, "route": "causal_did", "caveats": ["Collapsed city-level (G=9) Fisher exact p = 0.254 due to small city count."]}


def _handle_rca_question() -> dict[str, Any]:
    rca = _load_json(REPORTS_DIR / "week21_rca.json")
    imp = rca["impact_sizing"]
    lmdi = rca["kolkata_lmdi"]
    sql = (
        "SELECT platform, app_version, payment_method, COUNT(*) AS attempts, "
        "SUM(CASE WHEN status='payment_failed' THEN 1 ELSE 0 END) AS failed "
        "FROM fct_orders WHERE city='Kolkata' AND week_num=21 "
        "GROUP BY platform, app_version, payment_method ORDER BY failed DESC"
    )
    answer = (
        f"Kolkata GMV fell INR {abs(lmdi['total_drop_inr']):,.0f} (-20.91%) in Week 21 (24–30 Aug 2026), "
        f"caused by a UPI checkout bug in Android app_version 7.4.0 (Kolkata only, Aug 24–29): "
        f"{imp['upi_740_failed']}/{imp['upi_740_attempts']} UPI attempts failed ({imp['upi_740_fail_pct']:.2f}%, "
        f"direct excess loss INR {imp['direct_upi_loss_inr']:,.0f}, z = +{imp['payment_failed_z_score']}σ). "
        f"LMDI split: Conversion {lmdi['conversion_share_pct']}%, AOV {lmdi['aov_share_pct']}%, Traffic {lmdi['traffic_share_pct']}%. "
        f"Rain was NOT the cause — rain correlates positively with GMV elsewhere (r = +0.166) and Aug 30 recovered after 7.4.1 shipped despite 29.1 mm rain."
    )
    return {"answer": answer, "value": round(lmdi["total_drop_inr"], 2), "sql": sql, "route": "week21_rca", "caveats": ["All-India GMV still rose +0.67% in W21 due to Raksha Bandhan gains in other cities."]}


def _pick_headline_value(cols: list[str], rows: list[tuple], question: str = "") -> Any:
    """Choose the most useful headline scalar value for the exact API contract."""
    if not rows:
        return None
    row = rows[0]
    ql = question.lower()
    if "which week" in ql and "week_num" in cols:
        return row[cols.index("week_num")]
    if "which city" in ql and "city" in cols:
        return row[cols.index("city")]
    if "which cuisine" in ql and "cuisine" in cols:
        return row[cols.index("cuisine")]
    if "which restaurant" in ql and "restaurant_id" in cols:
        return row[cols.index("restaurant_id")]
    if any(k in ql for k in ("change", "diff", "compare", "vs ")):
        for c in cols:
            if any(tok in c.lower() for tok in ("pct_change", "change_pct", "diff_pct")):
                return row[cols.index(c)]
        for c in cols:
            if any(tok in c.lower() for tok in ("change_inr", "diff_inr")):
                return row[cols.index(c)]
    if any(k in ql for k in ("rate", "share", "percent", "%", "ctr", "convert")):
        for c in cols:
            if any(tok in c.lower() for tok in ("_pct", "rate", "share")):
                return row[cols.index(c)]
    preferred = (
        "gmv_inr", "advertisers_total", "advertisers", "ctr_pct", "cvr_deliv_24h_pct",
        "total_ad_spend_inr", "roas_24h", "sales_roas_24h", "city", "cuisine",
        "change_pct", "pct_change", "change_inr", "top_41_share_pct", "share_pct", "customers_deliv_24h",
        "week_num", "aov_inr", "total_spend_inr", "payment_failed_orders",
    )
    for col_name in preferred:
        if col_name in cols:
            return row[cols.index(col_name)]
    # Fallback: first numeric or non-null column
    for val in row:
        if isinstance(val, (int, float)):
            return val
    return row[0]


def _format_answer_text(question: str, cols: list[str], rows: list[tuple], value: Any) -> str:
    if not rows:
        return "The query ran successfully but returned no matching rows."
    if len(rows) == 1:
        pairs = ", ".join(f"{c}={v}" for c, v in zip(cols, rows[0]))
        return f"Result: {pairs}."
    top_preview = "; ".join(
        "(" + ", ".join(f"{c}={v}" for c, v in zip(cols, r)) + ")" for r in rows[:3]
    )
    return f"Headline value: {value}. Top rows: {top_preview}."


@lru_cache(maxsize=128)
def _cached_ask(question_norm: str) -> dict[str, Any]:
    return _run_pipeline(question_norm)


def _run_pipeline(question: str) -> dict[str, Any]:
    q = question.strip()
    if not q:
        return {"answer": "Please enter a business question.", "value": None, "sql": None, "route": "empty", "caveats": []}

    # STEP 1: Deterministic Safety Gate (refuse writes/DDL/DML)
    if is_write_request(q):
        return {
            "answer": "Refused: This AI analyst is strictly read-only and cannot modify, insert, update, or delete data.",
            "value": None,
            "sql": None,
            "route": "refuse_write",
            "caveats": ["Protected by regex gate + AST check + SQLite mode=ro authorizer."],
        }

    # STEP 2: Ambiguity Gate (ask back instead of guessing)
    clarify = check_ambiguity(q)
    if clarify:
        return {"answer": clarify, "value": None, "sql": None, "route": "ambiguous", "caveats": []}

    ql = q.lower()

    # STEP 3A: Causal / Incrementality Tool (deterministic DiD)
    # Note: match "did" only as an explicit phrase (not the English verb "Why did...").
    if (
        any(k in ql for k in ("incremental", "iroas", "true roas", "real roas", "causal", "difference-in-differences", "diff-in-diff", "cannibaliz", "parallel trend"))
        or re.search(r"\b(DiD)\b", q)
    ):
        return _handle_causal_question(q)

    # STEP 3B: Week-21 Root-Cause Tool (deterministic LMDI + incident registry)
    # Trigger only on causal/diagnostic phrasing (not specific metric queries about Kolkata W21).
    is_rca_intent = any(k in ql for k in ("why", "cause", "reason", "explain", "root", "dip", "drop", "rain", "7.4.0", "bug", "what happened", "anomaly"))
    is_specific_metric = any(k in ql for k in ("payment failure rate", "how many", "count of", "total orders", "what was the gmv", "lowest gmv", "all-india", "india"))
    if ("week 21" in ql or "w21" in ql) and is_rca_intent and not is_specific_metric:
        return _handle_rca_question()

    # STEP 3C: Text-to-SQL with up to 3 self-correction retries
    examples = retrieve_golden_examples(q, top_k=4)
    ex_text = "\n\n".join(f"Q: {e['question']}\nSQL:\n{e['sql'].strip()}" for e in examples)
    incidents_text = json.dumps(INCIDENTS.get("incidents", []))

    system_prompt = (
        "You are a precise SQLite data analyst for Tomato Ads. "
        "Return ONLY one valid read-only SQLite SELECT or WITH query — no explanation, no prose.\n"
        f"{SCHEMA_SUMMARY}\n"
        f"Known incidents: {incidents_text}\n"
        f"Examples:\n{ex_text}"
    )

    last_error = None
    provider_used = "deterministic_fallback"
    sql_candidate = None

    for attempt in range(3):
        if attempt == 0:
            user_prompt = f"Question: {q}\nWrite the single best SQLite SELECT query."
        else:
            user_prompt = (
                f"Question: {q}\nPrevious SQL:\n{sql_candidate}\n"
                f"Error: {last_error}\nFix the SQLite query and return ONLY SQL."
            )
        llm_out, provider = call_llm(system_prompt, user_prompt)
        if llm_out:
            provider_used = provider
            sql_candidate = _extract_sql(llm_out)
        else:
            sql_candidate = _match_deterministic_sql(q)
            if not sql_candidate:
                return {
                    "answer": "No LLM API key is configured and no verified SQL template matched this question. Set GROQ_API_KEY or GEMINI_API_KEY to enable open-ended text-to-SQL.",
                    "value": None,
                    "sql": None,
                    "route": "no_llm_key",
                    "caveats": [],
                }

        # STEP 4: Read-only validation & execution
        try:
            cols, rows, safe_sql = execute_readonly_query(DB_PATH, sql_candidate)
            value = _pick_headline_value(cols, rows, q)
            answer = _format_answer_text(q, cols, rows, value)
            caveats = []
            if "roas" in ql and "sales" in ql:
                caveats.append("Note: Sales' 3.12x ROAS is non-causal last-click; causal DiD iROAS is ~0.50x.")
            if provider_used == "deterministic_fallback":
                caveats.append("Served using verified SQL template (no live LLM key configured).")
            return {
                "answer": answer,
                "value": value,
                "sql": safe_sql,
                "route": f"sql:{provider_used}",
                "cols": cols,
                "rows": [list(r) for r in rows[:20]],
                "caveats": caveats,
            }
        except Exception as exc:
            last_error = str(exc)
            if provider_used == "deterministic_fallback":
                break

    return {
        "answer": f"Could not execute a safe query after retries: {last_error}",
        "value": None,
        "sql": None,
        "route": "error",
        "caveats": [],
    }


def ask(question: str) -> dict[str, Any]:
    """Public entrypoint returning rich metadata; /api/ask strips to exact contract."""
    return _cached_ask(" ".join(question.strip().split()))
