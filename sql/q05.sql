-- Q5: What was total ad spend?
SELECT
    COUNT(*) AS total_clicks,
    ROUND(SUM(cost_inr), 2) AS total_ad_spend_inr,
    ROUND(SUM(CASE WHEN is_pre_campaign = 0 THEN cost_inr ELSE 0 END), 2) AS in_flight_spend_inr,
    ROUND(AVG(cost_inr), 4) AS avg_cpc_inr
FROM fct_ad_clicks;
