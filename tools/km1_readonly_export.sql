-- Run only through an explicitly authorized READ ONLY transaction/connection.
-- No PK5, timestamps of price acquisition, model tables, DDL or archive writes.
WITH scope(delivery_date) AS (
 VALUES
 (DATE '2026-11-05'),(DATE '2026-11-06'),(DATE '2026-11-07'),
 (DATE '2026-11-08'),(DATE '2026-11-09'),(DATE '2026-11-10'),
 (DATE '2026-11-11'),(DATE '2026-11-12'),(DATE '2026-11-13'),
 (DATE '2026-11-14'),(DATE '2026-11-15'),(DATE '2026-11-16'),
 (DATE '2026-11-17'),(DATE '2026-11-18'),(DATE '2026-11-19'),
 (DATE '2026-11-23'),(DATE '2026-11-29'),(DATE '2026-11-30')
), archive_rows AS (
 SELECT a.delivery_date::text AS delivery_date, a.hour,
        a.price_pln_mwh::text AS price_pln_mwh
 FROM actual.tge_fix1 a
 JOIN scope s ON s.delivery_date=a.delivery_date
 ORDER BY a.delivery_date,a.hour
 LIMIT 451 -- Above the permitted 18*25 rows: excess input fails validation.
)
SELECT jsonb_build_object(
 'format','km1-legacy-price-export-v1',
 'table','actual.tge_fix1',
 'scope_dates',(SELECT jsonb_agg(delivery_date::text ORDER BY delivery_date) FROM scope),
 'exported_at_utc',to_char(CURRENT_TIMESTAMP AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
 'table_present',true,
 'rows',COALESCE((SELECT jsonb_agg(to_jsonb(a) ORDER BY delivery_date,hour) FROM archive_rows a),'[]'::jsonb)
)
WHERE current_setting('transaction_read_only')='on'
  AND NOT EXISTS (
   SELECT 1 FROM information_schema.columns
   WHERE table_schema='actual' AND table_name='tge_fix1'
     AND column_name IN ('period_start_utc','delivery_start_utc')
  );
