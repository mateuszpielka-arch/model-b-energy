# Isolated TLS scheduler and archive integration

The existing no-argument scheduler can now explicitly route the collector through
the verified-TLS transport and the prepared evidence/actual test contract. No
Railway service, production command, schedule, data or credentials are changed.
The new path still refuses nonloopback hosts/IPs and database names outside
fix1_shadow_test before connecting. Existing archive guards are unchanged.

## Explicit test settings

Retain all five strict flags equal to "1":
FIX1_KM1_WRITE_ISOLATED, FIX1_KM1_REQUIRE_APPEND_ONLY,
FIX1_KM1_PROJECT_LEGACY_TEST, FIX1_KM1_LEGACY_CONTRACT_TEST and
FIX1_KM1_EVIDENCE_CONTRACT_TEST. Also supply:

- FIX1_KM1_TLS_CONTRACT_TEST_FILE: absolute version-1 transport JSON path;
- FIX1_KM1_CANDIDATE_DSN: explicit disposable login credential input;
- FIX1_KM1_EVIDENCE_ROOT: existing private evidence directory.

Run the existing scheduler command or candidate ZIP with no arguments.
TLS mode uses only FIX1_KM1_CANDIDATE_DSN. FIX1_SHADOW_TEST_DSN and DATABASE_URL
are not fallbacks. Without the new selector, all previous behaviour remains.
The metadata checker conditionally requires the candidate DSN variable name
instead of the old test-DSN name, plus the selector/strict mode names; it never
consumes credential values or certifies production readiness.

The JSON contract and CA-pin rules are documented in
[KM1_TLS_TRANSPORT_CANDIDATE.md](KM1_TLS_TRANSPORT_CANDIDATE.md).
The isolated connector validates contract syntax and test endpoint binding
before opening a connection, then performs verified TLS/authenticated session
checks. The collector binds that idle connection to fix1_evidence, validates
SELECT/INSERT-only rights and the actual target contract, then ingests through
the existing manifest-wide transaction and lock-retry boundary.

## Outcomes and recovery

Successful/quarantined write results additionally identify
transport=VERIFIED_TLS_CONTRACT_TEST. Canonical and actual inserted counts,
sticky quarantine, accepted-capture metadata and commit diagnostics retain their
existing meanings. Capture mode retains its evidence lease; durable
manifest/fsync acknowledgement precedes transport/archive access.

A TLS failure reports phase=tls_transport, archive_outcome=NOT_ATTEMPTED and the
preserved manifest, without driver exception text or credential details.
A SQL error after write entry retains the existing UNCONFIRMED /
REPLAY_SAME_MANIFEST diagnostic. Resolve the cause and resume the same manifest:

```sh
python shadow_km1_collector.py --manifest /private/evidence/manifest.json \
  --write-test --require-append-only --project-legacy-test \
  --legacy-contract-test --evidence-contract-test \
  --tls-contract-test /private/km1/transport-contract.json
```

Do not redownload merely to obtain a new timestamp. Do not retry by weakening
TLS or supplying another broad writer. Backout in isolation is to stop the
candidate and retain raw evidence, accepted rows/metadata and quarantine.
After repair, reopen a verified session and use the preserved manifest.
No archive cleanup, UPDATE/DELETE, schema drop or production cutover is implied.

23h/25h scheduler refusal events are still persisted before HTTP, credential
parsing or TLS contract loading. They do not create price/PK5 observations or
invent a legacy hour mapping.

## Acceptance scope

Five local cases cover mode/credential/path pairing, preconnection remote-target
refusal, scheduler argument forwarding and conditional metadata validation.
Six native cases run the candidate ZIP outside the checkout with fixture HTTP
and disposable PostgreSQL16 TLS: insert/replay with first metadata retained;
H12 target rollback and offline recovery; partial-target sticky quarantine;
TLS hostname failure followed by same-manifest recovery; a real day-lock timeout
observed until the writer is idle after rollback before release/retry; and both
DST events with deliberately unusable TLS inputs. Original 432 reference prices
and FROZEN sentinel are checked for preservation.

[CI run 47524845311](https://github.com/mateuszpielka-arch/model-b-energy/actions/runs/47524845311)
passed for executable revision d013bcdf684b47f2a9ccbefe783393ea8473d1a1:
11 TLS scheduler tests (5 local + 6 native), 12 transport, 12 bootstrap,
17 prepared-ledger and 1073 full-suite tests, all OK. Build/upload succeeded for
the verified 18-file candidate in
[artifact 15934088962](https://github.com/mateuszpielka-arch/model-b-energy/actions/runs/47524845311/artifacts/15934088962).
Detailed timings and hashes are in the progress checkpoint.

This closes the isolated scheduler-to-TLS-to-archive wiring step. A reviewed
remote archive/session adapter, authorized live read-only difference report,
durable target storage/single-writer cutover and explicit approval are still
required before production. No production authorization is requested here.
