# Prepared ledger runtime rehearsal

The explicit test-only mode connects the existing scheduler/collector package
to the review bootstrap namespace `fix1_evidence` and the seven-column
`actual.tge_fix1` contract. It still refuses any database name outside
`fix1_shadow_test*` or any nonloopback host/address. It cannot run on Railway.
No production endpoint, configuration, price, timestamp or FROZEN row is changed.

## Preparation and invocation in disposable isolation

1. Prepare a fresh guarded PostgreSQL database and the exact actual-shaped
   target using disposable fixtures. Apply the review SQL with a separate
   administrator; it creates the owner/writer contract, not price history.
2. Authenticate as the provisioned LOGIN/NOINHERIT writer. Its rights are
   SELECT/INSERT on evidence and target, USAGE/SELECT on the batch sequence,
   CONNECT and schema USAGE. No UPDATE/DELETE/TRUNCATE, column UPDATE, ownership,
   role membership, database/schema CREATE, sequence UPDATE or administrative
   role capabilities are accepted. Password provisioning is separate from SQL.
3. Keep the existing strict isolated flags and additionally set both
   `FIX1_KM1_LEGACY_CONTRACT_TEST=1` and
   `FIX1_KM1_EVIDENCE_CONTRACT_TEST=1`. Invoke `python candidate.pyz` with no
   arguments, the explicit disposable `FIX1_SHADOW_TEST_DSN` and private
   `FIX1_KM1_EVIDENCE_ROOT`. The latter flag requires the former, which in turn
   requires strict isolated writes and legacy projection.

Offline recovery uses the same durable manifest:

```sh
python shadow_km1_collector.py --manifest /private/evidence/manifest.json \
  --write-test --require-append-only --project-legacy-test \
  --legacy-contract-test --evidence-contract-test
```

The canonical report identifies `canonical_schema=fix1_evidence` and
`legacy_target=actual.tge_fix1`. Default modes retain their existing namespace.
Binding chooses a fixed namespace at the session boundary; parameter bytes,
raw HTML, source URLs and acquisition timestamps are never SQL-rewritten.

## Failure and consistency contract

The runtime does not execute the bootstrap plan. It shares only its catalog
validation DO fragment and refuses an absent or drifted prepared schema.
The source tables are locked in ROW EXCLUSIVE mode and checked again inside
the delivery-day transaction. The target retains its existing schema check
under its own table lock. Canonical and target writes commit or roll back
together; replay retains original accepted evidence and target metadata.
Partial/differing target rows remain untouched and create sticky source
quarantine. Retry operates on the whole manifest after rollback.

23h/25h scheduler dates retain the existing explicit durable refusal event
before HTTP/database access; no invented hour mapping or price capture is used.
The 18 recovered November days remain price reference fixtures with their
original acquisition times, without PK5 timestamps or as-of admission.

## Verification and release gate

The new tests exercise the standalone package outside the checkout with a real
restricted login and *no* `fix1_shadow_test` schema: insert/replay, unchanged
raw payload/metadata, source and H12 target constraint failures, same-manifest
offline recovery, partial-target quarantine, schema drift, real lock retry
after rollback, and both DST refusals. Original 432 reference rows and a FROZEN
sentinel are checked for preservation. Six additional local tests cover guard,
missing schema/no DDL, flag pairing and read-only catalog-fragment reuse.

Latest native acceptance: executable revision
fb62ff097c93b67a3c71524d91afcb03df4d0139 passed
[CI run 47514814261](https://github.com/mateuszpielka-arch/model-b-energy/actions/runs/47514814261):
12 bootstrap tests, 17 prepared-ledger tests and 1050 full-suite tests, all OK.
Build/upload succeeded.
[Artifact 15931125926](https://github.com/mateuszpielka-arch/model-b-energy/actions/runs/47514814261/artifacts/15931125926)
contains the verified 17-file candidate and review SQL. Detailed hashes and
timings are in the progress checkpoint.

Backout in isolation: stop the candidate and retain all evidence/manifests,
accepted rows and quarantine; inspect sanitized outcome and resume that same
manifest only after resolving the cause. Do not repair by deleting rows,
changing prices/timestamps or returning a broad UPDATE-capable writer.

Production remains gated on a separately reviewed remote adapter, authenticated
effective privilege/catalog checks, a durable evidence mount and single-writer
handoff, authorized read-only archive differences, and an approved concrete
rollout/backout. No production authorization is requested by this rehearsal.


## Catalog resolution binding

The explicit prepared-ledger session now sets SESSION search_path=pg_catalog,pg_temp
before its first metadata/permission check. It requires an idle autocommit
connection, so a later transaction rollback or whole-manifest retry cannot
restore a login/DSN-controlled search path. Binding an already bound session is
idempotent and does not issue SET inside an active archive transaction.
A failed/non-idle raw connection is refused before session SQL.

This closes a concrete validation gap: a login path listing public before
pg_catalog can resolve locally defined has_table_privilege / column-privilege
functions instead of PostgreSQL's functions. The new native test creates such
functions in its disposable database, proves they hide an actual forbidden
UPDATE grant, and requires both direct preflight and the standalone scheduler
to refuse that identity. Another case verifies catalog binding survives rollback
and successful ingest while a fresh default adapter connection keeps its own
login path. Production/default adapters are not reconfigured.

Local implementation check: 8 prepared-ledger unit tests, 4 bootstrap-plan
tests and 8 configuration tests passed; deterministic 17-file build passed.
Native/full CI for this change is recorded separately in the progress checkpoint.


The explicit trailing pg_temp is required: otherwise PostgreSQL implicitly
searches temporary relations/types ahead of pg_catalog even when the path lists
only pg_catalog. Runtime and the review-only bootstrap both use
pg_catalog,pg_temp. Two additional native cases create a temporary pg_roles
snapshot that hides a real CREATEDB role capability, and require refusal with
no evidence rows or preparation repair. Only disposable role/temp fixtures are
changed by those tests.
