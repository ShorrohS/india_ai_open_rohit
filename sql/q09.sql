-- Q9: After launch, is the average order value different at restaurants that ran Boost?
-- Shows both pooled post-launch and cohort-level split (reveals Simpson's Paradox).
SELECT
    CASE WHEN r.is_early_cohort = 1 THEN 'Early (Jun 1)' ELSE 'Late (Jul 27)' END AS cohort,
    CASE WHEN r.is_advertiser = 1 THEN 'Boost' ELSE 'Non-Boost' END AS group_name,
    COUNT(*) AS delivered_orders,
    ROUND(AVG(o.items_value_inr), 2) AS aov_inr
FROM fct_orders o
JOIN dim_restaurants r ON o.restaurant_id = r.restaurant_id
WHERE o.status = 'delivered'
  AND o.order_date >= r.city_launch_date
GROUP BY cohort, group_name
UNION ALL
SELECT
    'ALL CITIES (pooled)' AS cohort,
    CASE WHEN r.is_advertiser = 1 THEN 'Boost' ELSE 'Non-Boost' END AS group_name,
    COUNT(*) AS delivered_orders,
    ROUND(AVG(o.items_value_inr), 2) AS aov_inr
FROM fct_orders o
JOIN dim_restaurants r ON o.restaurant_id = r.restaurant_id
WHERE o.status = 'delivered'
  AND o.order_date >= r.city_launch_date
GROUP BY group_name
ORDER BY cohort, group_name;
