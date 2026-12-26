-- Q10: Which week had the lowest GMV in Kolkata, and by how much did it fall?
WITH weekly AS (
    SELECT
        week_num,
        MIN(order_date) AS week_start,
        MAX(order_date) AS week_end,
        COUNT(*) AS delivered_orders,
        ROUND(SUM(items_value_inr), 2) AS gmv_inr
    FROM fct_orders
    WHERE city = 'Kolkata' AND status = 'delivered'
    GROUP BY week_num
),
with_prev AS (
    SELECT
        *,
        LAG(gmv_inr) OVER (ORDER BY week_num) AS prev_week_gmv_inr
    FROM weekly
)
SELECT
    week_num,
    week_start,
    week_end,
    delivered_orders,
    gmv_inr,
    prev_week_gmv_inr,
    ROUND(gmv_inr - prev_week_gmv_inr, 2) AS wow_change_inr,
    ROUND(100.0 * (gmv_inr - prev_week_gmv_inr) / prev_week_gmv_inr, 2) AS wow_change_pct
FROM with_prev
ORDER BY gmv_inr ASC
LIMIT 3;
