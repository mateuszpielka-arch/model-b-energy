# KM1: append-only scheduler acceptance (isolated only)

This is a release-candidate rehearsal, not a production deployment or KM1
sign-off. The adapter still rejects every non-loopback or non-test database.
No Railway configuration or existing schedule has been changed.

Run the existing no-argument entry point `python shadow_km1_cron.py` with:

| Variable | Isolated acceptance value |
| --- | --- |
| `FIX1_KM1_EVIDENCE_ROOT` | Existing writable directory for immutable captures |
| `FIX1_KM1_WRITE_ISOLATED` | `1` |
| `FIX1_KM1_REQUIRE_APPEND_ONLY` | `1` |
| `FIX1_SHADOW_TEST_DSN` | Dedicated loopback `fix1_shadow_test*` database, restricted login |

The strict mode must be enabled for acceptance. The previous default remains
a dry run; the older isolated write mode without the flag is retained for
development compatibility and is not sufficient for acceptance. The equivalent
offline replay is `python shadow_km1_collector.py --manifest PATH --write-test
--require-append-only`; it makes no HTTP request and preserves the capture time.
Never supply production credentials. `DATABASE_URL` is not used.

Provision schema/tables separately with an isolated administrator using
`shadow_postgres_archive.initialize`. Give the dedicated non-owner LOGIN only
schema USAGE, table SELECT/INSERT on batches/prices/quarantine, and USAGE/SELECT
on `batches_id_seq`. Do not grant schema CREATE, table ownership, UPDATE,
DELETE, TRUNCATE, TRIGGER, superuser, role administration or membership of an
owner role. The runtime verifies effective privileges, including inherited,
PUBLIC and per-column UPDATE grants, before archive DDL or data writes. The
test suite creates a fresh disposable login and connects as that login, rather
than merely checking SQL strings or exercising the administrator's connection.
These checks assume administrators do not change grants concurrently; they
are not an audit of arbitrary security-definer functions in another database.

## Acceptance evidence

`tests/test_km1_append_only_acceptance.py` exercises the existing scheduler,
capture, XPath/reference validation and transaction adapter together. HTTP and
the scheduling instant are controlled; PostgreSQL, roles, evidence files and
subprocess entry point are real. No new downloaded snapshots are required.

- First tick inserts 24 prices; the next tick replays without changing the
  first accepted price rows, batch identity or acquisition time.
- Real SQL UPDATE/DELETE/TRUNCATE is refused for all three archive tables.
  Owner, column UPDATE and inherited DELETE identities fail before writing.
- An injected failure after the full batch insert rolls back both raw evidence
  and prices in PostgreSQL. Files remain available for an offline retry.
- A retryable lock exception rolls back the first attempt, retries the same
  validated capture once, and commits one batch/24 prices. This injection tests
  retry/rollback wiring; existing adapter tests cover real advisory locks.
- A controlled conflicting price creates a quarantine record without changing
  accepted prices. Replaying the original cannot clear that quarantine.
- Both 23h and 25h delivery days return exit 2 with
  `UNSUPPORTED_DST_DELIVERY`, expected period count and `archive_written=false`,
  before HTTP/DB access. This is explicit refusal, not successful DST ingestion
  or a persisted database quarantine record. A private event file now retains
  the refusal; see the durable-calendar-event contract below.

Collector exit 0 means validated/accepted/replayed; 1 means failure; 2 means
blocked/quarantined. Keep stdout/stderr events and the evidence directory.
Investigate exit 1/2; do not auto-clear quarantine or overwrite accepted rows.
The scheduler's 10:35 Warsaw collection gate is distinct from the model's
D-1 09:50 evidence gate. Neither publication nor acquisition timestamps may
be backdated to turn recovered reference prices into pre-cutoff PK5 evidence.

## Read-only reconciliation and remaining acceptance gates

The existing 18-day fixture contains 432 reference TGE prices; it adds no PK5
timestamps. A live archive difference report has not been produced in this
cycle: no authorized read-only DSN file was provided or read. Do not fetch
production variables to manufacture one. When authorized access is available,
the existing `shadow_readonly_audit.py --dsn-file PRIVATE_PATH --start-day
2026-11-05 --end-day 2026-11-30 --reference CSV_PATHS...` accepts those reference
CSVs and enforces a read-only transaction. Keep missing, differing and invalid
days visible; do not import the comparison into the existing archive.

Remaining gates before a production approval request: review the read-only
reconciliation; map this tested invocation/role contract to the actual service
entry point without changing the active schedule; confirm external monitoring
of errors/DST refusal and evidence durability; review the target production
adapter and role grants. Complete 30/60/90-day model windows are not a KM1
collector acceptance prerequisite. This isolated adapter cannot be deployed
against production simply by changing its DSN.

## Rollback plan for review (not executed)

1. Before an approved cutover, record the current service revision, command and
   schedule, and retain immutable evidence plus a read-only archive report.
2. On error/quarantine or missed collection, stop the new writer first and keep
   its events/files. Prevent overlapping old/new collectors.
3. After approval, restore the recorded previous service revision/command and
   scheduling configuration. Verify one collector and its health checks.
4. Do not reverse database rows, delete evidence or clear quarantine. Reconcile
   any uncertain date read-only; any repair requires a separate reviewed action.

This cycle does not request or imply permission for a production cutover.


## Real lock contention and offline resume

The scheduler acceptance now also uses a real PostgreSQL advisory lock held
by another connection. Its restricted writer connection has a stricter 100ms
lock timeout; the adapter preserves it. Releasing the lock after the first
rolled-back attempt allows the same captured evidence to commit once.
Keeping the lock through all three attempts yields exit 1, zero batch/price/
quarantine rows, and an intact manifest. These cases do not inject database
exceptions; only the retry sleep is controlled to observe/release the lock.
The earlier injected-failure test remains a separate atomicity check.

Collector success and failure JSON now includes `lock_retries` and
`lock_retry_delays_seconds`. The two permitted retry delays are 0.25 and 0.5
seconds (three total attempts). The retry observer receives only a delay after
transaction rollback; no exception text or DSN is passed to it. Failure JSON
also includes `manifest` when a capture/manifest path is available; a failure
before a manifest exists reports null. Keep existing event/status/phase fields
when monitoring. No additional automatic download or repair is performed.

After resolving the contention, use the returned immutable manifest with
`python shadow_km1_collector.py --manifest PATH --write-test --require-append-only`.
The acceptance test executes this offline INSERT, then REPLAY, with HTTP
forbidden. It verifies all evidence file bytes, the accepted raw hash and
original retrieved_at_utc remain unchanged, and no credentials appear in the
error event. Non-lock failures remain immediate failures with zero retries;
conflict quarantine still requires investigation and is not cleared by replay.


## Durable calendar-refusal evidence

After the collection gate, an unsupported 23h/25h delivery day requires an
existing writable `FIX1_KM1_EVIDENCE_ROOT` even in dry-run mode. The scheduler
creates a unique `km1-blocked-DELIVERY_DATE-*/event.json` before returning exit 2.
The directory is private (0700), the file is private (0600), and publication
uses the same exclusive atomic hard-link helper as capture evidence. The file
is flushed/fsynced, then its directory and the evidence parent directory are
fsynced before stdout reports `event_persisted=true` and `event_file`.
Subsequent ticks create separate events and leave earlier bytes intact.

The event records the expected 23/25 periods, `archive_written=false`, the
scheduling instant as `scheduler_at_utc`, and the actual event creation time as
`recorded_at_utc`. It contains no prices, market publication/retrieval timestamps
or PK5 evidence. HTTP, the collector and the database are never called on this
path. This is a retained refusal, not successful DST ingestion, database
quarantine, source capture or model-history admission.

Missing/unusable evidence storage, publication failure or directory-sync
failure now returns exit 1 / FAILED / `DST_EVENT_NOT_PERSISTED` with
`event_persisted=false`, the period count and sanitized error type. It still
refuses HTTP/DB work. This explicitly replaces the former stdout-only exit 2
when an evidence directory was absent. A full event file may remain after a
directory-sync failure; keep it for investigation and treat the failed exit as
unconfirmed durability. Do not remove prior evidence or auto-import the event.

The tests exercise both real filesystem publication/sync and injected link/sync
errors. This validates the Linux/POSIX protocol, not survival of an actual
power failure or the durability of an unreviewed deployment volume. Production
storage/monitoring and the read-only archive comparison remain acceptance gates.


## Overlapping capture invocations

Capture mode takes a nonblocking Linux/POSIX flock on a private regular lease
file in the existing evidence root before creating a capture directory or
making HTTP/DB calls. It holds the descriptor through validation, the complete
isolated write/retry transaction and result handling. An already-running
capture yields exit 0 with status SKIPPED, reason COLLECTOR_ALREADY_RUNNING,
inserted_periods=0 and manifest=null. This skip does not certify day completeness;
monitor the status/reason, not just the process exit code.

The empty lease file is kept in place after closing the descriptor. Never
unlink/replace it while collectors may run: a new inode could bypass the
older process's lock. The kernel releases the lock on normal return, exceptions
and process death; there is no stale PID file to clear. Symlinks, non-regular
files, multiple hard links and group/other-readable/writable lease files are
rejected before capture with phase capture_lease. Existing contents/permissions
are not rewritten. Capture errors retain their prior evidence as before.

Tests use separate real Python processes, including a killed lock holder.
An additional test probes from a separate process during the restricted
PostgreSQL write and after commit, proving the lease covers the write phase.
Offline --manifest replay does not take this capture lease; existing PostgreSQL
transaction/day locks still serialize archive writes.

This is local exclusion for cooperating invocations using the SAME evidence
root and filesystem. It does not coordinate separate replica filesystems,
different roots, the legacy collector or arbitrary writers. The configured
volume/process topology must be reviewed before production approval; no
replica, volume, schedule or Railway configuration was changed here.

## Source-level integration boundary

Read-only review of tge_collector.py at parent commit
4f358b232f4245fe428c6215b64df316df86753d confirms these differences. This is a
repository comparison, not a read-back of the deployed Railway command.

| Contract | Legacy tge_collector.py | Isolated candidate |
| --- | --- | --- |
| Scheduler invocation | No arguments, 10:35 Warsaw gate | No arguments, same gate via shadow_km1_cron.py |
| Delivery date | DELIVERY_DATE override or tomorrow | Tomorrow in Warsaw; explicit dates through collector CLI for controlled replay/capture |
| Connection | DATABASE_URL | Explicit loopback FIX1_SHADOW_TEST_DSN only |
| Archive | actual.tge_fix1, ON CONFLICT DO UPDATE | Separate test archive, INSERT/REPLAY/sticky quarantine |
| Scoring | Calls legacy score() for FROZEN forecast | No production scoring call |
| DST | 24-label assumption | Explicit 23/25h refusal with durable event |

The candidate is not a drop-in replacement for the live service. Source
inspection does not establish archive contents or deployment state. A future
approved integration must preserve the production scoring/forecast contract,
reconcile the existing archive read-only and use a separately reviewed target
adapter; pointing this guarded test adapter at a production DSN is refused.
Legacy code and FROZEN remain untouched.


For bounded reconciliation of the verified 18-day reference with the legacy
archive shape, see [KM1_ARCHIVE_RECONCILIATION.md](KM1_ARCHIVE_RECONCILIATION.md).
The new command is read-only and excludes PK5/model tables. A real archive
report remains a gate until authorized access or an export is available.


## Evidence acknowledgement before archive connection

After validation, capture mode and every explicit isolated write now call
sync_manifest_evidence before opening PostgreSQL. This also covers offline
--manifest retry after a failed capture acknowledgement. Offline dry-run
validation does not request file/directory sync.

The helper validates the complete manifest/source hashes, syncs the regular
payload files, syncs the complete manifest last, and then syncs all containing
directories from deepest to shallowest, including the capture root's parent.
Nested raw/reference paths remain constrained inside the manifest directory.
It opens regular files read-only, writes no content and creates no replacement
files. The DST event path uses the same shared directory-sync implementation.

Any acknowledgement error produces exit 1 / FAILED with phase
evidence_durability before database connection/permission checks. The already
captured manifest and raw/CSV files remain available. Once the storage problem
is resolved, the same manifest can be synced and replayed offline; do not
replace its original acquisition time. The capture lease is released on failure
as on other exits, and transaction/day locks still govern database replay.

The tests exercise real file/directory sync ordering, nested directories,
unchanged evidence bytes, bad hashes, injected file/directory failures, no DB
connection before success, zero DB rows on failure, and subsequent restricted
INSERT/REPLAY from the unchanged manifest. Inputs must remain immutable while
cooperating collectors operate. This verifies Linux/POSIX acknowledgement,
not power-cut recovery, a malicious concurrent filesystem writer, cross-volume
transactions or the persistence guarantees of the eventual Railway volume.
Target storage and a real archive comparison remain acceptance gates.


The next source-level compatibility step is the isolated accepted-day projection
in [KM1_LEGACY_COMPATIBILITY.md](KM1_LEGACY_COMPATIBILITY.md). It exercises the
legacy price/time/hash columns without changing actual.tge_fix1 or model tables.
Isolated entry-point integration is now opt-in; production integration and real archive reconciliation remain open.


The explicit FIX1_KM1_PROJECT_LEGACY_TEST=1 mode now combines canonical ingest
and legacy-test projection in one manifest transaction/retry boundary. It
requires strict isolated-write mode and reports each archive's inserted rows
separately. See KM1_LEGACY_COMPATIBILITY.md for quarantine semantics; a retained
forensic canonical day is not an admitted/scorable day.


The legacy-test target now has a catalog preflight in addition to the effective
privilege checks. This protects against silent rounding or implicit target
rewrites from a mismatched provisioned table. Schema drift is refused; no
existing table is normalized automatically. The compatibility document records
the exact accepted schema and transaction-lock boundary.
