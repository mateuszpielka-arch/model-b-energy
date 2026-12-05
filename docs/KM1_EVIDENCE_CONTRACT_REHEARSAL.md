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

At implementation commit, local checks: 6 new + 4 bootstrap-plan + 8 config
tests passed, and deterministic 17-file candidate build passed. Native PostgreSQL CI run 47509643210 passed: 11 bootstrap tests, 12 prepared-ledger
tests and 1044 full-suite tests. Build/upload succeeded for executable revision
d2362366e68942007d04229f3e8300f46e94ebbf. Artifact 15928004540 contains the
candidate and review SQL; detailed hashes and timings are in the checkpoint.

Backout in isolation: stop the candidate and retain all evidence/manifests,
accepted rows and quarantine; inspect sanitized outcome and resume that same
manifest only after resolving the cause. Do not repair by deleting rows,
changing prices/timestamps or returning a broad UPDATE-capable writer.

Production remains gated on a separately reviewed remote adapter, authenticated
effective privilege/catalog checks, a durable evidence mount and single-writer
handoff, authorized read-only archive differences, and an approved concrete
rollout/backout. No production authorization is requested by this rehearsal.
