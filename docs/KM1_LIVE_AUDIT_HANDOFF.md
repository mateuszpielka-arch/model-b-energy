# Input needed to finish the real-archive KM1 review

> **Status 2026-12-09:** The 18-day historical request below is superseded. The approved price-only correction was executed on 2026-12-08; production read-back showed 432/432 matching Fixing I prices with no missing, extra or different rows. Do not request the historical export again and do not rerun the correction.
>
> Normal-cycle acceptance still requires independent read-back of the 24 new periods for delivery 2026-12-10, matched to official Fixing I and the first complete poll (`2026-12-09T09:46:30.954137Z`). Repeated collector payloads are consistent with TGE but do not prove archive contents.
>
> Wider historical completeness, including 2026-10-25, is separate. TGE announced it filled hour 2a on 2026-11-17. `shadow_dst_intervals.py` validates supplied UTC-start mappings but does not infer a mapping from source labels or row order. No production schema or writer has changed.

Isolated candidate acceptance and recovery do not prove the contents or writer
privileges of the existing live archive. The next required evidence is an
authorized read-only comparison against the 18 recovered reference days.

Provide either an export of the three columns below, with the actual UTC export
time and source-table identity, or an explicitly authorized read-only TLS target
and reviewed transport contract through the approved private credential channel.
No production credential is needed in test fixtures or repository files.

Scope: 2026-11-05 through 2026-11-19 inclusive, plus 2026-11-23,
2026-11-29 and 2026-11-30. This is exactly the manifest
tests/fixtures/km1_gap_prices_2026_11/manifest.json (18 days, 432 reference prices).
Missing rows, duplicates, nulls or differences must be retained, not repaired.
No PK5 fields or new publication/retrieval timestamps are requested.

## Example for an already authorized SQL client

The following is a read-only query recipe, not code executed against production
by this task. Export its price result as CSV including column headers, and retain
the actual export timestamp result. Do not change grants or restart/deploy a
service to run it without separate authorization.

```sql
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL TIME ZONE 'UTC';
SET LOCAL statement_timeout = '30000ms';
SHOW transaction_read_only;
SELECT current_timestamp AS exported_at_utc;
SELECT delivery_date, hour, price_pln_mwh::text AS price_pln_mwh
FROM actual.tge_fix1
WHERE delivery_date BETWEEN DATE '2026-11-05' AND DATE '2026-11-19'
   OR delivery_date IN (DATE '2026-11-23', DATE '2026-11-29', DATE '2026-11-30')
ORDER BY delivery_date, hour
LIMIT 451;
COMMIT;
```

The 451st row is a cardinality sentinel, not permission to silently truncate:
an export with more than 450 rows must be rejected for this bounded comparison.
For each expected day, preserve missing/invalid hours in the audit result. An
empty CSV is not proof of an absent table; report a missing-table/query error
separately rather than inventing rows or a successful report.

For the strict offline CLI, normalize the supplied export into the existing
km1-legacy-price-export-v1 envelope (shadow_km1_price_export.py), preserving its
actual export time, exact declared dates and decimal text. Never label an
unverified file's origin as verified. The direct TLS path is documented in
KM1_READ_ONLY_TARGET_PREFLIGHT.md and uses startup READ ONLY before session SQL.

## Resume conditions and scope

Once the input is available, run the existing bounded reconciliation, save real
differences and the input hash, then assess live target permissions, durable
storage and single-writer handoff/backout evidence. Request production rollout
approval only after those checks are concrete and reviewable. The current task
has not made those operational changes or completed production KM1.

Further unattended development toward that required operational review is
blocked without this input; repeated metadata snapshots cannot supply it.
Morning forecast and evening report are separate tasks and must remain enabled.
