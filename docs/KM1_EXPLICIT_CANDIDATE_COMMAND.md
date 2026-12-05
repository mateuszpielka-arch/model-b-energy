# Explicit candidate collector and scheduler

The existing collector now has a distinct --write-candidate /
--candidate-contract PATH mode. The no-argument scheduler selects it only when
both FIX1_KM1_WRITE_CANDIDATE=1 and FIX1_KM1_CANDIDATE_CONTRACT_FILE are supplied.
This is executable candidate code, not a Railway configuration/deployment or
authorization to use an existing live archive.

## Selection contract

Candidate mode requires an absolute nontraversing contract file and the dedicated
FIX1_KM1_CANDIDATE_DSN. It never falls back to DATABASE_URL or
FIX1_SHADOW_TEST_DSN. It cannot be combined with --write-test or any isolated
append-only/projection/actual/evidence/TLS test flags. On eligible 24h runs, the
scheduler refuses mixed, partial or malformed mode combinations before capture.
Isolated/test boolean variables must be unset or "0"; the TLS test-file selector
must be unset.

The candidate mode itself unconditionally uses connect_archive_session and the
fixed canonical-plus-actual manifest flags. Effective append-only rights,
verified TLS/authenticated identity and exact prepared evidence/actual schema
are mandatory. There is no candidate switch to disable those checks or select
another target. Existing default dry-run and all test modes are unchanged.

For an explicitly authorized candidate instance, the nonsecret settings are:

- FIX1_KM1_WRITE_CANDIDATE=1;
- FIX1_KM1_CANDIDATE_CONTRACT_FILE: absolute reviewed transport JSON path;
- FIX1_KM1_EVIDENCE_ROOT: existing private durable evidence root.

Provision its credential input privately as FIX1_KM1_CANDIDATE_DSN. No credential
value belongs in this document, a metadata snapshot or the repository. The
tested source command is python shadow_km1_cron.py with no arguments; the
candidate ZIP uses that same entry point.

See [KM1_CANDIDATE_ARCHIVE_SESSION.md](KM1_CANDIDATE_ARCHIVE_SESSION.md) and
[KM1_TLS_TRANSPORT_CANDIDATE.md](KM1_TLS_TRANSPORT_CANDIDATE.md) for the exact
database/login/hostname/IP/port and pinned CA contract. The read-only metadata
checker requires candidate variable names, paired mode/path, a live evidence
mount, one replica/region, no pending changes and the existing cron/restart
shape. CANDIDATE_CONFIG_COMPLETE still reports production_ready=false and
runtime_acceptance_required=true; it does not inspect a live target or approve
a cutover.

## Execution and recovery

The existing Warsaw time/DST gate and capture lease remain. Durable manifest
and file/directory fsync acknowledgement precedes connection. Candidate-session
preflight failures report phase=candidate_session and NOT_ATTEMPTED; archive
write failures report phase=candidate_write with the conservative UNCONFIRMED /
REPLAY_SAME_MANIFEST diagnostic. Errors retain the manifest and never echo
driver exception text, contract identities, credentials or DSNs.

Successful/quarantined write results identify transport=VERIFIED_CANDIDATE_ARCHIVE.
Both archive row counts, original accepted metadata, sticky quarantine and
whole-manifest retry retain their existing semantics.

After resolving the cause, resume without a new download or timestamp:

```sh
python shadow_km1_collector.py --manifest /private/evidence/manifest.json \
  --write-candidate --candidate-contract /private/km1/transport-contract.json
```

23h/25h delivery dates retain durable refusal events before contract/credential
loading or HTTP/database access; no invented legacy hour mapping is used.

Backout is to stop the new writer and preserve manifests, accepted rows/metadata
and quarantine. Restore only a separately reviewed prior command/revision/
schedule after verifying its credentials and UPDATE/UPSERT path cannot rewrite
accepted rows. Do not repair by clearing quarantine, dropping evidence,
weakening TLS, rewriting prices/timestamps or automatically resuming a broad
writer. No production backout is performed by these tests.

## Isolation acceptance and release gates

Five local cases cover mode pairing/exclusion, no credential fallback, secret-free
argument forwarding and metadata selection. Seven native cases invoke the ZIP
outside the checkout with a fixture HTTP response and the guarded private TLS
cluster's fresh non-prefix km1_candidate_test database: INSERT/REPLAY and first
metadata, H12 rollback/offline recovery, retained partial-target quarantine,
pre-write UPDATE-permission refusal/recovery, certificate-identity refusal/
recovery, observed real timeout/idle-after-rollback retry, and both DST events
with deliberately unusable candidate inputs. Original 432 reference prices and
FROZEN sentinel are checked for preservation.

Local 5 new + 8 config + 5 isolated TLS selector + 8 evidence-contract checks
and deterministic 18-file build passed. Native/full CI results are recorded
in the progress checkpoint after execution.

Only disposable CI credentials/certificates/data are used. No Railway service,
variable, volume, schedule, deployment, live archive, JWCD90, FROZEN or PR #2
is changed. The 18 recovered days remain reference-only without invented PK5
timestamps. Production still requires the real target contract/CA and privilege
assessment, authorized read-only archive differences, durable target storage,
single-writer handoff and explicit rollout/backout approval.

## Abrupt-process recovery acceptance

Two additional native cases execute the candidate ZIP in a separate process,
against a fresh guarded private TLS database, then send SIGKILL from test-only
instrumentation at an observed boundary. No fault selector or hook is shipped
in the candidate runtime.

- After the successful H12 INSERT, before COMMIT: the server must release the
  dead session and roll back both archives. Only then may a fresh process replay
  the preserved manifest and insert the complete 24-period day.
- After ingest returns from COMMIT, before the collector emits its JSON
  acknowledgement: the parent observes a killed process with no success output,
  but both archives contain the accepted day. Replaying the same manifest must
  insert zero rows and preserve every first-capture metadata field.

Both cases compare all immutable capture-file hashes, all 432 original
reference rows and the FROZEN sentinel. The second also compares the full
accepted target rows and evidence batch metadata before/after replay. Native
execution results are recorded in the progress checkpoint; syntax validation
alone is not process-crash acceptance.

Operationally, missing output after termination is not proof of rollback.
Stop the prior process and verify it has ended before resuming the exact durable
manifest. Preserve accepted rows and quarantine; do not recapture with invented
times or delete data to force replay. This tests process loss and PostgreSQL
session cleanup, not host power loss or a Railway volume durability guarantee.
