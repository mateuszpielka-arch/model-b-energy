# KM1 legacy-column compatibility rehearsal

The new shadow_km1_legacy_projection.py is an isolated opt-in adapter, not an
enabled production adapter or replacement live-service command. Its fixed target
is km1_legacy_test.tge_fix1, never actual.tge_fix1. Both provisioning and runtime
require the existing explicit loopback fix1_shadow_test* database guard.

Provision the test schema separately with an administrator:
initialize_legacy_test(conn). The runtime project_accepted_day(conn, day)
requires the same append-only non-owner privileges on the canonical SHADOW
ledger plus SELECT/INSERT and schema USAGE on the compatibility table. It
rejects mutation/ownership/schema-CREATE privileges; it performs no DDL.

Only a complete single-batch accepted 24h day can be projected. The adapter
rebuilds/revalidates its batch from stored original HTML, prices, URL, parser,
hashes and capture time before using it. Existing quarantine blocks projection.
It takes the same READ COMMITTED delivery-day advisory lock as the canonical
archive. DST dates are refused rather than mapped to 24 labels.

| Target state | Result | Mutation |
| --- | --- | --- |
| Empty day | INSERT / 24 | Complete 24 rows in one transaction |
| Exact prices and metadata | REPLAY / 0 | Existing target rows retained |
| Partial/differing target | QUARANTINE / 0 | Target retained; source day marked with LEGACY_COMPATIBILITY_CONFLICT |
| Invalid/incomplete canonical source | Error | No target publication |
| SQL failure mid-insert | Error | Entire new projection rolled back |

The legacy column layout is copied from the repository's tge_collector.py:
delivery_date, hour, NUMERIC(12,4) price, source_url, first_seen_at_utc,
retrieved_at_utc and raw_hash. For this test mapping both timestamps retain
the accepted source's actual capture completion; replay does not replace them
with the time of projection or a later capture. This does not reinterpret or
rewrite the live archive's existing first-seen timestamps.

Values outside NUMERIC(12,4), or values requiring rounding, are refused before
insertion. Raw bytes remain in the canonical ledger. The function relies on
the canonical ledger's previously verified reference hash; it does not
fabricate new CSV provenance or admit data to model training.

Tests use fresh disposable loopback databases, a restricted LOGIN, the actual
legacy column definitions and protected FROZEN/score sentinels. They exercise
INSERT/REPLAY, denied UPDATE/DELETE/TRUNCATE, whole-day rollback after a mid-day
constraint failure, sticky quarantine without price repair, corrupt/partial
source rejection, exact four-decimal prices and overflow refusal. Controlled
overflow/four-decimal inputs are test modifications, not genuine TGE captures.

The isolated scheduler/collector integration below now supplies a common
transaction boundary. Production entry-point selection, initial-state
reconciliation, source/time semantics, monitored failure behaviour and the
existing scoring contract still require review. A real read-only archive
difference report and approved target environment remain KM1 gates.
Do not request a production cutover based solely on these isolated tests.


## Explicit isolated entry-point mode

Set FIX1_KM1_PROJECT_LEGACY_TEST=1 alongside FIX1_KM1_WRITE_ISOLATED=1 and
FIX1_KM1_REQUIRE_APPEND_ONLY=1 for the existing no-argument scheduler rehearsal.
The direct equivalent is:

    python shadow_km1_collector.py --manifest PATH --write-test --require-append-only --project-legacy-test

The switch is off by default. It requires the already provisioned fixed test
table and append-only effective privileges BEFORE any canonical write. No
production relation name or DSN fallback can be supplied.

Source ingest and projection now run within the SAME manifest transaction.
A SQL error in the projection rolls back all new canonical batches/prices and
projection rows. Lock retries encompass both writes and reuse the same
verified capture; they do not issue another HTTP request. Source days retain
their sorted locking order. DST refusal remains before HTTP/DB in the scheduler.

A valid source plus conflicting preexisting legacy rows commits forensic
canonical evidence and sticky quarantine, leaving the legacy rows unchanged.
That day is blocked, not admitted for scoring. The report therefore adds:
- canonical_inserted_periods: actual new canonical price rows, including a
  quarantined forensic source day;
- legacy_inserted_periods: actual new rows in the test compatibility table;
- per-day legacy_projection_status and scoring_blocked_by_quarantine.

In this mode inserted_periods equals canonical_inserted_periods. A blocked
status/absent accepted_capture must not be interpreted as acceptance merely
because forensic rows were inserted. Default-mode reports remain unchanged.

The end-to-end tests use an actual restricted LOGIN and both schemas in fresh
loopback databases. They cover first INSERT, different-HTML/same-price recapture
REPLAY with original metadata, mid-insert rollback and immutable offline
resume, a real target-table lock with whole-transaction retry, partial target
quarantine and permission rejection before canonical insert. FROZEN and score
sentinels remain unchanged. HTTP is controlled; PostgreSQL and constraints are
real. This is not a live-service cutover or a live archive audit.


## Reviewed target-schema preflight

Privileges alone do not prove that the provisioned table preserves prices:
a changed numeric scale could silently round them, or an active trigger could
change inserted values. Provisioning and runtime preflight now require the
reviewed seven-column order, types, nullability and absence of generated/identity
columns; price must be exactly NUMERIC(12,4). The immediate primary key must be
(delivery_date,hour). The relation must be an ordinary table without rewrite
rules or RLS, and must have no enabled user triggers.

The initializer validates an existing relation but never ALTERs it to fit.
A mismatch fails before canonical insertion with phase writer_permissions.
The caller must review/provision the intended schema; no automatic migration,
trigger disablement or policy change is performed.

Within the projection transaction the adapter takes ROW EXCLUSIVE on the test
table and checks its schema again before publishing rows. INSERT privilege is
sufficient for this lock mode in PostgreSQL 16; UPDATE/DELETE grants are not
needed. The lock remains until the surrounding manifest transaction ends.
See the [PostgreSQL 16 LOCK reference](https://www.postgresql.org/docs/16/sql-lock.html).
Existing delivery-day locking and bounded lock retries remain in place.

Tests alter only their disposable target: wrong scale, missing primary key,
a trigger that would increment the price, and enabled RLS. Each case must fail
before either archive receives rows and preserve FROZEN/score sentinels. After
explicit test-administrator correction or trigger disablement, the same saved
manifest can be replayed offline. Existing CHECK constraints remain effective;
their errors still roll back the combined transaction. This is a compatibility
check of the fixed test table, not a general audit of arbitrary database
functions or a certification of the live schema.


The default target/API remains km1_legacy_test.tge_fix1. An explicit boolean
contract_test=True / --legacy-contract-test now rehearses actual.tge_fix1 only
inside the same guarded disposable loopback database, through the same engine.
See [KM1_ACTUAL_CONTRACT_REHEARSAL.md](KM1_ACTUAL_CONTRACT_REHEARSAL.md) for
target selection, permissions, preservation and consumer tests. It does not
introduce a production DSN or an arbitrary relation/schema override.
