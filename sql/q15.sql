-- Q15: How many distinct customers clicked an ad and then ordered from that restaurant?
SELECT
    COUNT(DISTINCT CASE WHEN status = 'delivered' AND lag_hours <= 24  THEN customer_id END) AS customers_deliv_24h,
    COUNT(DISTINCT CASE WHEN status = 'delivered' AND lag_hours <= 72  THEN customer_id END) AS customers_deliv_72h,
    COUNT(DISTINCT CASE WHEN status = 'delivered' AND lag_hours <= 168 THEN customer_id END) AS customers_deliv_7d,
    COUNT(DISTINCT CASE WHEN status = 'delivered' THEN customer_id END) AS customers_deliv_30d,
    (SELECT COUNT(DISTINCT k.customer_id)
     FROM fct_ad_clicks k
     JOIN fct_orders o
       ON k.restaurant_id = o.restaurant_id
      AND k.customer_id = o.customer_id
      AND o.order_ts >= k.click_ts
     WHERE o.status = 'delivered') AS customers_deliv_unbounded
FROM fct_attribution;
