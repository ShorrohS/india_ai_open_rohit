# Tomato Ads — 15 Business Questions (Auto-Generated from SQL)

Every number below is produced directly by running `sql/q01.sql`–`sql/q15.sql` against `data/tomato.db`.

## Q1. What was total GMV over the six months?
Query: `sql/q01.sql`

| delivered_orders | gmv_inr | net_collected_inr | gross_billed_inr |
| --- | --- | --- | --- |
| 766975 | 440228493.0 | 438146397.0 | 452819303.0 |

## Q2. How many restaurants ran Boost at least once?
Query: `sql/q02.sql`

| advertisers_total | objective_orders | objective_visibility |
| --- | --- | --- |
| 411 | 317 | 94 |

## Q3. What is the overall CTR of Boost?
Query: `sql/q03.sql`

| total_clicks | total_impressions | ctr_pct | viewable_impressions | viewable_ctr_pct |
| --- | --- | --- | --- | --- |
| 804876 | 35090638 | 2.2937 | 22838649 | 3.5242 |

## Q4. What share of Boost clicks led to an order?
Query: `sql/q04.sql`

| total_clicks | clicks_conv_24h | cvr_deliv_24h_pct | cvr_deliv_72h_pct | cvr_deliv_7d_pct |
| --- | --- | --- | --- | --- |
| 804876 | 42243 | 5.2484 | 6.2639 | 6.4404 |

## Q5. What was total ad spend?
Query: `sql/q05.sql`

| total_clicks | total_ad_spend_inr | in_flight_spend_inr | avg_cpc_inr |
| --- | --- | --- | --- |
| 804876 | 7774394.02 | 7770833.48 | 9.6591 |

## Q6. What is the ROAS of Boost the way sales measures it?
Query: `sql/q06.sql`

| attributed_gmv_24h | total_spend_inr | roas_24h | roas_72h | roas_7d |
| --- | --- | --- | --- | --- |
| 24289200.0 | 7774394.02 | 3.1243 | 3.7147 | 3.7868 |

## Q7. Which city has the highest CTR?
Query: `sql/q07.sql`

| city | clicks | imps | ctr_pct | viewable_ctr_pct |
| --- | --- | --- | --- | --- |
| Ahmedabad | 73929 | 2221401 | 3.328 | 5.1146 |
| Mumbai | 73812 | 2633825 | 2.8025 | 4.3089 |
| Chennai | 118891 | 4367656 | 2.7221 | 4.1872 |
| Kolkata | 62888 | 2384405 | 2.6375 | 4.0549 |
| Hyderabad | 110416 | 4857863 | 2.2729 | 3.4913 |
| Jaipur | 81418 | 3613159 | 2.2534 | 3.4667 |
| Pune | 103396 | 5289426 | 1.9548 | 2.9996 |
| Bengaluru | 112869 | 6035995 | 1.8699 | 2.8695 |
| Delhi | 67257 | 3686908 | 1.8242 | 2.8043 |

## Q8. Which cuisine converts clicks to orders best?
Query: `sql/q08.sql`

| cuisine | clicks | cvr_24h_pct | cvr_72h_pct |
| --- | --- | --- | --- |
| Pizza | 106520 | 5.974 | 7.109 |
| Street Food | 106404 | 5.75 | 6.911 |
| Chinese | 89556 | 5.324 | 6.342 |
| South Indian | 76598 | 5.213 | 6.264 |
| Healthy | 108399 | 5.247 | 6.194 |
| Desserts | 98356 | 5.046 | 6.007 |
| North Indian | 113895 | 4.866 | 5.797 |
| Biryani | 105148 | 4.573 | 5.504 |

## Q9. After launch, is average order value different at Boost restaurants?
Query: `sql/q09.sql`

| cohort | group_name | delivered_orders | aov_inr |
| --- | --- | --- | --- |
| ALL CITIES (pooled) | Boost | 182889 | 573.55 |
| ALL CITIES (pooled) | Non-Boost | 224917 | 573.92 |
| Early (Jun 1) | Boost | 101027 | 560.69 |
| Early (Jun 1) | Non-Boost | 139146 | 584.1 |
| Late (Jul 27) | Boost | 81862 | 589.44 |
| Late (Jul 27) | Non-Boost | 85771 | 557.39 |

## Q10. Which week had the lowest GMV in Kolkata, and by how much did it fall?
Query: `sql/q10.sql`

| week_num | week_start | week_end | delivered_orders | gmv_inr | prev_week_gmv_inr | wow_change_inr | wow_change_pct |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 21 | 2026-08-24 | 2026-08-30 | 2704 | 1498844.0 | 1895020.0 | -396176.0 | -20.91 |
| 6 | 2026-05-11 | 2026-05-17 | 3033 | 1700202.0 | 1722770.0 | -22568.0 | -1.31 |
| 5 | 2026-05-04 | 2026-05-10 | 3031 | 1722770.0 | 1725269.0 | -2499.0 | -0.14 |

## Q11. What share of orders were cancelled, and what share failed at payment?
Query: `sql/q11.sql`

| status | order_count | share_pct |
| --- | --- | --- |
| delivered | 766975 | 94.4626 |
| cancelled | 32060 | 3.9486 |
| payment_failed | 12900 | 1.5888 |

## Q12. Which restaurant spent the most on Boost, and how much?
Query: `sql/q12.sql`

| restaurant_id | name | city | cuisine | clicks | total_spend_inr |
| --- | --- | --- | --- | --- | --- |
| RCHE093 | Che Street Food Kitchen 93 | Chennai | Street Food | 3345 | 40783.67 |
| RBEN091 | Ben South Indian Kitchen 91 | Bengaluru | South Indian | 3405 | 39767.56 |
| RCHE101 | Che North Indian Kitchen 101 | Chennai | North Indian | 3095 | 39553.13 |
| RBEN092 | Ben Pizza Kitchen 92 | Bengaluru | Pizza | 3059 | 39118.87 |
| RHYD079 | Hyd Pizza Kitchen 79 | Hyderabad | Pizza | 3342 | 39071.56 |

## Q13. What share of all ad spend comes from the top 10% of advertisers?
Query: `sql/q13.sql`

| total_advertisers | top_10pct_round_count | top_41_share_pct | top_42_share_pct |
| --- | --- | --- | --- |
| 411 | 41 | 18.8343 | 19.2562 |

## Q14. How did all-India GMV change in week 21 compared with week 20?
Query: `sql/q14.sql`

| week20_gmv_inr | week21_gmv_inr | change_inr | change_pct |
| --- | --- | --- | --- |
| 17249386.0 | 17364122.0 | 114736.0 | 0.6652 |

## Q15. How many distinct customers clicked an ad and then ordered from that restaurant?
Query: `sql/q15.sql`

| customers_deliv_24h | customers_deliv_72h | customers_deliv_7d | customers_deliv_30d | customers_deliv_unbounded |
| --- | --- | --- | --- | --- |
| 34483 | 39586 | 39927 | 41457 | 43177 |
