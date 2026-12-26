"""
Step 5A (M3): Causal Incrementality Analysis via Staggered Difference-in-Differences.

Why we cannot trust Sales' 3.12x ROAS:
  - Last-click attribution gives Boost credit for orders that would have happened anyway.
  - Restaurants that buy Boost are already higher-rated (+0.33 stars) and grow faster
    EVEN BEFORE Boost launches (Late-cohort advertisers grew +1.09 ord/wk in Weeks 9-16
    with no ads!).

How this script isolates the TRUE causal effect:
  - Uses the staggered city rollout:
      Early cohort (Jun 1, W9): Bengaluru, Hyderabad, Pune, Chennai (480 rests, 173 adv)
      Late cohort (Jul 27, W17): Ahmedabad, Delhi, Jaipur, Kolkata, Mumbai (600 rests, 238 adv)
  - Clean 2x2 TWFE DiD window: Weeks 1-8 (all OFF) vs Weeks 9-16 (Early ON, Late OFF).
    Zero Week-21 Kolkata outage contamination!
  - Also runs:
      * City-level ITT (all 1,080 restaurants - checks net market lift incl. cannibalization)
      * Advertiser-only active-campaign DiD & continuous-spend DiD
      * Non-advertiser spillover check (cannibalization test)
      * Role-reversal DiD (W9-16 -> W17-26, Late ON vs Early steady-state, excl Kol W21)
      * Event-study parallel-trends Wald F-test (Weeks 1-7 vs ref Week 8)
      * Collapsed G=9 city-level Welch t-test & exact Fisher randomization p-value
      * Heterogeneity by campaign objective and restaurant rating tier

Outputs:
  reports/incrementality.json
"""

import json
import sqlite3
from datetime import date, timedelta
from itertools import combinations
from pathlib import Path

import numpy as np
from scipy import stats

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "tomato.db"
OUT_JSON = ROOT / "reports" / "incrementality.json"
EARLY_CITIES = ("Bengaluru", "Hyderabad", "Pune", "Chennai")
WEEK_1_START = date(2026, 4, 6)


def week_bounds(wk: int) -> tuple[str, str]:
    s = WEEK_1_START + timedelta(days=(wk - 1) * 7)
    return s.isoformat(), (s + timedelta(days=6)).isoformat()


def run_twfe_did(y, entity_idx, time_idx, treatment, controls=None):
    """
    Two-Way Fixed Effects (entity FE + week FE) via double-demeaning.
    Returns point estimate, entity-clustered CR1 SE, 95% CI, and p-value.
    """
    y = np.asarray(y, dtype=float)
    D = np.asarray(treatment, dtype=float).reshape(-1, 1)
    W = np.hstack([D, np.asarray(controls, dtype=float)]) if controls is not None else D

    n = len(y)
    n_e = int(entity_idx.max()) + 1
    n_t = int(time_idx.max()) + 1
    e_cnt = np.bincount(entity_idx, minlength=n_e)
    t_cnt = np.bincount(time_idx, minlength=n_t)

    def demean(arr):
        out = arr.astype(float).copy()
        for _ in range(2):
            for j in range(out.shape[1]):
                out[:, j] -= (np.bincount(entity_idx, weights=out[:, j], minlength=n_e) / e_cnt)[entity_idx]
            for j in range(out.shape[1]):
                out[:, j] -= (np.bincount(time_idx, weights=out[:, j], minlength=n_t) / t_cnt)[time_idx]
        return out

    yd = demean(y.reshape(-1, 1)).ravel()
    Wd = demean(W)
    k = Wd.shape[1]
    inv = np.linalg.inv(Wd.T @ Wd)
    beta = inv @ (Wd.T @ yd)
    resid = yd - Wd @ beta

    dof = n - n_e - n_t + 1 - k
    meat = np.zeros((k, k))
    for g in range(n_e):
        m = entity_idx == g
        score = Wd[m].T @ resid[m]
        meat += np.outer(score, score)
    cr1 = (n_e / (n_e - 1)) * ((n - 1) / max(dof, 1))
    cov = cr1 * (inv @ meat @ inv)
    se = float(np.sqrt(cov[0, 0]))
    t_val = float(beta[0] / se)
    p_val = float(2 * (1 - stats.t.cdf(abs(t_val), df=n_e - 1)))
    t_crit = float(stats.t.ppf(0.975, df=n_e - 1))
    return {
        "beta": round(float(beta[0]), 4),
        "se_clustered": round(se, 4),
        "ci_low": round(float(beta[0] - t_crit * se), 4),
        "ci_high": round(float(beta[0] + t_crit * se), 4),
        "t_stat": round(t_val, 3),
        "p_value": round(p_val, 6),
        "clusters": n_e,
    }


def event_study(rests, ord_rw, cal_cw, label: str):
    """Joint Wald F-test of pre-treatment weeks W1..W7 relative to ref Week 8."""
    wks = list(range(1, 17))
    ev_wks = [w for w in wks if w != 8]
    n_e = len(rests)
    y_o, y_g, es, ts, Xr, We = [], [], [], [], [], []
    for i, r in enumerate(rests):
        for j, wk in enumerate(wks):
            o, g = ord_rw.get((r["id"], wk), (0, 0.0))
            rain, fest = cal_cw[(r["city"], wk)]
            y_o.append(o); y_g.append(g)
            es.append(i); ts.append(j)
            Xr.append([rain, fest])
            We.append([1.0 if (r["early"] == 1 and wk == ew) else 0.0 for ew in ev_wks])

    es = np.array(es); ts = np.array(ts)
    e_cnt = np.bincount(es, minlength=n_e)
    t_cnt = np.bincount(ts, minlength=16)

    def demean(arr):
        out = np.asarray(arr, dtype=float).copy()
        for _ in range(2):
            for j in range(out.shape[1]):
                out[:, j] -= (np.bincount(es, weights=out[:, j], minlength=n_e) / e_cnt)[es]
            for j in range(out.shape[1]):
                out[:, j] -= (np.bincount(ts, weights=out[:, j], minlength=16) / t_cnt)[ts]
        return out

    Wd = demean(np.hstack([np.array(We), np.array(Xr)]))
    yod = demean(np.array(y_o).reshape(-1, 1)).ravel()
    ygd = demean(np.array(y_g).reshape(-1, 1)).ravel()
    inv = np.linalg.inv(Wd.T @ Wd)
    bo = inv @ (Wd.T @ yod)
    bg = inv @ (Wd.T @ ygd)
    ro = yod - Wd @ bo
    rg = ygd - Wd @ bg
    k = Wd.shape[1]
    cr1 = (n_e / (n_e - 1)) * ((len(y_g) - 1) / (len(y_g) - n_e - 16 + 1 - k))

    def cl_cov(res):
        Wd_r = Wd.reshape(n_e, 16, k)
        res_r = res.reshape(n_e, 16)
        scores = np.einsum("ijk,ij->ik", Wd_r, res_r)
        return cr1 * (inv @ (scores.T @ scores) @ inv)

    Vo = cl_cov(ro)
    Vg = cl_cov(rg)
    pre = list(range(7))
    F_o = float((bo[pre] @ np.linalg.inv(Vo[np.ix_(pre, pre)]) @ bo[pre]) / 7)
    p_o = float(1 - stats.f.cdf(F_o, 7, n_e - 1))
    F_g = float((bg[pre] @ np.linalg.inv(Vg[np.ix_(pre, pre)]) @ bg[pre]) / 7)
    p_g = float(1 - stats.f.cdf(F_g, 7, n_e - 1))

    series = []
    for i, ew in enumerate(ev_wks):
        series.append({
            "week": ew,
            "ord_beta": round(float(bo[i]), 3),
            "ord_se": round(float(np.sqrt(Vo[i, i])), 3),
            "gmv_beta": round(float(bg[i]), 2),
            "gmv_se": round(float(np.sqrt(Vg[i, i])), 2),
        })
    return {
        "label": label,
        "pre_trends_orders_F": round(F_o, 3),
        "pre_trends_orders_p": round(p_o, 4),
        "pre_trends_gmv_F": round(F_g, 3),
        "pre_trends_gmv_p": round(p_g, 4),
        "coefficients": series,
    }


def main() -> None:
    conn = sqlite3.connect(f"file:{DB_PATH.as_posix()}?mode=ro", uri=True)

    # Load naive Sales benchmarks from fct_attribution for direct comparison.
    total_spend = conn.execute("SELECT SUM(cost_inr) FROM fct_ad_clicks").fetchone()[0]
    roas_24h = conn.execute(
        "SELECT SUM(CASE WHEN is_last_click_deliv_24h=1 THEN items_value_inr ELSE 0 END) / ? FROM fct_attribution",
        (total_spend,),
    ).fetchone()[0]
    roas_72h = conn.execute(
        "SELECT SUM(CASE WHEN is_last_click_deliv_72h=1 THEN items_value_inr ELSE 0 END) / ? FROM fct_attribution",
        (total_spend,),
    ).fetchone()[0]

    # Load restaurant metadata + campaign flight dates.
    camp_map = {
        r[0]: {"start": r[1], "end": r[2], "objective": r[3]}
        for r in conn.execute("SELECT restaurant_id, start_date, end_date, objective FROM dim_campaigns")
    }
    rests = []
    for rid, city, cuisine, rating, is_early, is_adv in conn.execute(
        "SELECT restaurant_id, city, cuisine, rating, is_early_cohort, is_advertiser FROM dim_restaurants ORDER BY restaurant_id"
    ):
        c = camp_map.get(rid, {})
        rests.append({
            "id": rid, "city": city, "cuisine": cuisine, "rating": rating,
            "early": is_early, "adv": is_adv,
            "start": c.get("start"), "end": c.get("end"), "objective": c.get("objective"),
        })

    # Load balanced mart_restaurant_week.
    ord_rw, ad_rw, cal_cw = {}, {}, {}
    for rid, wk, dord, gmv, sp, rain, fest, city in conn.execute("""
        SELECT restaurant_id, week_num, delivered_orders, gmv_inr, ad_spend_inr, rain_mm, festival_days, city
        FROM mart_restaurant_week
    """):
        ord_rw[(rid, wk)] = (dord, gmv)
        ad_rw[(rid, wk)] = sp
        cal_cw[(city, wk)] = (rain, fest)

    # Helper to build W1-16 arrays for a chosen subset of restaurants and treatment mode.
    def build_w1_16(subset, mode):
        yo, yg, es, ts, d, X = [], [], [], [], [], []
        for i, r in enumerate(subset):
            for j, wk in enumerate(range(1, 17)):
                o, g = ord_rw[(r["id"], wk)]
                rain, fest = cal_cw[(r["city"], wk)]
                ws, we = week_bounds(wk)
                if mode == "itt":
                    tr = 1.0 if (r["early"] == 1 and wk >= 9) else 0.0
                elif mode == "active_frac":
                    if r["adv"] == 1 and r["start"] <= we and r["end"] >= ws:
                        ds = max(date.fromisoformat(ws), date.fromisoformat(r["start"]))
                        de = min(date.fromisoformat(we), date.fromisoformat(r["end"]))
                        tr = ((de - ds).days + 1) / 7.0 if de >= ds else 0.0
                    else:
                        tr = 0.0
                elif mode == "spend":
                    tr = ad_rw[(r["id"], wk)]
                else:
                    raise ValueError(mode)
                yo.append(o); yg.append(g); es.append(i); ts.append(j); d.append(tr); X.append([rain, fest])
        return np.array(yo), np.array(yg), np.array(es), np.array(ts), np.array(d), np.array(X)

    early_w9_16_spend = sum(ad_rw[(r["id"], wk)] for r in rests if r["early"] == 1 for wk in range(9, 17))
    adv_rests = [r for r in rests if r["adv"] == 1]
    non_rests = [r for r in rests if r["adv"] == 0]
    early_all_n = sum(1 for r in rests if r["early"] == 1)
    early_adv_n = sum(1 for r in adv_rests if r["early"] == 1)

    # 1. City-level ITT (all 1,080 restaurants)
    yo, yg, es, ts, d, X = build_w1_16(rests, "itt")
    itt_o = run_twfe_did(yo, es, ts, d, X)
    itt_g = run_twfe_did(yg, es, ts, d, X)
    m_itt = early_all_n * 8
    itt_iroas = {
        "point": round(itt_g["beta"] * m_itt / early_w9_16_spend, 3),
        "ci_low": round(itt_g["ci_low"] * m_itt / early_w9_16_spend, 3),
        "ci_high": round(itt_g["ci_high"] * m_itt / early_w9_16_spend, 3),
        "incr_orders": round(itt_o["beta"] * m_itt),
        "incr_gmv_inr": round(itt_g["beta"] * m_itt),
    }

    # 2. Advertiser-only ITT & Active-Campaign & Continuous Spend
    yo, yg, es, ts, d, X = build_w1_16(adv_rests, "itt")
    adv_itt_g = run_twfe_did(yg, es, ts, d, X)
    adv_itt_iroas = {
        "point": round(adv_itt_g["beta"] * (early_adv_n * 8) / early_w9_16_spend, 3),
        "ci_low": round(adv_itt_g["ci_low"] * (early_adv_n * 8) / early_w9_16_spend, 3),
        "ci_high": round(adv_itt_g["ci_high"] * (early_adv_n * 8) / early_w9_16_spend, 3),
    }

    yo, yg, es, ts, d_act, X = build_w1_16(adv_rests, "active_frac")
    adv_act_o = run_twfe_did(yo, es, ts, d_act, X)
    adv_act_g = run_twfe_did(yg, es, ts, d_act, X)
    tot_fw = float(d_act.sum())
    adv_act_iroas = {
        "point": round(adv_act_g["beta"] * tot_fw / early_w9_16_spend, 3),
        "ci_low": round(adv_act_g["ci_low"] * tot_fw / early_w9_16_spend, 3),
        "ci_high": round(adv_act_g["ci_high"] * tot_fw / early_w9_16_spend, 3),
        "incr_orders": round(adv_act_o["beta"] * tot_fw),
        "incr_gmv_inr": round(adv_act_g["beta"] * tot_fw),
    }

    _, yg, es, ts, d_sp, X = build_w1_16(adv_rests, "spend")
    adv_sp_g = run_twfe_did(yg, es, ts, d_sp, X)

    # 3. Non-advertiser spillover (cannibalization check)
    yo, yg, es, ts, d, X = build_w1_16(non_rests, "itt")
    spill_o = run_twfe_did(yo, es, ts, d, X)
    spill_g = run_twfe_did(yg, es, ts, d, X)

    # 4. Role-reversal DiD (W9-16 -> W17-26, Late ON vs Early steady-state, excl Kol W21)
    late_dg, early_dg = [], []
    for r in adv_rests:
        p1 = [ord_rw[(r["id"], w)][1] for w in range(9, 17)]
        p2 = [ord_rw[(r["id"], w)][1] for w in range(17, 27) if not (r["city"] == "Kolkata" and w == 21)]
        (early_dg if r["early"] == 1 else late_dg).append(float(np.mean(p2) - np.mean(p1)))
    sp_l2 = sum(
        ad_rw[(r["id"], w)] for r in adv_rests if r["early"] == 0
        for w in range(17, 27) if not (r["city"] == "Kolkata" and w == 21)
    )
    late_adv_wks = sum(1 for r in adv_rests if r["early"] == 0 for w in range(17, 27) if not (r["city"] == "Kolkata" and w == 21))
    ds_l = sp_l2 / late_adv_wks
    did_rev_g = float(np.mean(late_dg) - np.mean(early_dg))
    se_rev_g = float(np.sqrt(np.var(late_dg, ddof=1) / len(late_dg) + np.var(early_dg, ddof=1) / len(early_dg)))
    role_reversal = {
        "did_gmv_per_adv_wk": round(did_rev_g, 2),
        "iroas_point": round(did_rev_g / ds_l, 3),
        "ci_low": round((did_rev_g - 1.96 * se_rev_g) / ds_l, 3),
        "ci_high": round((did_rev_g + 1.96 * se_rev_g) / ds_l, 3),
    }

    # 5. Collapsed G=9 city-level DiD & exact Fisher randomization p-value
    cities = sorted({r["city"] for r in rests})
    city_diffs = []
    for city in cities:
        c_rests = [r for r in rests if r["city"] == city]
        pre = np.mean([sum(ord_rw[(r["id"], w)][1] for r in c_rests) for w in range(1, 9)])
        mid = np.mean([sum(ord_rw[(r["id"], w)][1] for r in c_rests) for w in range(9, 17)])
        city_diffs.append((city, 1 if city in EARLY_CITIES else 0, float(mid - pre)))
    all_d = np.array([x[2] for x in city_diffs])
    e_mask = np.array([x[1] == 1 for x in city_diffs])
    obs_city_diff = float(all_d[e_mask].mean() - all_d[~e_mask].mean())
    perm_diffs = []
    for comb in combinations(range(9), 4):
        m = np.zeros(9, dtype=bool); m[list(comb)] = True
        perm_diffs.append(all_d[m].mean() - all_d[~m].mean())
    fisher_p = float(np.mean(np.abs(np.array(perm_diffs)) >= abs(obs_city_diff)))
    city_welch_t, city_welch_p = stats.ttest_ind(all_d[e_mask], all_d[~e_mask], equal_var=False)

    # 6. Parallel trends event study
    ev_itt = event_study(rests, ord_rw, cal_cw, "City ITT (1,080 rests)")
    ev_adv = event_study(adv_rests, ord_rw, cal_cw, "Advertisers only (411 rests)")

    # 7. Heterogeneity: objective & rating tier (ADV-ACT W1-16)
    heterogeneity = {}
    slices = [
        ("objective_orders", lambda r: r["objective"] == "orders"),
        ("objective_visibility", lambda r: r["objective"] == "visibility"),
        ("rating_lt_4_0", lambda r: r["rating"] < 4.0),
        ("rating_4_0_to_4_3", lambda r: 4.0 <= r["rating"] <= 4.3),
        ("rating_ge_4_4", lambda r: r["rating"] >= 4.4),
    ]
    for name, fn in slices:
        sub = [r for r in adv_rests if fn(r)]
        _, yg, es, ts, d_sub, X = build_w1_16(sub, "active_frac")
        res = run_twfe_did(yg, es, ts, d_sub, X)
        sp_sub = sum(ad_rw[(r["id"], wk)] for r in sub if r["early"] == 1 for wk in range(9, 17))
        fw_sub = float(d_sub.sum())
        heterogeneity[name] = {
            "n_advertisers": len(sub),
            "spend_early_w9_16": round(sp_sub, 2),
            "iroas_point": round(res["beta"] * fw_sub / sp_sub, 3),
            "ci_low": round(res["ci_low"] * fw_sub / sp_sub, 3),
            "ci_high": round(res["ci_high"] * fw_sub / sp_sub, 3),
            "p_value": res["p_value"],
        }

    # 8. Weekly trend table proving why ADV-vs-NON fails (Late ADV grew BEFORE launch!)
    weekly_series = []
    for wk in range(1, 27):
        ea = [ord_rw[(r["id"], wk)][0] for r in rests if r["early"] == 1 and r["adv"] == 1]
        en = [ord_rw[(r["id"], wk)][0] for r in rests if r["early"] == 1 and r["adv"] == 0]
        la = [ord_rw[(r["id"], wk)][0] for r in rests if r["early"] == 0 and r["adv"] == 1 and not (r["city"] == "Kolkata" and wk == 21)]
        ln = [ord_rw[(r["id"], wk)][0] for r in rests if r["early"] == 0 and r["adv"] == 0 and not (r["city"] == "Kolkata" and wk == 21)]
        weekly_series.append({
            "week": wk,
            "early_adv_orders": round(float(np.mean(ea)), 2),
            "early_non_orders": round(float(np.mean(en)), 2),
            "late_adv_orders": round(float(np.mean(la)), 2),
            "late_non_orders": round(float(np.mean(ln)), 2),
        })

    conn.close()

    output = {
        "naive_sales_roas": {
            "roas_24h_last_click": round(float(roas_24h), 4),
            "roas_72h_last_click": round(float(roas_72h), 4),
            "total_spend_inr": round(float(total_spend), 2),
        },
        "clean_did_w1_16": {
            "early_w9_16_spend_inr": round(early_w9_16_spend, 2),
            "city_itt_orders": itt_o,
            "city_itt_gmv": itt_g,
            "city_itt_iroas": itt_iroas,
            "adv_itt_iroas": adv_itt_iroas,
            "adv_active_orders": adv_act_o,
            "adv_active_gmv": adv_act_g,
            "adv_active_iroas": adv_act_iroas,
            "adv_continuous_spend_iroas": adv_sp_g,
            "non_adv_spillover_orders": spill_o,
            "non_adv_spillover_gmv": spill_g,
        },
        "role_reversal_w9_16_vs_w17_26": role_reversal,
        "city_level_collapsed_G9": {
            "diff_gmv_per_city_wk": round(obs_city_diff, 2),
            "implied_iroas": round(obs_city_diff * 4 * 8 / early_w9_16_spend, 3),
            "welch_t": round(float(city_welch_t), 3),
            "welch_p": round(float(city_welch_p), 4),
            "fisher_exact_p": round(fisher_p, 4),
        },
        "parallel_trends": {"city_itt": ev_itt, "adv_only": ev_adv},
        "heterogeneity": heterogeneity,
        "weekly_cohort_orders": weekly_series,
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(output, indent=2), encoding="utf-8")

    print("=== M3 Incrementality Summary ===")
    print(f"Naive Sales ROAS (24h / 72h): {roas_24h:.2f}x / {roas_72h:.2f}x")
    print(f"Clean City ITT iROAS:         {itt_iroas['point']:.3f}x  95% CI [{itt_iroas['ci_low']:.3f}x, {itt_iroas['ci_high']:.3f}x]")
    print(f"Clean ADV Active iROAS:       {adv_act_iroas['point']:.3f}x  95% CI [{adv_act_iroas['ci_low']:.3f}x, {adv_act_iroas['ci_high']:.3f}x]")
    print(f"Continuous Spend iROAS:       {adv_sp_g['beta']:.3f}x  95% CI [{adv_sp_g['ci_low']:.3f}x, {adv_sp_g['ci_high']:.3f}x]")
    print(f"Role-Reversal iROAS:          {role_reversal['iroas_point']:.3f}x  95% CI [{role_reversal['ci_low']:.3f}x, {role_reversal['ci_high']:.3f}x]")
    print(f"Collapsed G=9 Fisher p-value: {fisher_p:.4f}")
    print(f"Pre-trends Wald p (ITT ord/gmv): {ev_itt['pre_trends_orders_p']} / {ev_itt['pre_trends_gmv_p']}")
    print(f"Saved: {OUT_JSON}")


if __name__ == "__main__":
    main()
