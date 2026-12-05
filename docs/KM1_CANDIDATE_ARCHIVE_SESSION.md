# Exact-bound candidate archive session

The explicit connect_archive_session(contract, dsn) library API bridges the
verified-TLS transport to the prepared evidence/actual append-only archive.
It is not invoked by the scheduler's default/test flags, the read-only transport
CLI or any Railway configuration. No production connection or deployment is
performed by this change.

| Entry | Database boundary | Archive admission |
|---|---|---|
| Raw/test connection | Existing loopback + fix1_shadow_test prefix | Existing test guard |
| TLS scheduler test mode | Loopback + test prefix checked before connect | Existing isolated prepared contract |
| Explicit candidate factory | Exact reviewed TLS hostname/IP/port/database/login contract | Verified transport plus prepared schema and SELECT/INSERT-only source/actual rights |

The new candidate is not admitted on the strength of a database-name prefix.
It is created only after the transport's verify-full/CA pin and authenticated
session checks. A private factory handoff records the actual connection and
immutable identity tuple. Every archive guard entry checks live TLS, closed/
autocommit state and that identity again. The wrapper is a trusted application
API boundary, not a sandbox against arbitrary Python code/private introspection.

Before returning the session, the factory runs the existing prepared-ledger and
actual target preflights: exact fixed schema/keys/defaults/ownership, no RLS/
rules/active user triggers, restricted non-owner identities and effective
SELECT/INSERT rights without UPDATE/DELETE/TRUNCATE, column UPDATE, ownership,
memberships or administrative/CREATE capabilities. Failure closes the connection.
No DDL, grants, role changes or price SQL is performed by the factory.

## Supported use

An authorized caller supplies its reviewed TransportContract and explicit DSN:

```python
with connect_archive_session(contract, dsn) as session:
    report = ingest_manifest(
        manifest_path, conn=session, retry_lock=True,
        legacy_projection=True, legacy_contract_test=True,
    )
```

The paired flags explicitly select the fixed actual.tge_fix1 contract. Omitting
them is refused for candidate ingest. The test-clone target, test re-binding and
test provisioning helper are refused. Missing/drifted source/target structures
are rejected, not created or migrated. Raw connections with the same client
identity do not inherit candidate admission.

The existing canonical-plus-actual transaction, whole-manifest lock retry,
immutable replay/first metadata, forensic quarantine and scoring admission rules
are reused. Reopen through the factory after a transport failure and use the same
durable manifest; do not obtain a new timestamp merely to retry.

## Isolated acceptance

The native harness first guards the original loopback test-cluster connection,
then creates only a UUID-named km1_candidate_test database on that private CI
cluster. The fixture name deliberately lacks the old fix1_shadow_test prefix.
Admin fixture provisioning uses an explicit TLS contract for that freshly
created database, not production credentials. It seeds the 18-day/432-price
reference and a FROZEN sentinel, then applies the exact review bootstrap with
separate disposable owner/writer roles.

Six native cases exercise candidate INSERT/REPLAY and first metadata, H12
rollback and same-manifest recovery, sticky partial-target quarantine, rejection
of an admin login/extra UPDATE grant/type drift without repair, preserved raw/
test/provisioning boundaries, and packaged factory+ingest outside the checkout.
Five local cases test handoff, identity/TLS/state guards and prohibited modes.
[CI run 47530585565](https://github.com/mateuszpielka-arch/model-b-energy/actions/runs/47530585565)
passed for executable revision e0e894c134f5c6d6645de1e943dafa72049880e3:
11 candidate session tests (5 local + 6 native), 12 transport, 11 TLS scheduler,
12 bootstrap, 17 prepared-ledger and 1084 full-suite tests, all OK.
Build/upload succeeded for the verified 18-file package in
[artifact 15937212235](https://github.com/mateuszpielka-arch/model-b-energy/actions/runs/47530585565/artifacts/15937212235).
Detailed hashes/timings are in the progress checkpoint.

This validates a remote-capable API boundary using local TLS, not a live network
target, real privilege inventory or live archive difference report. The API now has a separately paired candidate collector/scheduler entry point;
see [KM1_EXPLICIT_CANDIDATE_COMMAND.md](KM1_EXPLICIT_CANDIDATE_COMMAND.md).
That command was exercised only against disposable TLS fixtures, not a live target. Production contract/CA
selection, authorized read-only reconciliation, durable evidence storage,
single-writer handoff and explicit rollout/backout approval remain gates.
Current default and isolated-test commands retain their previous restrictions.

Backout: stop the candidate, retain source manifests, accepted rows/metadata and
quarantine, then resume only through the reviewed factory/manifest after repair.
Do not delete archives, weaken TLS, clear quarantine or automatically restore a
broad UPDATE-capable writer. No production backout action is executed here.
