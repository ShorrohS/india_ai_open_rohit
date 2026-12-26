-- Q3: What is the overall CTR of Boost?
-- Reports both total-impression CTR (primary) and viewable-impression CTR.
SELECT
    (SELECT COUNT(*) FROM fct_ad_clicks) AS total_clicks,
    SUM(impressions) AS total_impressions,
    ROUND(100.0 * (SELECT COUNT(*) FROM fct_ad_clicks) / SUM(impressions), 4) AS ctr_pct,
    SUM(viewable_impressions) AS viewable_impressions,
    ROUND(100.0 * (SELECT COUNT(*) FROM fct_ad_clicks) / SUM(viewable_impressions), 4) AS viewable_ctr_pct
FROM fct_ad_impressions;
