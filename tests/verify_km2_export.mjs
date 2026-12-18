import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { PGlite } from "@electric-sql/pglite";

const db = new PGlite();
try {
    await db.exec(`
        CREATE SCHEMA raw; CREATE SCHEMA model; CREATE SCHEMA actual;
        CREATE TABLE raw.snapshots (
            id bigint PRIMARY KEY, business_date date, payload jsonb, payload_hash text,
            created_at timestamptz, retrieved_at_utc timestamptz
        );
        CREATE TABLE model.forecasts (
            id bigint PRIMARY KEY, business_date date, snapshot_id bigint,
            prices jsonb, created_at timestamptz, status text, model_version text
        );
        CREATE TABLE actual.tge_fix1 (
            delivery_date date, hour smallint, price_pln_mwh numeric,
            first_seen_at_utc timestamptz, retrieved_at_utc timestamptz, raw_hash text
        );
        INSERT INTO raw.snapshots VALUES
            (1, '2026-12-19', '{"pk5l-wp":[{"period":"00-01","publication_ts_utc":"2026-12-18T06:00:00Z","fcst_gen_unit_stor_prov":1234,"grid_demand_fcst":20000,"fcst_wi_tot_gen":3100,"fcst_pv_tot_gen":0,"gen_surplus_avail_tso_above":-50}]}'::jsonb, 'original', now(), now()),
            (2, '2026-12-19', '{"pk5l-wp":[]}'::jsonb, 'newer', now(), now()),
            (3, '2026-12-17', '{"pk5l-wp":{}}'::jsonb, 'wrong-day', now(), now());
        INSERT INTO model.forecasts VALUES
            (11, '2026-12-19', 1, '[]', now(), 'FROZEN', 'jwcd-linear-hourly-90d-v1-20261006'),
            (12, '2026-12-19', 2, '[]', now(), 'DRAFT', 'jwcd-linear-hourly-90d-v1-20261006'),
            (13, '2026-12-18', 3, '[]', now(), 'FROZEN', 'jwcd-linear-hourly-90d-v1-20261006'),
            (14, '2026-12-18', 99, '[]', now(), 'FROZEN', 'jwcd-linear-hourly-90d-v1-20261006'),
            (15, '2026-12-17', 3, '[]', now(), 'FROZEN', 'jwcd-linear-hourly-90d-v1-20261006'),
            (16, '2026-12-20', 99, '[]', now(), 'FROZEN', 'jwcd-linear-hourly-90d-v1-20261006');
        INSERT INTO actual.tge_fix1 VALUES
            ('2026-12-19', 2, 20, now(), now(), 'v2'),
            ('2026-12-19', 1, -1.25, now(), now(), 'v1');
    `);
    const sql = await readFile(process.argv[2], "utf8");
    await db.exec("BEGIN READ ONLY");
    const { rows } = await db.query(sql);
    assert.equal(rows.length, 31);
    assert.deepEqual(rows[0].frozen_candidates, []);
    const [malformed,mismatched,latest] = rows.slice(-3);
    assert.equal(malformed.frozen_candidates[0].pk5_rows, null);
    assert.deepEqual(mismatched.frozen_candidates.map(f => f.forecast_id), [13,14]);
    assert.ok(mismatched.frozen_candidates.every(f => f.snapshot_archive_id === null));
    assert.deepEqual(latest.frozen_candidates.map(f => f.snapshot_archive_id), [1]);
    assert.equal(latest.frozen_candidates[0].pk5_rows[0].publication_ts_utc, "2026-12-18T06:00:00Z");
    const optional = latest.frozen_candidates[0].pk5_rows[0];
    assert.deepEqual([optional.grid_demand_fcst, optional.fcst_wi_tot_gen,
        optional.fcst_pv_tot_gen, optional.req_pow_res, optional.gen_surplus_avail_tso_above],
        [20000,3100,0,null,-50]);
    assert.deepEqual(latest.actual_candidate_rows.map(r => [r.hour,r.price_pln_mwh,r.raw_hash_recorded]), [[1,-1.25,"v1"],[2,20,"v2"]]);
    await db.exec("ROLLBACK");
    console.log("KM2 read-only query: 31 days, exact join, duplicates/gaps, UTC field and price order verified");
} finally {
    await db.close();
}
