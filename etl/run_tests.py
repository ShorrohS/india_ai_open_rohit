"""
Step 3: Automated Data Quality Test Suite (dbt-style checks in plain Python + SQL).

Tests every Gold table inside data/tomato.db using 5 standard categories:
  1. unique           - no duplicate primary keys
  2. not_null         - no missing values in critical columns
  3. relationships    - every foreign key points to a real parent row (no orphans)
  4. accepted_values  - only valid categories (e.g. 9 canonical cities, 3 order statuses)
  5. contracts        - business rules (e.g. viewable <= impressions, cost <= bid)

Plus a non-failing [WARN] check for real operational incidents (like Week-21 Kolkata).

Usage:
  python etl/run_tests.py
"""

import sqlite3
import sys
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "tomato.db"

# Every SQL test below counts "bad rows". Passing means the query returns 0!
TESTS = [
    # --- 1. UNIQUE (no duplicate primary keys) ---
    ("unique", "dim_restaurants.restaurant_id",
     "SELECT COUNT(*) FROM (SELECT restaurant_id FROM dim_restaurants GROUP BY 1 HAVING COUNT(*) > 1)"),
    ("unique", "dim_campaigns.campaign_id",
     "SELECT COUNT(*) FROM (SELECT campaign_id FROM dim_campaigns GROUP BY 1 HAVING COUNT(*) > 1)"),
    ("unique", "dim_calendar.(city, date)",
     "SELECT COUNT(*) FROM (SELECT city, date FROM dim_calendar GROUP BY 1,2 HAVING COUNT(*) > 1)"),
    ("unique", "fct_orders.order_id",
     "SELECT COUNT(*) FROM (SELECT order_id FROM fct_orders GROUP BY 1 HAVING COUNT(*) > 1)"),
    ("unique", "fct_ad_clicks.click_id",
     "SELECT COUNT(*) FROM (SELECT click_id FROM fct_ad_clicks GROUP BY 1 HAVING COUNT(*) > 1)"),
    ("unique", "fct_ad_impressions.(campaign_id, date)",
     "SELECT COUNT(*) FROM (SELECT campaign_id, date FROM fct_ad_impressions GROUP BY 1,2 HAVING COUNT(*) > 1)"),
    ("unique", "fct_sessions.(city, date, platform, app_version)",
     "SELECT COUNT(*) FROM (SELECT city, date, platform, app_version FROM fct_sessions GROUP BY 1,2,3,4 HAVING COUNT(*) > 1)"),
    ("unique", "mart_restaurant_week.(restaurant_id, week_num)",
     "SELECT COUNT(*) FROM (SELECT restaurant_id, week_num FROM mart_restaurant_week GROUP BY 1,2 HAVING COUNT(*) > 1)"),

    # --- 2. NOT_NULL (critical columns must never be empty) ---
    ("not_null", "fct_orders core columns",
     """SELECT COUNT(*) FROM fct_orders
        WHERE order_id IS NULL OR restaurant_id IS NULL OR city IS NULL
           OR order_ts IS NULL OR items_value_inr IS NULL OR status IS NULL OR week_num IS NULL"""),
    ("not_null", "fct_ad_clicks core columns",
     """SELECT COUNT(*) FROM fct_ad_clicks
        WHERE click_id IS NULL OR restaurant_id IS NULL OR customer_id IS NULL
           OR campaign_id IS NULL OR click_ts IS NULL OR cost_inr IS NULL"""),
    ("not_null", "fct_ad_impressions core columns",
     """SELECT COUNT(*) FROM fct_ad_impressions
        WHERE campaign_id IS NULL OR date IS NULL OR impressions IS NULL OR viewable_impressions IS NULL"""),
    ("not_null", "dim_restaurants core columns",
     """SELECT COUNT(*) FROM dim_restaurants
        WHERE restaurant_id IS NULL OR city IS NULL OR cuisine IS NULL OR rating IS NULL"""),

    # --- 3. RELATIONSHIPS (no orphan foreign keys) ---
    ("relationships", "fct_orders -> dim_restaurants",
     """SELECT COUNT(*) FROM fct_orders o
        LEFT JOIN dim_restaurants r ON o.restaurant_id = r.restaurant_id
        WHERE r.restaurant_id IS NULL"""),
    ("relationships", "fct_orders.city matches dim_restaurants.city",
     """SELECT COUNT(*) FROM fct_orders o
        JOIN dim_restaurants r ON o.restaurant_id = r.restaurant_id
        WHERE o.city != r.city"""),
    ("relationships", "dim_campaigns -> dim_restaurants",
     """SELECT COUNT(*) FROM dim_campaigns c
        LEFT JOIN dim_restaurants r ON c.restaurant_id = r.restaurant_id
        WHERE r.restaurant_id IS NULL"""),
    ("relationships", "fct_ad_clicks -> dim_campaigns",
     """SELECT COUNT(*) FROM fct_ad_clicks k
        LEFT JOIN dim_campaigns c ON k.campaign_id = c.campaign_id
        WHERE c.campaign_id IS NULL"""),
    ("relationships", "fct_ad_clicks -> dim_restaurants",
     """SELECT COUNT(*) FROM fct_ad_clicks k
        LEFT JOIN dim_restaurants r ON k.restaurant_id = r.restaurant_id
        WHERE r.restaurant_id IS NULL"""),
    ("relationships", "fct_ad_impressions -> dim_campaigns",
     """SELECT COUNT(*) FROM fct_ad_impressions i
        LEFT JOIN dim_campaigns c ON i.campaign_id = c.campaign_id
        WHERE c.campaign_id IS NULL"""),
    ("relationships", "fct_attribution -> fct_orders & fct_ad_clicks",
     """SELECT COUNT(*) FROM fct_attribution a
        LEFT JOIN fct_orders o ON a.order_id = o.order_id
        LEFT JOIN fct_ad_clicks k ON a.click_id = k.click_id
        WHERE o.order_id IS NULL OR k.click_id IS NULL"""),

    # --- 4. ACCEPTED_VALUES (only allowed categories) ---
    ("accepted_values", "fct_orders.city in 9 canonical cities",
     """SELECT COUNT(*) FROM fct_orders
        WHERE city NOT IN ('Ahmedabad','Bengaluru','Chennai','Delhi','Hyderabad','Jaipur','Kolkata','Mumbai','Pune')"""),
    ("accepted_values", "fct_orders.status in (delivered, cancelled, payment_failed)",
     "SELECT COUNT(*) FROM fct_orders WHERE status NOT IN ('delivered','cancelled','payment_failed')"),
    ("accepted_values", "fct_orders.platform in (android, ios, web)",
     "SELECT COUNT(*) FROM fct_orders WHERE platform NOT IN ('android','ios','web')"),
    ("accepted_values", "dim_campaigns.objective in (orders, visibility)",
     "SELECT COUNT(*) FROM dim_campaigns WHERE objective NOT IN ('orders','visibility')"),

    # --- 5. CONTRACTS (business & sanity rules) ---
    ("contract", "fct_orders.items_value_inr > 0 and discount <= items",
     "SELECT COUNT(*) FROM fct_orders WHERE items_value_inr <= 0 OR discount_inr < 0 OR discount_inr > items_value_inr"),
    ("contract", "fct_orders.week_num between 1 and 26",
     "SELECT COUNT(*) FROM fct_orders WHERE week_num < 1 OR week_num > 26"),
    ("contract", "fct_ad_impressions.viewable <= impressions",
     "SELECT COUNT(*) FROM fct_ad_impressions WHERE viewable_impressions > impressions OR impressions <= 0"),
    ("contract", "fct_ad_clicks daily clicks <= viewable_impressions",
     """WITH cd AS (
            SELECT campaign_id, click_date AS date, COUNT(*) AS clicks
            FROM fct_ad_clicks GROUP BY 1,2
        )
        SELECT COUNT(*) FROM cd
        LEFT JOIN fct_ad_impressions i ON cd.campaign_id = i.campaign_id AND cd.date = i.date
        WHERE i.campaign_id IS NULL OR cd.clicks > i.viewable_impressions"""),
    ("contract", "fct_ad_clicks.cost_inr > 0 and <= cpc_bid_inr",
     """SELECT COUNT(*) FROM fct_ad_clicks k
        JOIN dim_campaigns c ON k.campaign_id = c.campaign_id
        WHERE k.cost_inr <= 0 OR k.cost_inr > c.cpc_bid_inr + 0.001"""),
    ("contract", "dim_campaigns.end_date >= start_date",
     "SELECT COUNT(*) FROM dim_campaigns WHERE end_date < start_date"),
    ("contract", "mart_restaurant_week has exactly 28,080 balanced rows",
     "SELECT CASE WHEN (SELECT COUNT(*) FROM mart_restaurant_week) = 28080 THEN 0 ELSE 1 END"),
]

# Non-failing warnings for known real-world incidents (alerts, not corrupt ETL).
WARNINGS = [
    ("city-week payment_failed rate > 10%",
     """SELECT city || ' W' || week_num || ' (' ||
               ROUND(100.0 * SUM(CASE WHEN status='payment_failed' THEN 1 ELSE 0 END) / COUNT(*), 2) || '%)'
        FROM fct_orders
        GROUP BY city, week_num
        HAVING 1.0 * SUM(CASE WHEN status='payment_failed' THEN 1 ELSE 0 END) / COUNT(*) > 0.10"""),
    ("campaign-days exceeding daily_budget_inr",
     """WITH ds AS (
            SELECT campaign_id, click_date, SUM(cost_inr) AS sp
            FROM fct_ad_clicks GROUP BY 1,2
        )
        SELECT COUNT(*) || ' campaign-days over budget'
        FROM ds JOIN dim_campaigns c ON ds.campaign_id = c.campaign_id
        WHERE ds.sp > c.daily_budget_inr"""),
]


def main() -> int:
    if not DB_PATH.exists():
        print(f"[ERROR] Database not found: {DB_PATH}. Run 'python etl/build_db.py' first.")
        return 1

    # Open strictly read-only so tests can never accidentally edit data.
    conn = sqlite3.connect(f"file:{DB_PATH.as_posix()}?mode=ro", uri=True)

    passed = 0
    failed = 0

    print(f"Running {len(TESTS)} data quality tests on {DB_PATH.name}...\n")
    for category, name, sql in TESTS:
        bad_rows = conn.execute(sql).fetchone()[0]
        if bad_rows == 0:
            print(f"  [PASS] {category:<16s} | {name}")
            passed += 1
        else:
            print(f"  [FAIL] {category:<16s} | {name}  --> {bad_rows:,} bad row(s)")
            failed += 1

    print("\nOperational Incident Warnings (non-blocking):")
    for label, sql in WARNINGS:
        rows = conn.execute(sql).fetchall()
        details = ", ".join(str(r[0]) for r in rows) if rows else "none"
        print(f"  [WARN] {label}: {details}")

    conn.close()
    print(f"\nSummary: {passed} PASSED, {failed} FAILED out of {len(TESTS)} tests.")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
