-- Q6: What is the ROAS of Boost the way sales measures it?
-- Non-causal last-click attributed delivered GMV divided by total ad spend.
WITH spend AS (
    SELECT SUM(cost_inr) AS total_spend FROM fct_ad_clicks
)
SELECT
    ROUND(SUM(CASE WHEN is_last_click_deliv_24h = 1 THEN items_value_inr ELSE 0 END), 2) AS attributed_gmv_24h,
    ROUND(spend.total_spend, 2) AS total_spend_inr,
    ROUND(SUM(CASE WHEN is_last_click_deliv_24h = 1 THEN items_value_inr ELSE 0 END) / spend.total_spend, 4) AS roas_24h,
    ROUND(SUM(CASE WHEN is_last_click_deliv_72h = 1 THEN items_value_inr ELSE 0 END) / spend.total_spend, 4) AS roas_72h,
    ROUND(SUM(CASE WHEN is_last_click_deliv_7d  = 1 THEN items_value_inr ELSE 0 END) / spend.total_spend, 4) AS roas_7d
FROM fct_attribution, spend;
