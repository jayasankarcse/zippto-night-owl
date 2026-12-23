-- =====================================================================
-- 02_economics.sql : unit economics per order (requirement M2)
--
-- Margin build-up (from cost_sheet.json):
--   GMV
--   - discount                          = GMV after discounts
--   x 22% gross margin on goods         = goods margin
--   + delivery fee                      = NET REVENUE
--   - rider cost (by IST hour)
--   - packaging (Rs 7 per order)
--   = contribution before store cost
--   - night store cost (Rs 2,300 per night-enabled store per night since
--     launch, spread over that store-night's orders)
--   = CONTRIBUTION MARGIN
-- =====================================================================

CREATE OR REPLACE TABLE cost_params AS
SELECT * FROM read_json_auto('data/raw/cost_sheet.json');

CREATE OR REPLACE TABLE rider_cost_by_hour AS
SELECT hour, rider_cost_per_order FROM read_csv('data/raw/cost_rider_by_hour.csv');

CREATE OR REPLACE TABLE stores AS
SELECT * FROM read_csv('data/raw/stores.csv');

-- ---------------------------------------------------------------------
-- Store-night spine: every night-enabled store x every night from launch
-- (28 Sep) to the last night in the data. It starts from the calendar,
-- not from the orders, so a store-night with zero orders still carries its
-- Rs 2,300 cost.
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE store_nights AS
WITH nights AS (
    SELECT CAST(d AS DATE) AS night_date
    FROM range(TIMESTAMP '2026-09-28',
               (SELECT max(order_date) FROM orders_clean) + INTERVAL 1 DAY,
               INTERVAL 1 DAY) AS t(d)
),
night_orders AS (
    SELECT store_id, order_date AS night_date, COUNT(*) AS night_orders
    FROM orders_clean
    WHERE is_night AND since_launch
    GROUP BY ALL
)
SELECT
    s.store_id,
    s.city,
    n.night_date,
    CAST(floor(date_diff('day', DATE '2026-08-03', n.night_date) / 7) AS INTEGER) + 1 AS week_no,
    COALESCE(o.night_orders, 0)                       AS night_orders,
    (SELECT night_store_cost_per_store_per_night_inr FROM cost_params) AS store_cost
FROM stores s
CROSS JOIN nights n
LEFT JOIN night_orders o ON o.store_id = s.store_id AND o.night_date = n.night_date
WHERE s.night_enabled;

-- ---------------------------------------------------------------------
-- One row per delivered order with every margin line.
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE orders_econ AS
SELECT
    o.*,
    o.gmv - o.discount                                            AS gmv_after_discount,
    p.gross_margin_on_goods * (o.gmv - o.discount)                AS goods_margin,
    p.gross_margin_on_goods * (o.gmv - o.discount) + o.delivery_fee AS net_revenue,
    rc.rider_cost_per_order                                       AS rider_cost,
    p.packaging_cost_per_order                                    AS packaging_cost,
    -- each order carries an equal share of its store-night's fixed cost
    CASE WHEN o.is_night AND o.since_launch AND sn.night_orders > 0
         THEN sn.store_cost / sn.night_orders ELSE 0 END          AS store_cost_alloc
FROM orders_clean o
CROSS JOIN cost_params p
JOIN rider_cost_by_hour rc ON rc.hour = o.order_hour
LEFT JOIN store_nights sn
       ON sn.store_id = o.store_id AND sn.night_date = o.order_date AND o.is_night;

ALTER TABLE orders_econ ADD COLUMN cm_before_store DOUBLE;
UPDATE orders_econ SET cm_before_store = net_revenue - rider_cost - packaging_cost;
ALTER TABLE orders_econ ADD COLUMN contribution_margin DOUBLE;
UPDATE orders_econ SET contribution_margin = cm_before_store - store_cost_alloc;

-- Store-night cost that no order absorbed (store-nights with zero orders).
-- Margin totals add this back so nothing is lost.
CREATE OR REPLACE TABLE store_cost_unallocated AS
SELECT city, week_no, night_date, store_id, store_cost
FROM store_nights
WHERE night_orders = 0;

-- ---------------------------------------------------------------------
-- M2 output 1: margin waterfall by hour band (since launch)
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE m2_by_hour_band AS
SELECT
    hour_band,
    COUNT(*)                                   AS orders,
    ROUND(AVG(gmv), 2)                         AS gmv_per_order,
    ROUND(AVG(discount), 2)                    AS discount_per_order,
    ROUND(AVG(goods_margin), 2)                AS goods_margin_per_order,
    ROUND(AVG(delivery_fee), 2)                AS delivery_fee_per_order,
    ROUND(AVG(net_revenue), 2)                 AS net_revenue_per_order,
    ROUND(AVG(rider_cost), 2)                  AS rider_cost_per_order,
    ROUND(AVG(packaging_cost), 2)              AS packaging_per_order,
    ROUND(AVG(cm_before_store), 2)             AS cm_before_store_per_order,
    ROUND((SUM(store_cost_alloc)
           + CASE WHEN hour_band LIKE '1 Night%' THEN (SELECT COALESCE(SUM(store_cost),0) FROM store_cost_unallocated) ELSE 0 END)
          / COUNT(*), 2)                       AS store_cost_per_order,
    ROUND((SUM(contribution_margin)
           - CASE WHEN hour_band LIKE '1 Night%' THEN (SELECT COALESCE(SUM(store_cost),0) FROM store_cost_unallocated) ELSE 0 END)
          / COUNT(*), 2)                       AS cm_per_order,
    ROUND(SUM(contribution_margin)
           - CASE WHEN hour_band LIKE '1 Night%' THEN (SELECT COALESCE(SUM(store_cost),0) FROM store_cost_unallocated) ELSE 0 END, 0)
                                               AS cm_total
FROM orders_econ
WHERE since_launch
GROUP BY hour_band
ORDER BY hour_band;

-- ---------------------------------------------------------------------
-- M2 output 2: margin per order by city x night/day (since launch)
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE m2_by_city AS
WITH unalloc AS (SELECT city, SUM(store_cost) AS c FROM store_cost_unallocated GROUP BY 1)
SELECT
    o.city,
    CASE WHEN o.is_night THEN 'night' ELSE 'day' END AS period,
    COUNT(*)                                          AS orders,
    ROUND(AVG(o.gmv), 2)                              AS gmv_per_order,
    ROUND(AVG(o.net_revenue), 2)                      AS net_revenue_per_order,
    ROUND(AVG(o.rider_cost + o.packaging_cost), 2)    AS rider_pack_per_order,
    ROUND((SUM(o.store_cost_alloc) + CASE WHEN o.is_night THEN COALESCE(MAX(u.c),0) ELSE 0 END) / COUNT(*), 2)
                                                      AS store_cost_per_order,
    ROUND((SUM(o.contribution_margin) - CASE WHEN o.is_night THEN COALESCE(MAX(u.c),0) ELSE 0 END) / COUNT(*), 2)
                                                      AS cm_per_order
FROM orders_econ o
LEFT JOIN unalloc u ON u.city = o.city
WHERE o.since_launch
GROUP BY o.city, o.is_night
ORDER BY period, cm_per_order;

-- ---------------------------------------------------------------------
-- Sensitivity: the brief's margin definition ignores refunds. Two bounds:
--   margin_lost  : a refund reverses the 22% goods margin on the refunded value
--   full_loss    : the refunded value is lost outright (goods not recovered)
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE m2_refund_sensitivity AS
SELECT
    CASE WHEN is_night THEN 'night' ELSE 'day' END AS period,
    ROUND((SUM(cm_before_store) - CASE WHEN is_night THEN (SELECT SUM(store_cost) FROM store_nights) ELSE 0 END)
          / COUNT(*), 2)                                                        AS cm_per_order_brief,
    ROUND(SUM(refund_amount) / COUNT(*), 2)                                     AS refund_per_order,
    ROUND((SUM(cm_before_store - (SELECT gross_margin_on_goods FROM cost_params) * refund_amount)
           - CASE WHEN is_night THEN (SELECT SUM(store_cost) FROM store_nights) ELSE 0 END) / COUNT(*), 2)
                                                                                AS cm_per_order_margin_lost,
    ROUND((SUM(cm_before_store - refund_amount)
           - CASE WHEN is_night THEN (SELECT SUM(store_cost) FROM store_nights) ELSE 0 END) / COUNT(*), 2)
                                                                                AS cm_per_order_full_loss
FROM orders_econ
WHERE since_launch
GROUP BY is_night
ORDER BY 1 DESC;
