-- Q1: What was total GMV over the six months?
-- Canonical definition: delivered orders, items_value_inr (deduplicated).
SELECT
    COUNT(*) AS delivered_orders,
    ROUND(SUM(items_value_inr), 2) AS gmv_inr,
    ROUND(SUM(items_value_inr + delivery_fee_inr - discount_inr), 2) AS net_collected_inr,
    ROUND(SUM(items_value_inr + delivery_fee_inr), 2) AS gross_billed_inr
FROM fct_orders
WHERE status = 'delivered';
