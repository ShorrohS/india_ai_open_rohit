-- Q12: Which restaurant spent the most on Boost, and how much?
SELECT
    k.restaurant_id,
    r.name,
    r.city,
    r.cuisine,
    COUNT(*) AS clicks,
    ROUND(SUM(k.cost_inr), 2) AS total_spend_inr
FROM fct_ad_clicks k
JOIN dim_restaurants r ON k.restaurant_id = r.restaurant_id
GROUP BY k.restaurant_id, r.name, r.city, r.cuisine
ORDER BY total_spend_inr DESC
LIMIT 5;
