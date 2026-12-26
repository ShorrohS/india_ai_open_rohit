"""
Step 5C (Bonus): Budget Optimizer, 14-Day GMV Forecast, and z > 5σ Anomaly Alerts.

All three modules are lightweight, deterministic, and honest about uncertainty:
  1. Budget Optimizer: reallocates hypothetical weekly spend toward rating >= 4.4
     (causal iROAS 0.69x vs 0.43x for < 4.0) + quantifies waste fixed by hard budget
     caps and blocking pre-campaign clicks.
  2. 14-Day Forecast: simple linear-trend + day-of-week seasonal model on the last
     8 clean weeks (W19-W26, excluding Kolkata W21 outage) with 95% prediction band.
  3. Anomaly Alerts: scans all 234 city-weeks for payment_failed rate z > 5σ and
     daily campaign budget overruns.

Outputs:
  reports/bonus.json
"""

import json
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "tomato.db"
INC_JSON = ROOT / "reports" / "incrementality.json"
OUT_JSON = ROOT / "reports" / "bonus.json"


def main() -> None:
    conn = sqlite3.connect(f"file:{DB_PATH.as_posix()}?mode=ro", uri=True)

    # 1. Budget Optimizer (using verified rating-tier causal iROAS + billing leaks)
    het = json.loads(INC_JSON.read_text(encoding="utf-8"))["heterogeneity"]
    tier_rows = [
        {"tier": "rating < 4.0", "iroas": het["rating_lt_4_0"]["iroas_point"], "n": het["rating_lt_4_0"]["n_advertisers"]},
        {"tier": "rating 4.0-4.3", "iroas": het["rating_4_0_to_4_3"]["iroas_point"], "n": het["rating_4_0_to_4_3"]["n_advertisers"]},
        {"tier": "rating >= 4.4", "iroas": het["rating_ge_4_4"]["iroas_point"], "n": het["rating_ge_4_4"]["n_advertisers"]},
    ]
    pre_camp_waste = conn.execute(
        "SELECT COUNT(*), ROUND(SUM(cost_inr), 2) FROM fct_ad_clicks WHERE is_pre_campaign = 1"
    ).fetchone()
    over_budget = conn.execute("""
        WITH ds AS (
            SELECT campaign_id, click_date, SUM(cost_inr) AS sp FROM fct_ad_clicks GROUP BY 1,2
        )
        SELECT COUNT(*), ROUND(SUM(ds.sp - c.daily_budget_inr), 2)
        FROM ds JOIN dim_campaigns c ON ds.campaign_id = c.campaign_id
        WHERE ds.sp > c.daily_budget_inr
    """).fetchone()

    # Example reallocation: moving 50% of <4.0 spend to >=4.4 (using full-period tier spend)
    spend_by_tier = {}
    for tier, cond in [("rating < 4.0", "r.rating < 4.0"),
                       ("rating 4.0-4.3", "r.rating BETWEEN 4.0 AND 4.3"),
                       ("rating >= 4.4", "r.rating >= 4.4")]:
        spend_by_tier[tier] = conn.execute(
            f"SELECT SUM(k.cost_inr) FROM fct_ad_clicks k JOIN dim_restaurants r ON k.restaurant_id=r.restaurant_id WHERE {cond}"
        ).fetchone()[0]
    shift = 0.50 * spend_by_tier["rating < 4.0"]
    est_extra_gmv = shift * (het["rating_ge_4_4"]["iroas_point"] - het["rating_lt_4_0"]["iroas_point"])
    for row in tier_rows:
        row["total_spend_inr"] = round(spend_by_tier[row["tier"]], 2)

    optimizer = {
        "tiers": tier_rows,
        "recommended_shift_inr": round(shift, 2),
        "estimated_incremental_gmv_gain_inr": round(est_extra_gmv, 2),
        "note": "Illustrative linear reallocation; run a randomized geo-holdout before scaling.",
        "pre_campaign_clicks_to_refund": {"clicks": pre_camp_waste[0], "inr": pre_camp_waste[1]},
        "daily_budget_overruns_to_cap": {"campaign_days": over_budget[0], "excess_inr": over_budget[1]},
    }

    # 2. 14-Day All-India Daily GMV Forecast (linear trend + weekday effect, excl Kol W21)
    daily_rows = conn.execute("""
        SELECT order_date, SUM(items_value_inr) AS gmv
        FROM fct_orders
        WHERE status = 'delivered'
          AND order_date >= '2026-08-10'
          AND NOT (city = 'Kolkata' AND week_num = 21)
        GROUP BY order_date
        ORDER BY order_date
    """).fetchall()
    dates = [date.fromisoformat(r[0]) for r in daily_rows]
    y = np.array([r[1] for r in daily_rows], dtype=float)
    t = np.arange(len(y), dtype=float)
    # Design matrix: intercept + trend + 6 weekday dummies (Mon=0 reference)
    dow_dummies = np.zeros((len(y), 6))
    for i, d in enumerate(dates):
        wd = d.weekday()
        if wd > 0:
            dow_dummies[i, wd - 1] = 1.0
    X = np.hstack([np.ones((len(y), 1)), t.reshape(-1, 1), dow_dummies])
    beta = np.linalg.lstsq(X, y, rcond=None)[0]
    resid = y - X @ beta
    sigma = float(np.std(resid, ddof=X.shape[1]))

    forecast = []
    last_d = dates[-1]
    for h in range(1, 15):
        fd = last_d + timedelta(days=h)
        ft = len(y) - 1 + h
        row_x = np.zeros(X.shape[1])
        row_x[0] = 1.0; row_x[1] = ft
        if fd.weekday() > 0:
            row_x[1 + fd.weekday()] = 1.0
        pred = float(row_x @ beta)
        # Slightly widen band with horizon for honest uncertainty
        band = 1.96 * sigma * np.sqrt(1.0 + h / 28.0)
        forecast.append({
            "date": fd.isoformat(),
            "weekday": fd.strftime("%a"),
            "pred_gmv_inr": round(pred, 2),
            "ci_low": round(pred - band, 2),
            "ci_high": round(pred + band, 2),
        })

    # 3. Automated Anomaly Alerts (city-week payment_failed z > 5 sigma)
    cw_rows = conn.execute("""
        SELECT city, week_num, COUNT(*),
               SUM(CASE WHEN status='payment_failed' THEN 1 ELSE 0 END)
        FROM fct_orders GROUP BY city, week_num
    """).fetchall()
    rates = np.array([100.0 * r[3] / r[2] for r in cw_rows])
    # Robust baseline using median & MAD so the spike itself doesn't hide itself!
    med = float(np.median(rates))
    mad = float(np.median(np.abs(rates - med))) * 1.4826  # scaled to match std
    alerts = []
    for (city, wk, att, pf), rate in zip(cw_rows, rates):
        z = (rate - med) / max(mad, 0.01)
        if z > 5.0:
            alerts.append({
                "severity": "critical",
                "city": city, "week_num": wk,
                "metric": "payment_failed_rate_pct",
                "value": round(float(rate), 2),
                "baseline_median": round(med, 2),
                "robust_z_score": round(float(z), 1),
                "attempts": att, "failed": pf,
            })

    conn.close()

    output = {
        "budget_optimizer": optimizer,
        "forecast_14d": {
            "history_tail": [{"date": d.isoformat(), "gmv_inr": round(float(v), 2)} for d, v in zip(dates[-21:], y[-21:])],
            "daily_sigma_inr": round(sigma, 2),
            "horizon": forecast,
        },
        "anomaly_alerts": alerts,
    }
    OUT_JSON.write_text(json.dumps(output, indent=2), encoding="utf-8")

    print("=== Bonus Modules Summary ===")
    print(f"Budget shift (50% <4.0 -> >=4.4): shift INR {shift:,.0f} -> est +INR {est_extra_gmv:,.0f} GMV")
    print(f"Billing leaks: pre-campaign INR {pre_camp_waste[1]:,.2f} | over-budget INR {over_budget[1]:,.2f}")
    print(f"14-day forecast Day 1 ({forecast[0]['date']}): INR {forecast[0]['pred_gmv_inr']:,.0f} [{forecast[0]['ci_low']:,.0f}, {forecast[0]['ci_high']:,.0f}]")
    print(f"Anomaly alerts (robust z > 5): {len(alerts)} -> {alerts}")
    print(f"Saved: {OUT_JSON}")


if __name__ == "__main__":
    main()
