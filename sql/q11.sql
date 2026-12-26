-- Q11: What share of orders were cancelled, and what share failed at payment?
SELECT
    status,
    COUNT(*) AS order_count,
    ROUND(100.0 * COUNT(*) / (SELECT COUNT(*) FROM fct_orders), 4) AS share_pct
FROM fct_orders
GROUP BY status
ORDER BY order_count DESC;
