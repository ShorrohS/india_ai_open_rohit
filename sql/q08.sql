-- Q8: Which cuisine converts clicks to orders best?
WITH cuisine_clicks AS (
    SELECT r.cuisine, COUNT(*) AS clicks
    FROM fct_ad_clicks k
    JOIN dim_restaurants r ON k.restaurant_id = r.restaurant_id
    GROUP BY r.cuisine
),
cuisine_conv AS (
    SELECT
        r.cuisine,
        COUNT(DISTINCT CASE WHEN a.status = 'delivered' AND a.lag_hours <= 24 THEN a.click_id END) AS conv_24h,
        COUNT(DISTINCT CASE WHEN a.status = 'delivered' AND a.lag_hours <= 72 THEN a.click_id END) AS conv_72h
    FROM fct_attribution a
    JOIN dim_restaurants r ON a.restaurant_id = r.restaurant_id
    GROUP BY r.cuisine
)
SELECT
    c.cuisine,
    c.clicks,
    ROUND(100.0 * v.conv_24h / c.clicks, 3) AS cvr_24h_pct,
    ROUND(100.0 * v.conv_72h / c.clicks, 3) AS cvr_72h_pct
FROM cuisine_clicks c
JOIN cuisine_conv v ON c.cuisine = v.cuisine
ORDER BY cvr_72h_pct DESC;
