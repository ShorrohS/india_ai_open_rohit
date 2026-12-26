-- Q4: What share of Boost clicks led to an order?
-- Primary: delivered order within 24h; extended tail: 72h (before 12x lag drop).
SELECT
    (SELECT COUNT(*) FROM fct_ad_clicks) AS total_clicks,
    COUNT(DISTINCT CASE WHEN status = 'delivered' AND lag_hours <= 24 THEN click_id END) AS clicks_conv_24h,
    ROUND(100.0 * COUNT(DISTINCT CASE WHEN status = 'delivered' AND lag_hours <= 24 THEN click_id END)
          / (SELECT COUNT(*) FROM fct_ad_clicks), 4) AS cvr_deliv_24h_pct,
    ROUND(100.0 * COUNT(DISTINCT CASE WHEN status = 'delivered' AND lag_hours <= 72 THEN click_id END)
          / (SELECT COUNT(*) FROM fct_ad_clicks), 4) AS cvr_deliv_72h_pct,
    ROUND(100.0 * COUNT(DISTINCT CASE WHEN status = 'delivered' AND lag_hours <= 168 THEN click_id END)
          / (SELECT COUNT(*) FROM fct_ad_clicks), 4) AS cvr_deliv_7d_pct
FROM fct_attribution;
