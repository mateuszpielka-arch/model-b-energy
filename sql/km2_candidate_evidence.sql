-- KM2 evidence intake, read-only. Returns candidates, NOT certified input.
-- Window: 30 calendar training days plus delivery 2026-12-19.
-- Change both dates together for a different pilot target.
WITH bounds AS (
    SELECT DATE '2026-11-19' AS lo, DATE '2026-12-19' AS hi
), days AS (
    SELECT b.lo + g.n AS delivery_day
    FROM bounds b
    CROSS JOIN LATERAL generate_series(0, b.hi - b.lo) AS g(n)
), linked AS (
    SELECT f.business_date,
           jsonb_agg(jsonb_build_object(
               'forecast_id', f.id,
               'forecast_snapshot_id', f.snapshot_id,
               'forecast_txn_started_at', f.created_at,
               'forecast_prices', f.prices,
               'snapshot_archive_id', s.id,
               'snapshot_payload_hash_recorded', s.payload_hash,
               'snapshot_txn_started_at', s.created_at,
               'snapshot_retrieval_started_at', s.retrieved_at_utc,
               'pk5_rows', pk.rows
           ) ORDER BY f.id) AS candidates
    FROM model.forecasts f
    JOIN bounds b ON f.business_date BETWEEN b.lo AND b.hi
    LEFT JOIN raw.snapshots s ON s.id = f.snapshot_id AND s.business_date = f.business_date
    LEFT JOIN LATERAL (
        SELECT jsonb_agg(jsonb_build_object(
            'period', p.row->'period',
            'plan_dtime', p.row->'plan_dtime',
            'plan_dtime_utc', p.row->'plan_dtime_utc',
            'publication_ts_utc', p.row->'publication_ts_utc',
            'jwcd_mw', p.row->'fcst_gen_unit_stor_prov',
            'grid_demand_fcst', p.row->'grid_demand_fcst',
            'fcst_wi_tot_gen', p.row->'fcst_wi_tot_gen',
            'fcst_pv_tot_gen', p.row->'fcst_pv_tot_gen',
            'req_pow_res', p.row->'req_pow_res',
            'gen_surplus_avail_tso_above', p.row->'gen_surplus_avail_tso_above'
        ) ORDER BY p.ord) AS rows
        FROM jsonb_array_elements(
            CASE WHEN jsonb_typeof(s.payload->'pk5l-wp') = 'array'
                 THEN s.payload->'pk5l-wp' ELSE '[]'::jsonb END
        ) WITH ORDINALITY AS p(row, ord)
    ) pk ON true
    WHERE f.status = 'FROZEN'
      AND f.model_version = 'jwcd-linear-hourly-90d-v1-20261006'
    GROUP BY f.business_date
), outcomes AS (
    SELECT a.delivery_date,
           jsonb_agg(jsonb_build_object(
               'hour', a.hour,
               'price_pln_mwh', a.price_pln_mwh,
               'first_seen_at', a.first_seen_at_utc,
               'retrieved_at', a.retrieved_at_utc,
               'raw_hash_recorded', a.raw_hash
           ) ORDER BY a.hour) AS rows
    FROM actual.tge_fix1 a
    JOIN bounds b ON a.delivery_date BETWEEN b.lo AND b.hi
    GROUP BY a.delivery_date
)
SELECT d.delivery_day,
       COALESCE(l.candidates, '[]'::jsonb) AS frozen_candidates,
       COALESCE(o.rows, '[]'::jsonb) AS actual_candidate_rows
FROM days d
LEFT JOIN linked l ON l.business_date = d.delivery_day
LEFT JOIN outcomes o ON o.delivery_date = d.delivery_day
ORDER BY d.delivery_day;
