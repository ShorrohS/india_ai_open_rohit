-- Q2: How many restaurants ran Boost at least once?
SELECT
    COUNT(DISTINCT restaurant_id) AS advertisers_total,
    COUNT(DISTINCT CASE WHEN objective = 'orders' THEN restaurant_id END) AS objective_orders,
    COUNT(DISTINCT CASE WHEN objective = 'visibility' THEN restaurant_id END) AS objective_visibility
FROM dim_campaigns;
