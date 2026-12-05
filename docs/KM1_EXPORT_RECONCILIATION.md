# KM1 reconciliation from a bounded offline price export

The existing live-database mode is unchanged. Offline mode is an alternative
when a separately authorized read-only export is available; it is not a new
collector, price import, repair or production integration.

    python shadow_km1_reconcile.py --manifest tests/fixtures/km1_gap_prices_2026_11/manifest.json --archive-export NEW_EXPORT.json

The two source flags --archive-export and --dsn-file are mutually exclusive.
All original TGE HTML/CSV hashes, dates and prices are validated before the
export is read. Offline mode never opens PostgreSQL or reads DATABASE_URL.
Both modes use the same inventory and exact Decimal comparison.

## Export contract

A UTF-8 JSON object has exactly six keys:

- format: km1-legacy-price-export-v1
- table: actual.tge_fix1
- scope_dates: sorted unique ISO dates, exactly the reference manifest dates
- exported_at_utc: explicitly UTC timestamp of the export, not price retrieval
- table_present: boolean
- rows: objects with exactly delivery_date, integer hour 1..24, price_pln_mwh

Prices must be decimal text (or null); JSON floating-point numbers are rejected.
Null/nonfinite prices and duplicate hours remain visible to the shared audit,
rather than being removed. Out-of-scope dates, mixed UTC/legacy row schemas,
duplicate JSON keys, excessive precision, files over 1 MiB or more than 25 rows
per reference day are rejected. table_present=false requires empty rows.
The scope must still list absent dates, so missing days cannot silently disappear
from the comparison. Legacy-hour references must be complete 24h days; this does
not reinterpret 23/25h or invent an hour label.

Offline results carry source_kind=OFFLINE_EXPORT, a SHA-256 digest of the original
export bytes, its declared export timestamp and source_origin_verified=false.
transaction_read_only=null: this process did not observe a database transaction.
A MATCH means the supplied export matches the requested evidence; it does not
prove the live archive currently matches or authenticate an export's origin.
archive_written=false and model_admission_performed=false remain mandatory.
No export timestamp is assigned to PK5/publication/retrieval fields.

Exits: 0 MATCH, 3 DIFFERENCES_FOUND, 1 sanitized FAILED with phase/type.
A missing table/day, partial day, duplicate hour or nonfinite price cannot match.
The export file and reference evidence remain unchanged.

## Read-only SQL handoff

tools/km1_readonly_export.sql is a single SELECT for exactly the 18 recovered
reference dates (432 expected prices), using price_pln_mwh::text. It reads no
PK5, forecast or score tables. Run it only on an explicitly authorized READ ONLY
connection/transaction. The SQL emits no row when transaction_read_only is off or when UTC-period
columns are present alongside the legacy hour fields.
Its row bound is 451, one above the maximum accepted input, so excess cardinality
causes a failure instead of a misleading complete export.

For example, with an existing authorized read-only libpq service profile:

    PGOPTIONS='-c default_transaction_read_only=on -c statement_timeout=30000' \
      psql 'service=AUTHORIZED_READONLY_PROFILE' -X -qAt -v ON_ERROR_STOP=1 \
      -f tools/km1_readonly_export.sql > NEW_EXPORT.json

Use a new private output file; do not overwrite any archive/evidence. This command
is documentation, not a command executed against production. The connection must
already be explicitly authorized; no credentials belong in the repository or
tests. A missing table/required column makes the SQL fail; UTC-period columns cause
no output so their semantics are not silently discarded. Do not
substitute a fabricated empty export for that failure. Record provenance from
the authorized export operation separately. A SHA-256 digest binds bytes, not
the trustworthiness or completeness of the source operation.

The isolated PostgreSQL test executes this exact SQL through the SELECT-only
test login, then verifies that its offline differences equal direct read-only
differences and the test archive is unchanged. Other tests cover the verified
18-day reference, missing/partial/duplicate/nonfinite rows, a precise 0.01 PLN/MWh
difference, invalid input sanitizing and reference validation before export I/O.

## Actual access status on 2026-12-05

Read-only log requests for the existing km1-readonly-audit service and its latest
deployment (created 2026-11-26) returned no entries. No redeploy, trigger, config
or variable-value read was used to obtain new output. Thus no actual archive
difference report was produced in this step. An authorized usable export or
read-only connection remains necessary. The isolated fixture MATCH is not a
claim about production, and KM1 remains open for target runtime/integration and
durable-volume acceptance.
