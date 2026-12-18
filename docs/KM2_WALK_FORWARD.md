# KM2: Fix1 walk-forward (SHADOW)

This is runnable offline evaluation scaffolding, not a production deployment or
a market-data backtest result. The current `forecast.py` and FROZEN records are
unchanged. `forecast.py` currently uses a static coefficient table and selects
`raw.snapshots` by latest retrieval, not by an explicit simulation cutoff.

## Reproduce

```sh
python -m unittest discover -s tests -p test_shadow_km2.py -v
python shadow_km2.py asof_panel.json --cutoff 09:50 --windows 30 --same-frozen-input > km2_report.json
```

The standard-day runner re-fits hourly JWCD OLS inside rolling **calendar**
30/60/90-day windows for every evaluation day. Default training coverage is
80% per window. It reports folds, skips, snapshot IDs, training dates and
neighbor dates, and MAE/RMSE/bias by hour and pooled in PLN/MWh. Compare against
stored FROZEN forecasts on `matched_frozen_metrics`; `--require-frozen` makes
this intersection the only reported sample. Do not rank methods on different
dates. Keep negative prices. A DST date is reported as excluded until canonical
UTC mappings for both sources are verified.

## Export and available-as-of rules

1. Read historical candidates with an explicitly read-only PostgreSQL session.
   Pull `raw.snapshots(id,business_date,retrieved_at_utc,payload,payload_hash)`
   for the bounded date range and match stored FROZEN `model.forecasts` through
   `snapshot_id`. Keep source publication and availability independent.
2. Normalize each exact PK5 version: authoritative PSE publication timestamp
   in UTC, immutable snapshot ID, verified time by which the complete response
   was available, and 24 ordered JWCD values. Do not use the collector's
   request-start `retrieved_at_utc` by itself as proof of availability. An
   immutable original FROZEN referencing that exact snapshot is evidence it
   was available by issuance, provided the issuance time is verified. For
   newly captured versions, store response completion and committed archive
   time explicitly. Do not invent a timestamp for old rows with no evidence.
3. Map source periods by verified UTC start; preserve original labels. For each
   delivery day, use the earlier of the declared D-1 Warsaw cutoff (default
   09:50; test 09:00 separately) and the original issuance if replaying FROZEN.
   Use the latest whole admissible version, not a blend of later revisions.
   Require `published_at <= available_at <= origin`. Do not use realized
   weather, realized load, a later PSE revision, or the same auction result.
4. Training labels are older delivery days whose exact Fix1 outcome version
   was independently available by the training origin. A corrected price can
   be used earlier only with evidence the exact publication already existed.
   Otherwise use its proven availability/revision time. Candidate forecasts may
   only be compared to certified actuals, not an uncertain snapshot. The
   first exporter version should accept one certified label version per day
   or skip the day; a subsequent revision-aware label store can select by
   availability within each fold. Never substitute a downloaded-today snapshot
   for an unobserved before-cutoff version.

Normalized JSON input is a list of objects with the keys in the CLI docstring.
Vectors contain numeric PLN/MWh or MW in H01–H24 order, not source strings.
Use `origin_at` for the verified original issuance and provide `frozen_prices`
only with the immutable vector recorded at that issuance. No database URL is
accepted by the replay runner.

## Features and model sequence

- Keep FROZEN static JWCD 90D as the incumbent. Step 1: rolling hourly OLS with
  JWCD, plus the analog and fixed-weight ensemble in this patch.
- Step 2: calendar features (hour, weekday/holiday), JWCD level and ramp,
  published forecast ZAPO (demand), wind/PV production and available reserve.
  Prefer forecast residual demand = ZAPO minus wind and PV in a challenger;
  do not include it with all three components in ordinary least squares.
  Check collinearity with JWCD, and add features by blocks. Compare a pooled
  linear model with hour effects first; test gradient boosting only after the
  validated sample is large enough, without putting Ridge in production.
  No feature is considered available just because the field exists today.
- Add a separate feature-export dictionary by source and version: exact field,
  unit, UTC interval, publication and verified availability. Start with windows
  and JWCD, then test each new feature block on the same matched folds before
  attributing gains. Route missing features to a documented JWCD-only fallback,
  never to revised data or zeros standing for missing weather.
- Analogs: compare the full JWCD curve by level and ramps, prefer the same
  weekday/weekend group when enough candidates exist, and take hourly median
  of the five nearest available earlier days. After that test holiday filtering
  and residual-demand curves with training-only scaling.
- Ensemble now: 70% rolling 90D OLS + 30% analog; this is a fixed diagnostic
  weight, not a claim of optimality. Tune weights only on earlier validation
  folds, then freeze before a later holdout. Compare pooled/hourly MAE and
  RMSE, bias and peak segments H11–H16 and H18–H22 on the same dates; look at
  the biggest price days separately without tuning on those test outcomes.
- Once the offline comparison is credible, run SHADOW separately in Railway
  using append-only forecast and score storage keyed by delivery UTC, run,
  model/artifact version, immutable source/actual versions. Retrain before
  issuance on the latest eligible window or revert to last approved artifact.
  Score after Fix1 is complete. Do not overwrite or replace `model.forecasts`
  or existing production scores during SHADOW.

Reference: [official PSE API field map](https://api.raporty.pse.pl/EndpointsMap.pdf).

## First strict pilot: same FROZEN input

`--same-frozen-input` requires the exact stored FROZEN row ID, its linked
snapshot ID and snapshot payload hash. Set `frozen_forecast_id`,
`frozen_snapshot_id`, `frozen_snapshot_hash`, `origin_at`, and `frozen_prices`
from verified sources. Also export `payload_hash` for each candidate snapshot.
The runner skips a mismatch rather than substituting a newer snapshot.
This applies to every training day too, even when its historical forecast
vector is not exported. See the strict evidence contract below.
A separate latest-before-origin run is exploratory and not a certified
same-input result.
On replay, the deployed forecast can return an existing FROZEN ID but log the
fresh candidate, so do not equate any single logged ID with a DB read-back.

For the 10–12 December deliveries, screen 10 November–12 December first.
The metadata-only SQL below is for a verified **read-only** connection, not
an instruction for the user to run it. Confirm the live schema before use.

```sql
SELECT s.business_date, s.id, s.payload_hash, s.retrieved_at_utc, s.created_at,
       f.id AS forecast_id, f.created_at AS frozen_txn_start, f.publication_ts
FROM raw.snapshots s
LEFT JOIN model.forecasts f ON f.snapshot_id = s.id
  AND f.business_date = s.business_date AND f.status = 'FROZEN'
  AND f.model_version = 'jwcd-linear-hourly-90d-v1-20261006'
WHERE s.business_date BETWEEN DATE '2026-11-10' AND DATE '2026-12-12'
ORDER BY s.business_date, s.created_at, s.id, f.id;
```

If the deployed collector and live DDL confirm that the insert transaction
begins after the entire response, `s.created_at` is an upper bound on response
availability, not proof of commit. Never date a V5-corrected value using the
original archived row's first-seen timestamp unless its exact earlier price
is separately evidenced. Score identity includes actual-price version;
identical replays are the same identity, corrections are a different identity.
Do not enable the dormant production scorer as part of this test.

## Peak timing on matched folds

Every fold now records the actual and forecast peak hour, signed lag
(forecast minus actual), a within-one-hour flag, and the signed price
error at the **actual** peak. Exact ties use the earliest hour and are
flagged. Per-model summaries include the median lag, hit rate (0–1),
MAE and bias at the actual peak, and number of days with any peak tie.
Use the matched FROZEN slice to compare methods. None of these diagnostics
changes the forecasts or tunes weights on evaluation dates.

## Three-hour high-price block

In addition to single-hour peaks, evaluate all 22 non-wrapping rolling
three-hour means in each 24-hour day. Select the highest **forecast** mean,
earlier on exact ties. The realized-value shortfall is the highest **actual**
block mean minus the actual mean of the model-selected block (PLN/MWh).
Also keep signed forecast error in the actual best block and lag between
selected starts. The shortfall measures selection rather than price bias or
trading profit. It is reported on the same matched folds without tuning.

## Strict training evidence contract

Every same-input row requires the original row ID, linked snapshot ID and
hash, and verified issuance time even when it omits `frozen_prices`. Its
matched snapshot needs `availability_evidence_id` and the actual needs both
`version` and `version_evidence_id`: stable references into the exporter's audit
record for the completed input and exact outcome. The exporter must verify
these references independently; the offline runner checks linkage, presence,
and timestamp order, it does not authenticate external evidence. Missing or
inconsistent rows do not count toward the 24-day floor. Output records accepted
per-day provenance and skip reasons. Later or independently verified alternative
vintages belong to a separately labeled experiment, not this strict mode.

### Exact-input timing benchmark: raw JWCD

In `--same-frozen-input` mode, `same_input_timing_metrics` compares the same completed folds for all models and raw JWCD. Raw JWCD picks the largest hour and the highest-mean contiguous three-hour block (22 starts, no midnight wrap, earliest exact ties). Fold field `jwcd_timing` has no price forecast or price-error fields: MW ranks hours only. Shortfall is the best actual three-hour mean price less the actual mean price of the selected block, in PLN/MWh. It is not a trading return.

The 11–17 December 2026 diagnostic motivated this fixed rule. Evaluate it prospectively on disjoint delivery dates from 18 December onward; do not retune on those outcomes. The historical diagnostic is not a certified 30D run.

### Original forecast and replay evidence

Join persisted `model.forecasts.snapshot_id` to that exact `raw.snapshots.id`, and verify delivery date and payload hash. Read the stored forecast prices and original issuance evidence. Do not join to the newest snapshot by delivery date. From the linked raw `pk5l-wp` payload, validate explicit `publication_ts_utc` for every interval and use the latest constituent publication time for the complete vector. Do not reinterpret the legacy unzoned forecast log field as UTC. Publication, complete availability, and forecast issuance are distinct evidence.

The old deployed code could emit `forecast_saved` for a FROZEN replay using the original ID but the new candidate payload. A test-branch guard emits `forecast_already_frozen` with the stored IDs only, without candidate prices or publication time. Exclude reuse events from forecast scoring. For older logs, a singleton event is not a substitute for the persisted join. No production deployment is implied.

### Bounded read-only intake for the 19 December pilot target

Run [km2_candidate_evidence.sql](../sql/km2_candidate_evidence.sql) only via an authorized read-only PostgreSQL session. It returns 31 calendar dates (30 training candidates plus the target), including empty days and all matching FROZEN records for the baseline model. Newer snapshots and DRAFT forecasts are not substituted. The query was exercised in an isolated PGlite engine with synthetic rows, not against the live database. The fixture at `tests/verify_km2_export.mjs` uses Node.js and `@electric-sql/pglite@0.6.3` (install in a temporary directory, copy the fixture there, and pass the SQL path on the command line).

This is evidence intake, not the strict runner's JSON. Do not copy the recorded hash or transaction-start fields into evidence IDs or claim an exact availability time without independent corroboration. Reject ambiguous duplicate FROZEN records and missing/mismatched linked records; keep gaps visible. Do not infer price-version availability from first_seen_at after the 360-price V5 correction. An actual price without separately verified publication/version evidence is not eligible. Verify UTC interval identity before turning any rows into model input.

KM3 has a separate offline adapter, `shadow_score_archive.py`, for normalized archive records. The test-only sink lives in `tests/test_shadow_score_archive.py`: partial results do not score, retrying an identical forecast/outcome does not add a row, and a verified revised price version adds a separate score. The deployed scorer is unchanged.

#### Optional feature projects without a second extraction

The same original PK5 rows now carry the optional fields listed in the [PSE field map (p. 2)](https://api.raporty.pse.pl/EndpointsMap.pdf#page=2): `grid_demand_fcst` (grid demand forecast), `fcst_wi_tot_gen` (wind), `fcst_pv_tot_gen` (PV), `req_pow_res` (required reserve) and `gen_surplus_avail_tso_above` (headroom above required reserve). These are input candidates, not verified historical coverage. Check meanings and units and count non-null intervals/24 separately for each field. Keep missing values null (0 is a real observation). Do not gate JWCD-only folds on optional coverage. Only compare feature models on the same eligible dates as their baselines.

The recorded archive SHA-256 was taken from the collector's serialized payload before JSONB storage. Do not equate it with a digest of PostgreSQL's JSONB text or these projected fields. Any normalized export digest is a different digest. The TGE raw hash identifies the fetched response, not the exact price vector revision.
