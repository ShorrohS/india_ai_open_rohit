"""
Step 2: Build the clean SQLite warehouse (tomato.db) from the 7 raw CSV files.

What this script does (Bronze -> Silver -> Gold):
  1. Loads all 7 raw CSV files into temporary "raw_*" tables.
  2. Cleans known production defects:
     - Deduplicates 1,200 duplicate order_id rows (keeps most complete/canonical row).
     - Fixes 369 non-canonical city aliases using restaurants.city.
     - Flags (does NOT drop) 397 NULL customer_id orders, 368 pre-campaign clicks,
       and 17,518 overnight (00:00-07:59) clicks so totals stay honest.
  3. Builds clean Star Schema tables (dim_* and fct_*), an attribution bridge table
     (fct_attribution) for fast 24h / 72h / 7d last-click queries, a DiD-ready
     mart (mart_restaurant_week), and a dq_summary audit table.
  4. Drops temporary raw_* tables and runs VACUUM to keep tomato.db compact.

Usage:
  python etl/build_db.py
  python etl/build_db.py --raw-dir "path/to/csvs"
"""

import argparse
import csv
import sqlite3
import time
from pathlib import Path

# Four cities launched Boost early on Mon 2026-06-01 (Week 9).
EARLY_CITIES = ("Bengaluru", "Hyderabad", "Pune", "Chennai")

# Project Week 1 starts on Monday 2026-04-06 (26 full Mon-Sun weeks).
WEEK_1_START = "2026-04-06"


def project_week_sql(date_expr: str) -> str:
    """SQL snippet that turns any 'YYYY-MM-DD' date into Project Week 1..26."""
    return f"CAST((julianday({date_expr}) - julianday('{WEEK_1_START}')) / 7 AS INT) + 1"


def find_raw_dir(cli_arg: str | None, project_root: Path) -> Path:
    """Locate the folder containing orders.csv."""
    if cli_arg:
        return Path(cli_arg).resolve()
    local_data = project_root / "data"
    if (local_data / "orders.csv").exists():
        return local_data
    parent_dir = project_root.parent
    if (parent_dir / "orders.csv").exists():
        return parent_dir
    raise FileNotFoundError(
        "Could not find orders.csv. Put the CSVs in data/ or pass --raw-dir <path>."
    )


def cast_value(raw: str, cast_fn):
    """Convert empty CSV strings to SQL NULL, otherwise cast to int/float/str."""
    if raw is None or raw == "":
        return None
    if cast_fn is int:
        return int(float(raw))
    return cast_fn(raw)


def load_csv_table(conn: sqlite3.Connection, csv_path: Path, table_name: str, ddl: str, casts: list):
    """Stream one CSV file into a SQLite table in batches of 50,000 rows."""
    conn.execute(f"DROP TABLE IF EXISTS {table_name}")
    conn.execute(ddl)
    placeholders = ",".join(["?"] * len(casts))
    insert_sql = f"INSERT INTO {table_name} VALUES ({placeholders})"

    batch = []
    count = 0
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        next(reader)  # skip header row
        for row in reader:
            if len(row) != len(casts):
                raise ValueError(f"{csv_path.name}: expected {len(casts)} cols, got {len(row)}")
            batch.append([cast_value(val, fn) for val, fn in zip(row, casts)])
            count += 1
            if len(batch) >= 50_000:
                conn.executemany(insert_sql, batch)
                batch.clear()
    if batch:
        conn.executemany(insert_sql, batch)
    conn.commit()
    print(f"  Loaded {table_name:<20s}: {count:>9,} rows")


def build_warehouse(raw_dir: Path, db_path: Path) -> None:
    """Run the full Bronze -> Silver -> Gold build."""
    t0 = time.time()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(db_path)
    # Speed up initial build (safe because we rebuild from scratch on error).
    conn.execute("PRAGMA journal_mode = OFF;")
    conn.execute("PRAGMA synchronous = OFF;")
    conn.execute("PRAGMA temp_store = MEMORY;")

    print(f"Reading CSVs from: {raw_dir}")
    print(f"Writing DB to:     {db_path}\n")

    # 1. BRONZE: Load all 7 raw CSV files untouched.
    print("[1/5] Loading raw CSVs (Bronze)...")
    load_csv_table(
        conn, raw_dir / "restaurants.csv", "raw_restaurants",
        "CREATE TABLE raw_restaurants (restaurant_id TEXT, name TEXT, city TEXT, cuisine TEXT, rating REAL, avg_item_price REAL, onboarded_at TEXT)",
        [str, str, str, str, float, float, str],
    )
    load_csv_table(
        conn, raw_dir / "campaigns.csv", "raw_campaigns",
        "CREATE TABLE raw_campaigns (campaign_id TEXT, restaurant_id TEXT, start_date TEXT, end_date TEXT, cpc_bid_inr REAL, daily_budget_inr REAL, objective TEXT)",
        [str, str, str, str, float, float, str],
    )
    load_csv_table(
        conn, raw_dir / "calendar.csv", "raw_calendar",
        "CREATE TABLE raw_calendar (date TEXT, city TEXT, rain_mm REAL, is_festival TEXT, festival_name TEXT)",
        [str, str, float, str, str],
    )
    load_csv_table(
        conn, raw_dir / "sessions.csv", "raw_sessions",
        "CREATE TABLE raw_sessions (city TEXT, date TEXT, platform TEXT, app_version TEXT, sessions INTEGER)",
        [str, str, str, str, int],
    )
    load_csv_table(
        conn, raw_dir / "ad_impressions.csv", "raw_ad_impressions",
        "CREATE TABLE raw_ad_impressions (campaign_id TEXT, date TEXT, impressions INTEGER, viewable_impressions INTEGER)",
        [str, str, int, int],
    )
    load_csv_table(
        conn, raw_dir / "ad_clicks.csv", "raw_ad_clicks",
        "CREATE TABLE raw_ad_clicks (click_id TEXT, restaurant_id TEXT, customer_id TEXT, click_ts TEXT, campaign_id TEXT, cost_inr REAL, platform TEXT)",
        [str, str, str, str, str, float, str],
    )
    load_csv_table(
        conn, raw_dir / "orders.csv", "raw_orders",
        "CREATE TABLE raw_orders (order_id TEXT, restaurant_id TEXT, customer_id TEXT, city TEXT, order_ts TEXT, platform TEXT, app_version TEXT, payment_method TEXT, items_value_inr REAL, delivery_fee_inr REAL, discount_inr REAL, status TEXT)",
        [str, str, str, str, str, str, str, str, float, float, float, str],
    )

    # 2. GOLD DIMENSIONS (small lookup tables).
    print("\n[2/5] Building dimension tables (Gold)...")
    conn.execute(f"""
        CREATE TABLE dim_restaurants AS
        SELECT
            r.restaurant_id,
            r.name,
            r.city,
            r.cuisine,
            r.rating,
            r.avg_item_price,
            r.onboarded_at,
            CASE WHEN r.city IN {EARLY_CITIES} THEN 1 ELSE 0 END AS is_early_cohort,
            CASE WHEN r.city IN {EARLY_CITIES} THEN '2026-06-01' ELSE '2026-07-27' END AS city_launch_date,
            CASE WHEN c.restaurant_id IS NOT NULL THEN 1 ELSE 0 END AS is_advertiser
        FROM raw_restaurants r
        LEFT JOIN (SELECT DISTINCT restaurant_id FROM raw_campaigns) c
          ON r.restaurant_id = c.restaurant_id
    """)
    conn.execute("CREATE UNIQUE INDEX idx_dim_rest_id ON dim_restaurants(restaurant_id)")

    conn.execute("""
        CREATE TABLE dim_campaigns AS
        SELECT campaign_id, restaurant_id, start_date, end_date, cpc_bid_inr, daily_budget_inr, objective
        FROM raw_campaigns
    """)
    conn.execute("CREATE UNIQUE INDEX idx_dim_camp_id ON dim_campaigns(campaign_id)")
    conn.execute("CREATE INDEX idx_dim_camp_rest ON dim_campaigns(restaurant_id)")

    conn.execute(f"""
        CREATE TABLE dim_calendar AS
        SELECT
            date,
            city,
            {project_week_sql('date')} AS week_num,
            rain_mm,
            CASE WHEN is_festival = 'True' THEN 1 ELSE 0 END AS is_festival,
            festival_name
        FROM raw_calendar
    """)
    conn.execute("CREATE UNIQUE INDEX idx_dim_cal_pk ON dim_calendar(city, date)")

    # 3. GOLD FACT TABLES (cleaned & flagged).
    print("[3/5] Cleaning & building fact tables (Gold)...")

    # Smart dedup on orders: keep non-null customer_id and canonical restaurant city first.
    conn.execute(f"""
        CREATE TABLE fct_orders AS
        WITH ranked AS (
            SELECT
                o.order_id,
                o.restaurant_id,
                o.customer_id,
                r.city AS city,
                o.city AS raw_city,
                o.order_ts,
                substr(o.order_ts, 1, 10) AS order_date,
                {project_week_sql('substr(o.order_ts, 1, 10)')} AS week_num,
                o.platform,
                o.app_version,
                o.payment_method,
                o.items_value_inr,
                o.delivery_fee_inr,
                o.discount_inr,
                o.status,
                CASE WHEN o.customer_id IS NULL THEN 1 ELSE 0 END AS is_null_customer,
                CASE WHEN o.city != r.city THEN 1 ELSE 0 END AS is_city_alias_fixed,
                ROW_NUMBER() OVER (
                    PARTITION BY o.order_id
                    ORDER BY
                        CASE WHEN o.customer_id IS NOT NULL THEN 0 ELSE 1 END,
                        CASE WHEN o.city = r.city THEN 0 ELSE 1 END,
                        o.rowid
                ) AS rn
            FROM raw_orders o
            JOIN dim_restaurants r ON o.restaurant_id = r.restaurant_id
        )
        SELECT
            order_id, restaurant_id, customer_id, city, raw_city, order_ts, order_date,
            week_num, platform, app_version, payment_method,
            items_value_inr, delivery_fee_inr, discount_inr, status,
            is_null_customer, is_city_alias_fixed
        FROM ranked
        WHERE rn = 1
    """)
    conn.execute("CREATE UNIQUE INDEX idx_fct_ord_id ON fct_orders(order_id)")
    conn.execute("CREATE INDEX idx_fct_ord_rc_ts ON fct_orders(restaurant_id, customer_id, order_ts)")
    conn.execute("CREATE INDEX idx_fct_ord_city_wk ON fct_orders(city, week_num)")
    conn.execute("CREATE INDEX idx_fct_ord_rest_wk ON fct_orders(restaurant_id, week_num)")
    conn.execute("CREATE INDEX idx_fct_ord_status ON fct_orders(status)")

    # Clicks: preserve all rows, flag pre-campaign & overnight timestamps for transparency.
    conn.execute(f"""
        CREATE TABLE fct_ad_clicks AS
        SELECT
            k.click_id,
            k.restaurant_id,
            k.customer_id,
            k.campaign_id,
            r.city,
            k.click_ts,
            substr(k.click_ts, 1, 10) AS click_date,
            {project_week_sql('substr(k.click_ts, 1, 10)')} AS week_num,
            k.cost_inr,
            k.platform,
            CASE WHEN substr(k.click_ts, 1, 10) < c.start_date THEN 1 ELSE 0 END AS is_pre_campaign,
            CASE WHEN substr(k.click_ts, 12, 2) < '08' THEN 1 ELSE 0 END AS is_overnight_click
        FROM raw_ad_clicks k
        JOIN dim_campaigns c ON k.campaign_id = c.campaign_id
        JOIN dim_restaurants r ON k.restaurant_id = r.restaurant_id
    """)
    conn.execute("CREATE UNIQUE INDEX idx_fct_clk_id ON fct_ad_clicks(click_id)")
    conn.execute("CREATE INDEX idx_fct_clk_rc_ts ON fct_ad_clicks(restaurant_id, customer_id, click_ts)")
    conn.execute("CREATE INDEX idx_fct_clk_camp_dt ON fct_ad_clicks(campaign_id, click_date)")

    # Impressions: flag pre-campaign rows.
    conn.execute(f"""
        CREATE TABLE fct_ad_impressions AS
        SELECT
            i.campaign_id,
            c.restaurant_id,
            r.city,
            i.date,
            {project_week_sql('i.date')} AS week_num,
            i.impressions,
            i.viewable_impressions,
            CASE WHEN i.date < c.start_date THEN 1 ELSE 0 END AS is_pre_campaign
        FROM raw_ad_impressions i
        JOIN dim_campaigns c ON i.campaign_id = c.campaign_id
        JOIN dim_restaurants r ON c.restaurant_id = r.restaurant_id
    """)
    conn.execute("CREATE UNIQUE INDEX idx_fct_imp_pk ON fct_ad_impressions(campaign_id, date)")

    # Sessions: add week_num for easy Week-21 joins.
    conn.execute(f"""
        CREATE TABLE fct_sessions AS
        SELECT
            city,
            date,
            {project_week_sql('date')} AS week_num,
            platform,
            app_version,
            sessions
        FROM raw_sessions
    """)
    conn.execute("CREATE UNIQUE INDEX idx_fct_ses_pk ON fct_sessions(city, date, platform, app_version)")

    # 4. ATTRIBUTION BRIDGE & ANALYTICAL MART.
    print("[4/5] Precomputing attribution bridge & restaurant-week mart...")

    # Pair every click with any order from the SAME restaurant + customer within 30 days.
    # Mark which click is the LAST click (nearest prior click) before each order at 24h, 72h, 7d, 30d.
    conn.execute("""
        CREATE TABLE fct_attribution AS
        WITH pairs AS (
            SELECT
                k.click_id,
                k.campaign_id,
                k.restaurant_id,
                k.customer_id,
                k.city,
                k.click_ts,
                k.cost_inr,
                o.order_id,
                o.order_ts,
                o.status,
                o.items_value_inr,
                o.delivery_fee_inr,
                o.discount_inr,
                (julianday(o.order_ts) - julianday(k.click_ts)) * 24.0 AS lag_hours
            FROM fct_ad_clicks k
            JOIN fct_orders o
              ON k.restaurant_id = o.restaurant_id
             AND k.customer_id = o.customer_id
             AND o.order_ts >= k.click_ts
             AND (julianday(o.order_ts) - julianday(k.click_ts)) <= 30.0
        ),
        ranked AS (
            SELECT
                *,
                ROW_NUMBER() OVER (PARTITION BY order_id ORDER BY lag_hours ASC, click_id DESC) AS rn_all,
                ROW_NUMBER() OVER (
                    PARTITION BY order_id, status
                    ORDER BY lag_hours ASC, click_id DESC
                ) AS rn_status
            FROM pairs
        )
        SELECT
            click_id, campaign_id, restaurant_id, customer_id, city,
            click_ts, cost_inr, order_id, order_ts, status,
            items_value_inr, delivery_fee_inr, discount_inr, lag_hours,
            CASE WHEN status = 'delivered' AND rn_status = 1 AND lag_hours <= 24.0  THEN 1 ELSE 0 END AS is_last_click_deliv_24h,
            CASE WHEN status = 'delivered' AND rn_status = 1 AND lag_hours <= 72.0  THEN 1 ELSE 0 END AS is_last_click_deliv_72h,
            CASE WHEN status = 'delivered' AND rn_status = 1 AND lag_hours <= 168.0 THEN 1 ELSE 0 END AS is_last_click_deliv_7d,
            CASE WHEN status = 'delivered' AND rn_status = 1 AND lag_hours <= 720.0 THEN 1 ELSE 0 END AS is_last_click_deliv_30d,
            CASE WHEN rn_all = 1 AND lag_hours <= 168.0 THEN 1 ELSE 0 END AS is_last_click_all_7d
        FROM ranked
    """)
    conn.execute("CREATE INDEX idx_fct_attr_click ON fct_attribution(click_id)")
    conn.execute("CREATE INDEX idx_fct_attr_order ON fct_attribution(order_id)")

    # Balanced 1,080 x 26 = 28,080 restaurant-week mart for DiD & dashboard trends.
    conn.execute("""
        CREATE TABLE mart_restaurant_week AS
        WITH weeks AS (
            SELECT DISTINCT week_num FROM dim_calendar
        ),
        ord_agg AS (
            SELECT
                restaurant_id, week_num,
                COUNT(*) AS order_attempts,
                SUM(CASE WHEN status = 'delivered' THEN 1 ELSE 0 END) AS delivered_orders,
                SUM(CASE WHEN status = 'cancelled' THEN 1 ELSE 0 END) AS cancelled_orders,
                SUM(CASE WHEN status = 'payment_failed' THEN 1 ELSE 0 END) AS payment_failed_orders,
                SUM(CASE WHEN status = 'delivered' THEN items_value_inr ELSE 0 END) AS gmv_inr
            FROM fct_orders
            GROUP BY restaurant_id, week_num
        ),
        clk_agg AS (
            SELECT restaurant_id, week_num, COUNT(*) AS clicks, SUM(cost_inr) AS ad_spend_inr
            FROM fct_ad_clicks
            GROUP BY restaurant_id, week_num
        ),
        cal_agg AS (
            SELECT city, week_num, SUM(rain_mm) AS rain_mm, SUM(is_festival) AS festival_days
            FROM dim_calendar
            GROUP BY city, week_num
        )
        SELECT
            r.restaurant_id,
            r.city,
            r.cuisine,
            r.rating,
            r.is_early_cohort,
            r.is_advertiser,
            w.week_num,
            COALESCE(o.order_attempts, 0) AS order_attempts,
            COALESCE(o.delivered_orders, 0) AS delivered_orders,
            COALESCE(o.cancelled_orders, 0) AS cancelled_orders,
            COALESCE(o.payment_failed_orders, 0) AS payment_failed_orders,
            ROUND(COALESCE(o.gmv_inr, 0.0), 2) AS gmv_inr,
            COALESCE(k.clicks, 0) AS clicks,
            ROUND(COALESCE(k.ad_spend_inr, 0.0), 2) AS ad_spend_inr,
            ROUND(COALESCE(cal.rain_mm, 0.0), 2) AS rain_mm,
            COALESCE(cal.festival_days, 0) AS festival_days
        FROM dim_restaurants r
        CROSS JOIN weeks w
        LEFT JOIN ord_agg o ON r.restaurant_id = o.restaurant_id AND w.week_num = o.week_num
        LEFT JOIN clk_agg k ON r.restaurant_id = k.restaurant_id AND w.week_num = k.week_num
        LEFT JOIN cal_agg cal ON r.city = cal.city AND w.week_num = cal.week_num
    """)
    conn.execute("CREATE UNIQUE INDEX idx_mart_rw_pk ON mart_restaurant_week(restaurant_id, week_num)")

    # Record exact cleaning audit counts inside the database itself.
    conn.execute("""
        CREATE TABLE dq_summary (
            check_name TEXT PRIMARY KEY,
            count_value INTEGER,
            action_taken TEXT
        )
    """)
    dq_rows = [
        ("raw_order_rows", conn.execute("SELECT COUNT(*) FROM raw_orders").fetchone()[0], "Loaded from orders.csv"),
        ("duplicate_order_rows_removed", conn.execute("SELECT (SELECT COUNT(*) FROM raw_orders) - (SELECT COUNT(*) FROM fct_orders)").fetchone()[0], "Smart dedup keeping non-null customer_id & canonical city"),
        ("clean_order_rows", conn.execute("SELECT COUNT(*) FROM fct_orders").fetchone()[0], "Stored in fct_orders"),
        ("city_aliases_standardized", conn.execute("SELECT SUM(is_city_alias_fixed) FROM fct_orders").fetchone()[0], "Mapped legacy names to restaurants.city"),
        ("null_customer_orders_flagged", conn.execute("SELECT SUM(is_null_customer) FROM fct_orders").fetchone()[0], "Kept for GMV, excluded from customer attribution"),
        ("pre_campaign_clicks_flagged", conn.execute("SELECT SUM(is_pre_campaign) FROM fct_ad_clicks").fetchone()[0], "Flagged is_pre_campaign = 1"),
        ("overnight_clicks_flagged", conn.execute("SELECT SUM(is_overnight_click) FROM fct_ad_clicks").fetchone()[0], "Flagged is_overnight_click = 1 (retained)"),
        ("pre_campaign_imp_rows_flagged", conn.execute("SELECT SUM(is_pre_campaign) FROM fct_ad_impressions").fetchone()[0], "Flagged is_pre_campaign = 1"),
        ("over_budget_campaign_days", conn.execute("""
            WITH ds AS (SELECT campaign_id, click_date, SUM(cost_inr) AS sp FROM fct_ad_clicks GROUP BY 1,2)
            SELECT COUNT(*) FROM ds JOIN dim_campaigns c ON ds.campaign_id = c.campaign_id
            WHERE ds.sp > c.daily_budget_inr
        """).fetchone()[0], "Audited for Ads Ops pacing alert"),
    ]
    conn.executemany("INSERT INTO dq_summary VALUES (?, ?, ?)", dq_rows)

    # 5. Drop temporary raw tables & compact database file for fast hosting.
    print("[5/5] Dropping temp raw tables and compacting database...")
    for tbl in ("raw_restaurants", "raw_campaigns", "raw_calendar", "raw_sessions",
                "raw_ad_impressions", "raw_ad_clicks", "raw_orders"):
        conn.execute(f"DROP TABLE {tbl}")
    conn.commit()
    conn.execute("VACUUM")
    conn.close()

    size_mb = db_path.stat().st_size / (1024 * 1024)
    print(f"\nDone in {time.time() - t0:.1f}s! Final DB size: {size_mb:.1f} MB")
    print("\nData Quality Summary:")
    for name, val, action in dq_rows:
        print(f"  - {name:<32s}: {val:>9,}  ({action})")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build clean tomato.db SQLite warehouse.")
    parser.add_argument("--raw-dir", default=None, help="Folder containing the 7 CSV files.")
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parent.parent
    raw_dir = find_raw_dir(args.raw_dir, project_root)
    db_path = project_root / "data" / "tomato.db"
    build_warehouse(raw_dir, db_path)


if __name__ == "__main__":
    main()
