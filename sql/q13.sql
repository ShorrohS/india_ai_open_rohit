-- Q13: What share of all ad spend comes from the top 10% of advertisers?
WITH rest_spend AS (
    SELECT
        restaurant_id,
        SUM(cost_inr) AS spend_inr,
        ROW_NUMBER() OVER (ORDER BY SUM(cost_inr) DESC) AS rn,
        COUNT(*) OVER () AS total_advertisers
    FROM fct_ad_clicks
    GROUP BY restaurant_id
)
SELECT
    MAX(total_advertisers) AS total_advertisers,
    CAST(ROUND(0.10 * MAX(total_advertisers)) AS INT) AS top_10pct_round_count,
    ROUND(100.0 * SUM(CASE WHEN rn <= 41 THEN spend_inr ELSE 0 END) / SUM(spend_inr), 4) AS top_41_share_pct,
    ROUND(100.0 * SUM(CASE WHEN rn <= 42 THEN spend_inr ELSE 0 END) / SUM(spend_inr), 4) AS top_42_share_pct
FROM rest_spend;
