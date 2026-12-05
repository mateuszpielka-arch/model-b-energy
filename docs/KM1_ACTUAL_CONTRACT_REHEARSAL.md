# KM1 actual-table contract rehearsal — isolated database only

The no-argument scheduler/candidate package can now explicitly rehearse the
legacy table's **actual.tge_fix1 name and exact seven-column contract** inside
a disposable loopback fix1_shadow_test database. This closes a name/schema
integration gap between the default km1_legacy_test clone and the consumer's
fixed actual.tge_fix1 lookup. It does not enable a production connection.

## Activation and guards

Default behaviour is unchanged: --project-legacy-test targets
km1_legacy_test.tge_fix1. An explicit additional --legacy-contract-test switch,
or FIX1_KM1_LEGACY_CONTRACT_TEST=1 for the scheduler, selects actual.tge_fix1
inside the same guarded test database. It requires the existing isolated-write,
append-only and projection flags. Invalid/unpaired flags fail before capture.

No arbitrary relation/schema/DSN override is added. Selection is an exact
boolean between two constants. _guard verifies the disposable database prefix,
loopback host/address and dedicated autocommit connection before selecting,
provisioning or using either relation. Both names remain test-only.
Remote connections or a production database name are refused before SQL.
DATABASE_URL is unused.

A TEST administrator provisions the contract with:

    initialize_legacy_test(test_admin_connection, contract_test=True)

This function never auto-migrates an unexpected existing table. Grant the test
scheduling login USAGE on actual and SELECT/INSERT on actual.tge_fix1, in
addition to the established canonical ledger grants. No UPDATE/DELETE/TRUNCATE,
TRIGGER, ownership or schema CREATE privileges are granted. A grant that
violates the append-only contract is refused before canonical writes.
Provisioning and grants in the tests apply only to fresh UUID-named disposable
databases. They are not production SQL executed by this task.

The source ledger remains fix1_shadow_test. Guarded target selection is carried
through permission/schema checks, table lock/recheck, SELECT, INSERT and sticky
quarantine in the **same manifest transaction and retry boundary**. Result JSON
adds legacy_target, stating the selected fixed relation. No price/time/hash
row is updated or deleted by either target mode.

## Admission and preservation

An empty target receives the 24 accepted periods plus original accepted source
URL/hash/capture time exactly once. Repeating the capture/manifest preserves the
first accepted metadata and returns REPLAY. Nonrepresentable prices, schema
drift, active triggers/RLS and unsafe permissions are rejected as before.

A partial target, different prices or different original metadata is retained
and quarantines the canonical day. Even identical prices with a different old
first_seen_at are **not silently adopted**. The report blocks scoring and gives
no accepted capture for the quarantined day. Investigate/reconcile it read-only;
this mode does not rewrite provenance or repair old archives.

23/25h still use explicit durable scheduler refusal before price HTTP/DB work.
No PK5 time is synthesized; reference prices do not establish D-1 09:50 timing.
The production FROZEN/score routines are not invoked.

## Acceptance and limits

Tests create the exact actual schema inside guarded disposable databases,
using the existing SELECT/INSERT-only writer. The first test executes the
standalone ZIP outside the repository twice and checks INSERT/REPLAY in the
actual-named target. Direct UPDATE/DELETE/TRUNCATE attempts by that login fail.
The existing read-only reconciliation consumer then sees 24 matching prices.

Other cases verify actual-target H12 constraint failure rolls back both archives
and the identical manifest resumes offline, partial existing rows stay unchanged
with sticky quarantine, column UPDATE grant fails preflight, and equal prices
with different historical metadata are quarantined. The default clone stays
empty and FROZEN/scoring sentinels stay unchanged. Pure tests prove non-loopback
and arbitrary-selection refusal before SQL.

This proves only the isolated legacy **name/column/consumer contract**. No live
price rows were queried or changed; the metadata-only catalog read below is separate. A real read-only difference report, target
canonical storage/privileges/topology/monitoring and production integration are
still required. The guarded test adapter remains unsuitable as a drop-in
production replacement; no cutover approval is requested.

For backout in isolation, stop the new writer before restoring the approved
previous package/flags. Retain all evidence, accepted rows and quarantine.
Never undo a code rollout by rewriting accepted data. Existing production
stop-writer/restore-reviewed-revision-command-schedule gates remain unchanged.


## Read-only live catalog evidence

On 2026-12-05 a Railway list_database_indexes read confirmed the seven column
names/order/types and valid primary unique btree key (delivery_date,hour) on the
existing actual.tge_fix1. Evidence is retained in
validation/km1_actual_catalog_2026-12-05T083126Z.json. No price rows, credentials,
DDL or price mutations were requested.

The tool does not expose nullability, ordinary-table kind, rules, triggers,
RLS, effective scheduler privileges or price/source content. Those parts of
the runtime preflight and the real price difference report remain unverified
on the live database. Column/key compatibility is not production readiness.

## Synchronous bounded price statements

The day has at most 25 canonical periods and 24 legacy contract rows. Their
INSERT statements now execute synchronously within the existing enclosing
transaction, instead of psycopg executemany's implicit pipeline. A constraint
failure therefore rolls back the same atomic unit without implicit-pipeline
cleanup warnings preceding the collector's sanitized JSON result. It adds
neither partial commits nor general connection-error retries. Tests require no
psycopg WARNING log on controlled target/canonical SQL failures and then resume
the exact same manifest offline.
