-- =====================================================================
-- 03_questions.sql : the 12 business questions (requirement M3)
-- Each query starts with a line "-- @Qn: title". src/pipeline.py splits
-- the file on those lines, runs each query and writes the answer table
-- (outputs/answers.md) with the query next to its result.
-- Definitions: night = 00:00-04:00 IST; since launch = on/after
-- 2026-09-28 00:00 IST; cleaned delivered orders (table orders_econ).
-- =====================================================================

-- @Q1: Delivered orders after cleaning (all 16 weeks)
SELECT COUNT(*) AS delivered_orders
FROM orders_econ;

-- @Q2: Net GMV (GMV minus refunds) by city since launch, ranked
SELECT
    RANK() OVER (ORDER BY SUM(gmv - refund_amount) DESC) AS rank,
    city,
    ROUND(SUM(gmv), 2)                 AS gmv,
    ROUND(SUM(refund_amount), 2)       AS refunds,
    ROUND(SUM(gmv - refund_amount), 2) AS net_gmv
FROM orders_econ
WHERE since_launch
GROUP BY city
ORDER BY rank;

-- @Q3: Share of orders since launch that are night orders (%)
SELECT
    COUNT(*) FILTER (WHERE is_night)                              AS night_orders,
    COUNT(*)                                                      AS all_orders,
    ROUND(100.0 * COUNT(*) FILTER (WHERE is_night) / COUNT(*), 2) AS night_share_pct
FROM orders_econ
WHERE since_launch;

-- @Q4: Average order value (GMV) of night and day orders since launch
SELECT
    CASE WHEN is_night THEN 'night' ELSE 'day' END AS period,
    COUNT(*)                                       AS orders,
    ROUND(AVG(gmv), 2)                             AS aov_gmv
FROM orders_econ
WHERE since_launch
GROUP BY 1
ORDER BY 1 DESC;

-- @Q5: On-time % (delivered within promised minutes), night vs day, since launch
SELECT
    CASE WHEN is_night THEN 'night' ELSE 'day' END AS period,
    COUNT(*)                                       AS orders,
    ROUND(100.0 * AVG(CASE WHEN on_time THEN 1 ELSE 0 END), 2) AS on_time_pct
FROM orders_econ
WHERE since_launch
GROUP BY 1
ORDER BY 1 DESC;

-- @Q6: Contribution margin per order, night vs day, since launch (incl. store-nights with no orders)
SELECT
    CASE WHEN is_night THEN 'night' ELSE 'day' END             AS period,
    COUNT(*)                                                   AS orders,
    ROUND(AVG(net_revenue), 2)                                 AS net_revenue_per_order,
    ROUND(AVG(rider_cost), 2)                                  AS rider_cost_per_order,
    ROUND(AVG(packaging_cost), 2)                              AS packaging_per_order,
    ROUND(CASE WHEN is_night THEN (SELECT SUM(store_cost) FROM store_nights) ELSE 0 END / COUNT(*), 2)
                                                               AS store_cost_per_order,
    ROUND((SUM(cm_before_store)
           - CASE WHEN is_night THEN (SELECT SUM(store_cost) FROM store_nights) ELSE 0 END)
          / COUNT(*), 2)                                       AS cm_per_order
FROM orders_econ
WHERE since_launch
GROUP BY is_night
ORDER BY 1 DESC;

-- @Q7: City with the most negative contribution margin per night order
WITH city_store_cost AS (
    SELECT city, SUM(store_cost) AS store_cost FROM store_nights GROUP BY city
)
SELECT
    o.city,
    COUNT(*)                                                     AS night_orders,
    ROUND((SUM(o.cm_before_store) - MAX(c.store_cost)) / COUNT(*), 2) AS cm_per_night_order
FROM orders_econ o
JOIN city_store_cost c USING (city)
WHERE o.since_launch AND o.is_night
GROUP BY o.city
ORDER BY cm_per_night_order ASC;

-- @Q8: Night repeat rate: of customers with a night order since launch, % with 2 or more
WITH per_customer AS (
    SELECT customer_id, COUNT(*) AS night_orders
    FROM orders_econ
    WHERE since_launch AND is_night
    GROUP BY customer_id
)
SELECT
    COUNT(*)                                                         AS night_customers,
    COUNT(*) FILTER (WHERE night_orders >= 2)                        AS repeat_customers,
    ROUND(100.0 * COUNT(*) FILTER (WHERE night_orders >= 2) / COUNT(*), 2) AS night_repeat_rate_pct
FROM per_customer;

-- @Q9: Refund rate (refunded GMV as % of GMV), night vs day, since launch
SELECT
    CASE WHEN is_night THEN 'night' ELSE 'day' END          AS period,
    ROUND(SUM(gmv), 2)                                      AS gmv,
    ROUND(SUM(refund_amount), 2)                            AS refunded_gmv,
    ROUND(100.0 * SUM(refund_amount) / SUM(gmv), 2)         AS refund_rate_pct
FROM orders_econ
WHERE since_launch
GROUP BY 1
ORDER BY 1 DESC;

-- @Q10: Duplicate order rows removed
SELECT
    (SELECT COUNT(*) FROM orders_typed) - (SELECT COUNT(*) FROM orders_dedup) AS duplicate_rows_removed;

-- @Q11: Raw rows with timestamps in UTC
SELECT COUNT(*) AS raw_rows_in_utc
FROM raw_orders
WHERE created_at LIKE '%Z';

-- @Q12: Experiment: night orders per assigned user since launch, by group, and % lift
WITH assigned AS (
    SELECT experiment_group, COUNT(*) AS assigned_users
    FROM read_csv('data/raw/experiment_assignment.csv')
    GROUP BY 1
),
night AS (
    SELECT experiment_group, COUNT(*) AS night_orders
    FROM orders_econ
    WHERE since_launch AND is_night
    GROUP BY 1
),
g AS (
    SELECT a.experiment_group, a.assigned_users, n.night_orders,
           n.night_orders / a.assigned_users AS per_user
    FROM assigned a JOIN night n USING (experiment_group)
)
SELECT
    experiment_group,
    assigned_users,
    night_orders,
    ROUND(per_user, 4) AS night_orders_per_user,
    ROUND(100.0 * (per_user / (SELECT per_user FROM g WHERE experiment_group = 'control') - 1), 2)
                       AS lift_vs_control_pct
FROM g
ORDER BY experiment_group DESC;
