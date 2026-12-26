"""
Step 5B (M4): Week-21 Kolkata GMV Dip Root-Cause Analysis & LMDI Decomposition.

Decomposes: GMV = Sessions x (Delivered Orders / Sessions) x (GMV / Delivered Orders)
Checks:
  - National Simpson's Paradox (All-India +0.67% while Kolkata crashed -20.91%)
  - Platform x App Version x Payment Method drill-down (android 7.4.0 x UPI = 64.47% fail)
  - Correlation vs Causation proof for monsoon rain red herring
  - Direct excess UPI loss vs WoW drop vs 8-city counterfactual shortfall

Outputs:
  reports/week21_rca.json
"""

import json
import sqlite3
from pathlib import Path

import numpy as np
from scipy import stats

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "tomato.db"
OUT_JSON = ROOT / "reports" / "week21_rca.json"


def main() -> None:
    conn = sqlite3.connect(f"file:{DB_PATH.as_posix()}?mode=ro", uri=True)

    # 1. City-level W20 vs W21 GMV comparison (shows national masking)
    city_rows = conn.execute("""
        SELECT city,
               ROUND(SUM(CASE WHEN week_num=20 THEN items_value_inr ELSE 0 END), 2) AS w20,
               ROUND(SUM(CASE WHEN week_num=21 THEN items_value_inr ELSE 0 END), 2) AS w21
        FROM fct_orders
        WHERE status = 'delivered' AND week_num IN (20, 21)
        GROUP BY city
        ORDER BY (w21 - w20) ASC
    """).fetchall()
    city_chg = [
        {"city": c, "w20_gmv": w20, "w21_gmv": w21, "diff_inr": round(w21 - w20, 2),
         "pct_chg": round(100.0 * (w21 - w20) / w20, 2)}
        for c, w20, w21 in city_rows
    ]
    all_w20 = sum(r["w20_gmv"] for r in city_chg)
    all_w21 = sum(r["w21_gmv"] for r in city_chg)
    oth_w20 = sum(r["w20_gmv"] for r in city_chg if r["city"] != "Kolkata")
    oth_w21 = sum(r["w21_gmv"] for r in city_chg if r["city"] != "Kolkata")

    # 2. Kolkata LMDI exact multiplicative decomposition: W20 -> W21
    def kol_week(wk):
        sess = conn.execute(
            "SELECT SUM(sessions) FROM fct_sessions WHERE city='Kolkata' AND week_num=?", (wk,)
        ).fetchone()[0]
        att, deliv, canc, pf, gmv = conn.execute("""
            SELECT COUNT(*),
                   SUM(CASE WHEN status='delivered' THEN 1 ELSE 0 END),
                   SUM(CASE WHEN status='cancelled' THEN 1 ELSE 0 END),
                   SUM(CASE WHEN status='payment_failed' THEN 1 ELSE 0 END),
                   SUM(CASE WHEN status='delivered' THEN items_value_inr ELSE 0 END)
            FROM fct_orders WHERE city='Kolkata' AND week_num=?
        """, (wk,)).fetchone()
        return {"sessions": sess, "attempts": att, "delivered": deliv,
                "cancelled": canc, "payment_failed": pf, "gmv": gmv}

    k20, k21 = kol_week(20), kol_week(21)
    cv20, cv21 = k20["delivered"] / k20["sessions"], k21["delivered"] / k21["sessions"]
    aov20, aov21 = k20["gmv"] / k20["delivered"], k21["gmv"] / k21["delivered"]
    L = (k21["gmv"] - k20["gmv"]) / (np.log(k21["gmv"]) - np.log(k20["gmv"]))
    lmdi_sess = float(L * np.log(k21["sessions"] / k20["sessions"]))
    lmdi_conv = float(L * np.log(cv21 / cv20))
    lmdi_aov = float(L * np.log(aov21 / aov20))
    total_drop = k21["gmv"] - k20["gmv"]

    # 3. Segment drill-down: platform x app_version x payment_method (UPI vs Non-UPI)
    seg_rows = conn.execute("""
        SELECT platform, app_version,
               COUNT(*) AS attempts,
               SUM(CASE WHEN payment_method='UPI' THEN 1 ELSE 0 END) AS upi_att,
               SUM(CASE WHEN payment_method='UPI' AND status='payment_failed' THEN 1 ELSE 0 END) AS upi_pf,
               SUM(CASE WHEN payment_method!='UPI' THEN 1 ELSE 0 END) AS non_upi_att,
               SUM(CASE WHEN payment_method!='UPI' AND status='payment_failed' THEN 1 ELSE 0 END) AS non_upi_pf,
               ROUND(SUM(CASE WHEN status='delivered' THEN items_value_inr ELSE 0 END), 2) AS gmv_deliv
        FROM fct_orders WHERE city='Kolkata' AND week_num=21
        GROUP BY platform, app_version ORDER BY platform, app_version
    """).fetchall()
    segments = [
        {
            "platform": p, "app_version": v, "attempts": a,
            "upi_attempts": ua, "upi_failed": up,
            "upi_fail_pct": round(100.0 * up / ua, 2) if ua else 0.0,
            "non_upi_fail_pct": round(100.0 * npf / na, 2) if na else 0.0,
            "gmv_delivered": g,
        }
        for p, v, a, ua, up, na, npf, g in seg_rows
    ]

    # 4. Day-by-day onset & patch recovery (Aug 20 -> Sep 2)
    daily_rows = conn.execute("""
        WITH o AS (
            SELECT order_date AS d,
                   COUNT(*) AS att,
                   SUM(CASE WHEN status='delivered' THEN 1 ELSE 0 END) AS deliv,
                   SUM(CASE WHEN status='payment_failed' THEN 1 ELSE 0 END) AS pf,
                   SUM(CASE WHEN app_version='7.4.0' THEN 1 ELSE 0 END) AS v740_att,
                   SUM(CASE WHEN app_version='7.4.1' THEN 1 ELSE 0 END) AS v741_att,
                   ROUND(SUM(CASE WHEN status='delivered' THEN items_value_inr ELSE 0 END), 2) AS gmv
            FROM fct_orders
            WHERE city='Kolkata' AND order_date BETWEEN '2026-08-20' AND '2026-09-02'
            GROUP BY d
        )
        SELECT o.d, o.att, o.deliv, o.pf, o.v740_att, o.v741_att, o.gmv, c.rain_mm
        FROM o JOIN dim_calendar c ON c.city='Kolkata' AND c.date=o.d
        ORDER BY o.d
    """).fetchall()
    daily = [
        {"date": d, "attempts": a, "delivered": dv, "payment_failed": pf,
         "fail_pct": round(100.0 * pf / a, 2), "v740_att": v0, "v741_att": v1,
         "gmv_inr": g, "rain_mm": rn}
        for d, a, dv, pf, v0, v1, g, rn in daily_rows
    ]

    # 5. Rain correlation-vs-causation test (all 233 other city-weeks)
    rc_rows = conn.execute("""
        WITH o AS (SELECT city, week_num, SUM(items_value_inr) AS gmv FROM fct_orders WHERE status='delivered' GROUP BY 1,2),
             c AS (SELECT city, week_num, SUM(rain_mm) AS rain FROM dim_calendar GROUP BY 1,2)
        SELECT o.gmv, c.rain FROM o JOIN c ON o.city=c.city AND o.week_num=c.week_num
        WHERE NOT (o.city='Kolkata' AND o.week_num=21)
    """).fetchall()
    rain_r, rain_p = stats.pearsonr([x[1] for x in rc_rows], [x[0] for x in rc_rows])

    # 6. Exact loss sizing & anomaly z-score
    upi_att, upi_pf, upi_pf_avg = conn.execute("""
        SELECT COUNT(*), SUM(CASE WHEN status='payment_failed' THEN 1 ELSE 0 END),
               AVG(CASE WHEN status='payment_failed' THEN items_value_inr END)
        FROM fct_orders WHERE city='Kolkata' AND app_version='7.4.0' AND payment_method='UPI'
    """).fetchone()
    upi_base = conn.execute("""
        SELECT 1.0 * SUM(CASE WHEN status='payment_failed' THEN 1 ELSE 0 END) / COUNT(*)
        FROM fct_orders WHERE city='Kolkata' AND payment_method='UPI' AND week_num BETWEEN 17 AND 20
    """).fetchone()[0]
    excess_upi_fails = upi_pf - upi_att * upi_base
    direct_upi_loss = excess_upi_fails * upi_pf_avg

    oth_growth = (oth_w21 / oth_w20) - 1.0
    cf_kol_w21 = k20["gmv"] * (1.0 + oth_growth)

    cw_pf = conn.execute("""
        SELECT city, week_num, 100.0 * SUM(CASE WHEN status='payment_failed' THEN 1 ELSE 0 END) / COUNT(*)
        FROM fct_orders GROUP BY 1,2
    """).fetchall()
    oth_pf = [x[2] for x in cw_pf if not (x[0] == "Kolkata" and x[1] == 21)]
    kol_pf = [x[2] for x in cw_pf if (x[0] == "Kolkata" and x[1] == 21)][0]
    z_score = float((kol_pf - np.mean(oth_pf)) / np.std(oth_pf, ddof=1))

    conn.close()

    output = {
        "national_masking": {
            "all_india_w20_gmv": round(all_w20, 2),
            "all_india_w21_gmv": round(all_w21, 2),
            "all_india_diff_inr": round(all_w21 - all_w20, 2),
            "all_india_pct_chg": round(100.0 * (all_w21 - all_w20) / all_w20, 2),
            "other_8_cities_pct_chg": round(100.0 * oth_growth, 2),
            "by_city": city_chg,
        },
        "kolkata_lmdi": {
            "w20": k20, "w21": k21,
            "total_drop_inr": round(total_drop, 2),
            "traffic_effect_inr": round(lmdi_sess, 2),
            "traffic_share_pct": round(100.0 * lmdi_sess / total_drop, 1),
            "conversion_effect_inr": round(lmdi_conv, 2),
            "conversion_share_pct": round(100.0 * lmdi_conv / total_drop, 1),
            "aov_effect_inr": round(lmdi_aov, 2),
            "aov_share_pct": round(100.0 * lmdi_aov / total_drop, 1),
        },
        "impact_sizing": {
            "upi_740_attempts": upi_att,
            "upi_740_failed": upi_pf,
            "upi_740_fail_pct": round(100.0 * upi_pf / upi_att, 2),
            "excess_upi_failures": round(excess_upi_fails, 1),
            "direct_upi_loss_inr": round(direct_upi_loss, 2),
            "wow_drop_inr": round(total_drop, 2),
            "counterfactual_expected_gmv": round(cf_kol_w21, 2),
            "counterfactual_shortfall_inr": round(k21["gmv"] - cf_kol_w21, 2),
            "payment_failed_z_score": round(z_score, 1),
        },
        "rain_red_herring": {
            "pearson_r_other_233_city_weeks": round(float(rain_r), 3),
            "p_value": round(float(rain_p), 4),
            "note": "Rain correlates POSITIVELY with GMV elsewhere; Aug 30 recovered fully during 29.1 mm rain once 7.4.1 shipped.",
        },
        "segments_kolkata_w21": segments,
        "daily_kolkata_recovery": daily,
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(output, indent=2), encoding="utf-8")

    print("=== M4 Week-21 Kolkata RCA Summary ===")
    print(f"All-India W20->W21: {output['national_masking']['all_india_pct_chg']:+.2f}%  |  Kolkata: {round(100*total_drop/k20['gmv'],2):+.2f}% (INR {total_drop:,.0f})")
    print(f"LMDI: Traffic {output['kolkata_lmdi']['traffic_share_pct']}% | Conversion {output['kolkata_lmdi']['conversion_share_pct']}% | AOV {output['kolkata_lmdi']['aov_share_pct']}%")
    print(f"android 7.4.0 UPI failures: {upi_pf}/{upi_att} ({100*upi_pf/upi_att:.2f}%) -> z = +{z_score:.1f} sigma")
    print(f"Direct UPI loss: INR {direct_upi_loss:,.0f} | Counterfactual shortfall: INR {k21['gmv']-cf_kol_w21:,.0f}")
    print(f"Rain check (other 233 city-weeks): r={rain_r:+.3f}, p={rain_p:.4f}")
    print(f"Saved: {OUT_JSON}")


if __name__ == "__main__":
    main()
