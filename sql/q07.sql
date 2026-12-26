-- Q7: Which city has the highest CTR?
WITH city_imps AS (
    SELECT city, SUM(impressions) AS imps, SUM(viewable_impressions) AS vimps
    FROM fct_ad_impressions
    GROUP BY city
),
city_clicks AS (
    SELECT city, COUNT(*) AS clicks
    FROM fct_ad_clicks
    GROUP BY city
)
SELECT
    i.city,
    c.clicks,
    i.imps,
    ROUND(100.0 * c.clicks / i.imps, 4) AS ctr_pct,
    ROUND(100.0 * c.clicks / i.vimps, 4) AS viewable_ctr_pct
FROM city_imps i
JOIN city_clicks c ON i.city = c.city
ORDER BY ctr_pct DESC;
