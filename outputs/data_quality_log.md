| issue | rows_affected | fix | rows_before | rows_after |
|---|---|---|---|---|
| City spellings (13 raw values for 4 cities: 'Bombay', 'BLR', 'Gurgaon', 'hyderabad ' ...) | 102,359 | lower + trim, then map through city_map to 4 canonical names | 340,249 | 340,249 |
| UTC and IST timestamps mixed (legacy_pos writes UTC with 'Z'; app writes IST) | 102,224 | UTC rows + 5h30m; all times in IST before any night/day split | 340,249 | 340,249 |
| Delivered orders that would flip night/day if UTC were left unfixed (why it matters) | 15,779 | (impact check, fixed by the UTC row above) |  |  |
| Duplicate order rows (same order_id twice; exact copies or app + legacy_pos copies) | 3,702 | keep 1 row per order_id, prefer the app copy | 340,249 | 336,547 |
| Test orders (is_test=True, customer C_TEST_QA, ids 'T...', GMV Rs 1) | 900 | drop; all four signals agree | 336,547 | 335,647 |
| Refunds stored as separate negative rows (status REFUNDED, id '<order>-R') | 10,005 | sum per original order -> refund_amount column; use the ORIGINAL order time | 335,647 |  |
| Refunds whose own timestamp falls in a different night/day or launch bucket | 4,310 | attribute by original order (refund_amount sits on the order row) |  |  |
| Cancelled orders (no delivery, no revenue) | 8,661 | excluded from delivered-order analysis | 335,647 | 316,981 |