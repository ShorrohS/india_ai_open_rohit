# Tomato Ads — Data Dictionary & Spec Ambiguity Log (M1)

Clean SQLite Star Schema built by `etl/build_db.py` and verified by `30 / 30` automated tests in `etl/run_tests.py`.

## Tables & Grain

| Table | Type | Grain (Primary Key) | Rows | Description |
|---|---|---|---:|---|
| `dim_restaurants` | Dimension | `restaurant_id` | `1,080` | `9 cities × 120 restaurants`; includes `is_early_cohort`, `city_launch_date`, `is_advertiser`. |
| `dim_campaigns` | Dimension | `campaign_id` | `411` | One Boost campaign per advertising restaurant (`start_date`, `end_date`, `cpc_bid_inr`, `daily_budget_inr`, `objective`). |
| `dim_calendar` | Dimension | `(city, date)` | `1,638` | `182 days × 9 cities` (`2026-04-06` → `2026-10-04`), `week_num` (`1–26`), `rain_mm`, `is_festival`, `festival_name`. |
| `fct_orders` | Fact | `order_id` | `811,935` | Deduplicated order attempts; canonical `city`, `raw_city`, `status`, INR values, `is_null_customer`, `is_city_alias_fixed`. |
| `fct_ad_clicks` | Fact | `click_id` | `804,876` | Boost clicks (`android`/`ios`); `cost_inr`, `is_pre_campaign`, `is_overnight_click`. |
| `fct_ad_impressions` | Fact | `(campaign_id, date)` | `30,821` | Daily served and viewable impressions (`~65%` viewability across all cities); `is_pre_campaign`. |
| `fct_sessions` | Fact | `(city, date, platform, app_version)` | `4,920` | Daily app session traffic (complete 182 days per city × platform). |
| `fct_attribution` | Bridge | `(click_id, order_id)` | ~`59,002` | Click-to-order pairs (same restaurant + customer within 30d) with `is_last_click_deliv_24h / 72h / 7d / 30d`. |
| `mart_restaurant_week` | Mart | `(restaurant_id, week_num)` | `28,080` | Balanced `1,080 × 26` panel for DiD incrementality & dashboards. |
| `dq_summary` | Audit | `check_name` | `9` | Exact row counts of cleaning actions performed at build time. |

## Data Quality Fixes Applied

| Defect | Count | Action |
|---|---:|---|
| Duplicate `order_id` rows (`5` conflicting) | `1,200` | Smart `ROW_NUMBER()` preferring non-null `customer_id` and canonical city. |
| Legacy city aliases (`New Delhi`, `Calcutta`, `Bangalore`, `Bombay`) | `367` (clean) | Standardized via `dim_restaurants.city`; `raw_city` retained. |
| Null `customer_id` orders | `397` (clean) | Retained for GMV totals; excluded from customer attribution joins. |
| Pre-campaign clicks / impression rows | `368` / `271` | Flagged `is_pre_campaign = 1` (billed `₹3,560.54`, `0.046%` of spend). |
| Overnight `00:00–07:59` clicks | `17,518` | Flagged `is_overnight_click = 1`; retained (`100%` of sample links to orders within 7d). |
| Over-budget campaign-days | `1,408` | Audited (`₹69,087.83` excess above `daily_budget_inr`). |
| Kolkata W21 `android 7.4.0` outage | `1,374` attempts | Preserved in facts; excluded from DiD estimation via `active_incidents.json`. |

## Metric Ambiguity Resolutions

1. **GMV:** `SUM(items_value_inr)` on deduplicated `status = 'delivered'` orders (`₹440,228,493`). Alternatives (`net_collected` `₹438.15M`, `gross_billed` `₹452.82M`) documented in `sql/q01.sql`.
2. **Ad Spend:** `SUM(cost_inr)` across all `fct_ad_clicks` (`₹7,774,394.02`).
3. **CTR:** `clicks / SUM(impressions)` (`2.29%`). Viewable CTR = `3.52%`; viewability is flat (`65.0%–65.2%`) across all 9 cities.
4. **Attribution Window:** `24h` primary (`5.25%` CVR, `3.12x` naive last-click ROAS) + `72h` extended tail (`6.26%` CVR, `3.71x` naive ROAS). After `72h`, click-to-order rate drops **12×** to background noise.
5. **Active Campaign:** `date BETWEEN start_date AND end_date` (`77` of `411` campaigns ended before `2026-10-04`).
6. **Week:** Project Weeks `1–26` starting Monday `2026-04-06` (Week 21 = `2026-08-24` to `2026-08-30`, ISO W35).
