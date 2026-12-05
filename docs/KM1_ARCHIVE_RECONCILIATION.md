# KM1: verified reference versus legacy archive, read-only

This command compares prices only. It does not repair/import the archive, run
PK5 collection, score forecasts or admit days to model training.

    python shadow_km1_reconcile.py --manifest tests/fixtures/km1_gap_prices_2026_11/manifest.json --dsn-file PRIVATE_READONLY_DSN_FILE

Use an existing, explicitly authorized read-only connection in a private local
file (0600). Never commit the file or place production credentials in tests.
The command has no DATABASE_URL fallback and does not print the DSN or driver
exception text. All manifest/HTML/CSV checks complete before credentials are
read. It emits JSON to stdout; retain the result as a new report when access is
available. No live archive report has been produced by the isolated tests.

The manifest loader verifies the original raw HTML, the reference CSV, both
hashes, source URLs, dates and complete standard-day prices. The 18-day fixture
supplies 432 reference prices for 5–19, 23, 29 and 30 November 2026. Its actual
reference acquisition times are provenance only; they do not supply missing PK5
publication/retrieval times or prove availability at D-1 09:50 Europe/Warsaw.

The database connection uses default read-only mode; the comparator requires
an idle autocommit connection and opens REPEATABLE READ, READ ONLY with UTC and
a 30-second statement timeout. It reads only fixed pg_catalog metadata and
actual.tge_fix1 rows for the explicit reference dates. No raw.snapshots,
history.hourly, model tables, DDL or writes are requested.

This bounded adapter supports the legacy delivery_date/hour/price_pln_mwh shape
seen in tge_collector.py. It deliberately refuses an unexpected UTC-period
schema instead of discarding its period semantics; use the existing broader
UTC-aware audit for that schema. It accepts 1–31 verified standard-day reference
dates and refuses excessive row cardinality rather than silently truncating it.

| Exit | Status | Meaning |
| --- | --- | --- |
| 0 | MATCH | All requested reference days have complete, matching prices |
| 3 | DIFFERENCES_FOUND | Missing table/day, incomplete/invalid prices or differing prices |
| 1 | FAILED | Reference, connection, schema or comparison failure; sanitized phase/type |

The result includes provenance hashes/URLs and acquisition times, per-day
archive inventory and price differences by UTC period, including the exact
archive-minus-reference delta. Its scope is the requested dates only; it does
not claim full archive completeness or timing admission. A missing table is
visible as a difference, not a successful empty comparison.

The tests create the exact legacy table shape in fresh disposable loopback
fix1_shadow_test_km1r_* databases. They seed the 18 verified reference days,
connect as a separate SELECT-only login, and compare unchanged row snapshots
before/after. Controlled missing/partial/conflicting/nonfinite cases verify
classification and CLI exits. Other tests verify credential/driver sanitizing,
source-file immutability, rejection of an active transaction and rejection of
unsupported schemas. Test initialization is guarded by connect_test_database;
the production DSN is never used by a test.

Remaining acceptance work: obtain an authorized read-only archive connection
or export, run and retain the actual difference report, and review target
collector/scoring integration, monitoring and storage. Isolated fixture results
are not evidence about the live archive. No complete 30/60/90-day model window
is required for this KM1 price reconciliation.


An explicit offline export can now be supplied with --archive-export instead of
--dsn-file. See [KM1_EXPORT_RECONCILIATION.md](KM1_EXPORT_RECONCILIATION.md)
for bounded scope/decimal validation, exact read-only SQL handoff and provenance
limits. Offline MATCH does not certify the live database or export origin.
