-- =====================================================================
-- 01_clean.sql : raw orders -> cleaned, delivered, IST-stamped orders
-- Engine: DuckDB. Run via src/pipeline.py (it runs every file in sql/ in order).
-- Every stage is its own table so src/pipeline.py can log row counts
-- before and after each fix (data quality log, requirement M1).
-- =====================================================================

-- ---------------------------------------------------------------------
-- Stage 0. Load raw orders exactly as delivered (all text, nothing fixed)
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE raw_orders AS
SELECT * FROM read_csv('data/raw/orders.csv', all_varchar = true, header = true);

-- ---------------------------------------------------------------------
-- Stage 1. City spellings. 13 raw spellings -> 4 cities.
-- A small mapping table keeps the fix explicit and reviewable.
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE city_map (city_key VARCHAR, city VARCHAR);
INSERT INTO city_map VALUES
  ('bengaluru','Bengaluru'), ('bangalore','Bengaluru'), ('blr','Bengaluru'),
  ('mumbai','Mumbai'),       ('bombay','Mumbai'),
  ('gurugram','Gurugram'),   ('gurgaon','Gurugram'),
  ('hyderabad','Hyderabad'), ('hyd','Hyderabad');

-- ---------------------------------------------------------------------
-- Stage 2. Types + timezone.
-- legacy_pos writes ISO UTC ('2026-08-24T13:17:47Z'); the app writes IST
-- with no zone ('2026-11-10 18:02:19'). IST = UTC + 5h30m.
-- Without this fix a 00:30 IST order from legacy_pos reads as 19:00 the
-- previous day, so the midnight-to-4 AM "night" window would be wrong.
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE orders_typed AS
SELECT
    r.order_id,
    r.customer_id,
    r.store_id,
    r.rider_id,
    r.city                                   AS city_raw,
    m.city                                   AS city,
    r.source_system,
    r.created_at                             AS created_at_raw,
    r.created_at LIKE '%Z'                   AS is_utc_raw,
    CASE WHEN r.created_at LIKE '%Z'
         THEN strptime(r.created_at, '%Y-%m-%dT%H:%M:%SZ') + INTERVAL 330 MINUTE
         ELSE strptime(r.created_at, '%Y-%m-%d %H:%M:%S')
    END                                      AS created_at_ist,
    r.status,
    CAST(r.gmv AS DOUBLE)                    AS gmv,
    CAST(r.discount AS DOUBLE)               AS discount,
    CAST(r.delivery_fee AS DOUBLE)           AS delivery_fee,
    r.promo_code,
    CAST(r.promised_minutes AS INTEGER)      AS promised_minutes,
    CAST(r.delivered_minutes AS DOUBLE)      AS delivered_minutes,
    r.is_test = 'True'                       AS is_test
FROM raw_orders r
LEFT JOIN city_map m ON m.city_key = lower(trim(r.city));

-- ---------------------------------------------------------------------
-- Stage 3. Duplicates. 3,702 order_ids appear twice. Some pairs are
-- identical; others are the same order logged by both systems (one UTC,
-- one IST, sometimes with a different city spelling). After stage 2 both
-- copies have the same IST timestamp and amounts, so we keep one row per
-- order_id, preferring the app copy (natively IST).
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE orders_dedup AS
SELECT *
FROM orders_typed
QUALIFY row_number() OVER (
          PARTITION BY order_id
          ORDER BY (source_system = 'app') DESC, created_at_raw) = 1;

-- ---------------------------------------------------------------------
-- Stage 4. Test orders. All 917 test rows have is_test = True, customer
-- C_TEST_QA, an order_id starting with 'T' and GMV = 1.0. The pipeline
-- checks that these four signals agree.
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE orders_no_test AS
SELECT * FROM orders_dedup
WHERE NOT is_test
  AND customer_id <> 'C_TEST_QA'
  AND order_id NOT LIKE 'T%';

-- ---------------------------------------------------------------------
-- Stage 5. Refunds. Refunds are separate rows: status REFUNDED, negative
-- GMV, order_id = '<original id>-R'. Each refund row has its own
-- timestamp (when the refund happened), so we roll refunds up to the
-- ORIGINAL order and use the original order's time for night/day and
-- since-launch. Otherwise 4,364 refunds would land in the wrong bucket.
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE refunds AS
SELECT
    replace(order_id, '-R', '') AS order_id,
    SUM(-gmv)                   AS refund_amount,   -- stored as a positive amount
    COUNT(*)                    AS refund_rows,
    MIN(created_at_ist)         AS refunded_at_ist
FROM orders_no_test
WHERE status = 'REFUNDED'
GROUP BY 1;

-- ---------------------------------------------------------------------
-- Stage 6. The clean fact table: one row per DELIVERED order.
-- Cancelled orders are dropped. Refund rows are not orders: they become
-- the refund_amount column of their original order.
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE orders_clean AS
SELECT
    o.order_id,
    o.customer_id,
    o.store_id,
    o.rider_id,
    o.city,
    o.source_system,
    o.created_at_ist,
    CAST(o.created_at_ist AS DATE)                          AS order_date,
    hour(o.created_at_ist)                                  AS order_hour,
    hour(o.created_at_ist) < 4                              AS is_night,
    o.created_at_ist >= TIMESTAMP '2026-09-28 00:00:00'     AS since_launch,
    -- week 1 starts Monday 3 Aug 2026; launch is week 9
    CAST(floor(date_diff('day', DATE '2026-08-03', CAST(o.created_at_ist AS DATE)) / 7) AS INTEGER) + 1
                                                            AS week_no,
    CASE WHEN hour(o.created_at_ist) < 4  THEN '1 Night 00-04'
         WHEN hour(o.created_at_ist) < 12 THEN '2 Morning 06-12'
         WHEN hour(o.created_at_ist) < 17 THEN '3 Afternoon 12-17'
         WHEN hour(o.created_at_ist) < 22 THEN '4 Evening 17-22'
         ELSE '5 Late 22-24' END                            AS hour_band,
    o.gmv,
    o.discount,
    o.delivery_fee,
    o.promo_code,
    o.promised_minutes,
    o.delivered_minutes,
    o.delivered_minutes <= o.promised_minutes               AS on_time,
    COALESCE(r.refund_amount, 0)                            AS refund_amount,
    r.order_id IS NOT NULL                                  AS is_refunded,
    e.experiment_group
FROM orders_no_test o
LEFT JOIN refunds r USING (order_id)
LEFT JOIN read_csv('data/raw/experiment_assignment.csv') e USING (customer_id)
WHERE o.status = 'DELIVERED';
