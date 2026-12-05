# KM1 evidence bootstrap plan — review only

The standalone scheduler has passed isolated actual-table contract acceptance.
A separate database preparation plan is now generated for review. The generator
does not connect to a database, read credentials, install objects or deploy a
service.

    python shadow_km1_bootstrap_plan.py --database fix1_shadow_test --output /existing/private-directory/km1-bootstrap.sql

Optional --writer-role and --owner-role require distinct km1_ names. Database
names and role names use strict bounded character rules; DSNs and arbitrary SQL
identifiers are refused. Output is a new private file published atomically,
with a SHA-256 receipt and status REVIEW_ONLY / database_executed=false /
production_ready=false. Existing output files/symlinks are never replaced.
As with the package builder, failed directory fsync can leave a complete but
unacknowledged output: retain/inspect it, never overwrite it on retry.

## Planned objects and permissions

The SQL binds current_database() to the supplied exact name and requires an
original provisioning identity, then serializes preparation with a transaction
advisory lock. All statements are enclosed by one BEGIN/COMMIT.

- NOLOGIN, NOINHERIT owner role with no superuser, database/role creation,
  replication or RLS-bypass capability.
- Separate LOGIN, NOINHERIT writer with the same capability restrictions and
  no role memberships. The plan contains no passwords and never alters an
  existing role.
- A fixed fix1_evidence namespace owned by the owner role, with batches,
  UTC-period prices and quarantine tables matching the established ledger
  column/identity/key/FK contract.
- Writer CONNECT on the bound database, USAGE on the evidence/actual namespaces, SELECT/INSERT on the three
  evidence tables and existing actual.tge_fix1, and USAGE/SELECT on the batch
  sequence. No UPDATE/DELETE/TRUNCATE/TRIGGER, ownership or schema CREATE is
  granted. Effective database CREATE and column/inherited/public privileges are checked.
- The existing actual.tge_fix1 is inspected for the exact seven-column contract,
  ordinary-table/no-RLS/no-rules/no-active-user-trigger behaviour and immediate
  primary key. No legacy price/time/hash row or model table is changed.

Existing roles with unexpected capabilities, memberships, namespace/table
ownership, column/key/FK/sequence/default drift or excessive effective writer
privileges cause refusal. The plan does not normalize or revoke unrelated
existing settings. No ALTER, UPDATE, DELETE, TRUNCATE, DROP, price import,
password change or provenance backfill is in the rendered plan.

A provisioning identity must be authorized and able to create roles/schemas,
SET ROLE to the owner, and grant the listed permissions. Tests use an isolated
provisioning superuser; equivalent capabilities in the target are unverified.
When applying a BEGIN/COMMIT script manually, use an error-stop client and
close/rollback after any error; never continue within an aborted transaction.
No apply command is executed on Railway by this task.

## Isolation tests and artifact

The focused bootstrap tests execute the exact generated SQL only after the
existing connect_test_database loopback/prefix guard, in fresh UUID-named
databases. They preserve 432 reference-seeded legacy prices and a FROZEN
sentinel, exercise the new non-owner login's complete 24-period evidence INSERT
and quarantine permission, and verify direct UPDATE/DELETE/TRUNCATE denial.

The login test removes PUBLIC CONNECT in its disposable database, proving the
explicit writer CONNECT grant is sufficient. Another case grants PUBLIC database
CREATE and requires refusal/rollback with that pre-existing ACL left unchanged.
Rerunning the plan must preserve existing evidence and legacy rows. Wrong
database binding, an unsafe pre-existing role, an unreviewed namespace owner,
evidence type drift and an active actual-table trigger must refuse without
repair. Failed preparation is rolled back, including new roles/grants/objects;
the test administrator's deliberately incompatible pre-state remains intact.
Disposable passwords are assigned outside the rendered plan only for login tests.

The existing test-branch CI performs the focused bootstrap check, then the full
regression suite. Only success builds the source candidate and the review-only
SQL in the same Actions artifact. The published SQL is bound to
fix1_shadow_test, not a production database. Its hash appears in the job log.
The full plan remains a review artifact and is never executed by the scheduler.
The candidate includes the render-only module to reuse its catalog-validation
fragment; runtime never runs its role, DDL or grant statements.

## Remaining integration and backout

The guarded runtime defaults to fix1_shadow_test. The explicit test-only
mapping and preflight for fix1_evidence are documented in
[KM1_EVIDENCE_CONTRACT_REHEARSAL.md](KM1_EVIDENCE_CONTRACT_REHEARSAL.md).
Both modes still refuse remote/non-test databases. A reviewed production adapter,
a usable authorized read-only archive difference report, target storage/topology/
monitoring and an explicit approved cutover remain necessary before production
readiness.
No complete 30/60/90-day model dataset is required for these preparation tests.

Before approved application, retain the previous command/revision/schedule,
inventory any pre-existing planned objects and verify the real archive read-only.
After successful application, back out executable code by stopping the new writer
and restoring the reviewed prior configuration. Retain the prepared evidence,
accepted rows and quarantine; do not DROP a schema or rewrite prices to undo a
code rollout. Credential provisioning or removal of newly granted access needs
separate reviewed authorization. A failed transactional preparation is rolled
back; it does not justify broad cleanup of an existing archive.


Safe default during backout is to keep the new collector stopped and preserve
forecast read-only access. A previous writer may resume only after reviewing
its UPDATE/UPSERT path and credentials against the preserved accepted archive;
do not automatically restore an older broad-privilege writer that can overwrite
those rows. The new restricted login alone cannot safely run a legacy UPSERT
that requires UPDATE. This is a cutover review gate, not a production action
performed by this task.


The review SQL now sets LOCAL search_path=pg_catalog,pg_temp. Explicit pg_temp
last prevents a pre-existing temporary catalog-named relation from preceding
the real catalog during role checks. A native refusal case preserves an unsafe
existing CREATEDB writer and rolls back new preparation when a temporary
pg_roles snapshot would otherwise hide that capability. No SQL is applied
remotely; the isolated-only runtime uses the same catalog-first path.
