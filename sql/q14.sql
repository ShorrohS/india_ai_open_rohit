-- Q14: How did all-India GMV change in week 21 compared with week 20?
WITH w AS (
    SELECT
        SUM(CASE WHEN week_num = 20 THEN items_value_inr ELSE 0 END) AS week20_gmv_inr,
        SUM(CASE WHEN week_num = 21 THEN items_value_inr ELSE 0 END) AS week21_gmv_inr
    FROM fct_orders
    WHERE status = 'delivered' AND week_num IN (20, 21)
)
SELECT
    ROUND(week20_gmv_inr, 2) AS week20_gmv_inr,
    ROUND(week21_gmv_inr, 2) AS week21_gmv_inr,
    ROUND(week21_gmv_inr - week20_gmv_inr, 2) AS change_inr,
    ROUND(100.0 * (week21_gmv_inr - week20_gmv_inr) / week20_gmv_inr, 4) AS change_pct
FROM w;
