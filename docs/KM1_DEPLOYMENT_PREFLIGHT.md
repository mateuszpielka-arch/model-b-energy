# KM1 deployment metadata preflight — 2026-12-05

Read-only Railway inspection of project model-b-energy, production environment,
service tge-collector. No variables, credentials, rows, configurations or deployments
were changed or read as values. get-service-config returned live configuration;
describe-service reported state live, no staged patch and no mounted volumes.

Observed:
- Start: `python tge_collector.py`.
- Cron: `*/15 * * * *`; restart policy NEVER; one sfo replica.
- Variable names: DATABASE_URL only.
- Mounted volumes: none.
- Latest deployment reported SUCCESS, created 2026-11-22T17:01:50.401Z.
- The metadata did not establish the deployed Git branch or commit.
- km1-readonly-audit exists, but inspection did not execute it or query archive
  rows. Its existence is not an archive reconciliation report.

## Repeatable check

```sh
python shadow_km1_config_preflight.py --snapshot docs/validation/km1_live_collector_config_2026-12-05.json
```

Expected exit 2 with KM1_ENTRYPOINT_REQUIRED, KM1_VARIABLE_NAMES_REQUIRED,
STRICT_ISOLATED_FLAGS_REQUIRED and LIVE_EVIDENCE_VOLUME_REQUIRED.
The snapshot contains allowlisted nonsecret collector metadata only.

For an isolated candidate, the checker requires the tested no-argument
`python shadow_km1_cron.py`, the existing 15-minute cadence (Warsaw seasonal
gating stays in Python), NEVER restart, one replica in one region, no staged
changes, all five KM1 variable names, three explicit isolated/append-only/
projection flags equal to "1", and an absolute evidence root inside a live
mounted volume. Supply only these nonsecret flags/path in candidateSettings;
never put a DSN or other variable values in a snapshot.

Exit 0 means ISOLATED_CONFIG_COMPLETE only. It always reports
production_ready=false and runtime_acceptance_required=true. It does not open
HTTP, Railway or PostgreSQL, test mount durability, inspect the DSN or privileges,
prove source revision, exclude another service writer, or authorize a cutover.
Malformed metadata returns sanitized exit 1. Config omissions return exit 2.
Unknown input fields are not echoed.

## Remaining acceptance

Existing isolated acceptance covers atomic canonical plus legacy-shaped writes,
restricted login, lock retry, immutable replay, conflict quarantine, evidence
fsync and explicit 23/25h refusal. Those results do not turn this live legacy
service into KM1. Real archive differences from the 18-day/432-price reference
remain unproduced; use the bounded read-only reconciliation command with an
authorized read-only connection or export. Do not recover secrets for tests.

Before any production approval: identify the exact deployed revision and all
writers/scoring consumers; resolve durable storage and the canonical archive
integration contract; complete runtime acceptance in the target topology and
the real read-only difference report. Apply the existing stop-new-writer,
restore-approved-command/revision/schedule rollback procedure without rewriting
accepted prices or clearing quarantine. No production approval is requested here.


## Optional isolated TLS scheduler selector

When candidateSettings contains FIX1_KM1_TLS_CONTRACT_TEST_FILE, require its
absolute nontraversing path, all strict evidence/actual test flags and that
variable name. In this explicit mode the required credential name is
FIX1_KM1_CANDIDATE_DSN instead of FIX1_SHADOW_TEST_DSN; there is no fallback.
Only names and the nonsecret contract path belong in this metadata snapshot.
The checker does not load the contract/CA, use credentials or certify transport.
See [KM1_TLS_SCHEDULER_REHEARSAL.md](KM1_TLS_SCHEDULER_REHEARSAL.md) for actual
native TLS acceptance. This addition describes code capability, not a new
observation or modification of live Railway configuration.


## Explicit candidate selection

For the separately paired candidate mode, metadata requires only these four
names: FIX1_KM1_EVIDENCE_ROOT, FIX1_KM1_CANDIDATE_DSN,
FIX1_KM1_WRITE_CANDIDATE and FIX1_KM1_CANDIDATE_CONTRACT_FILE.
candidateSettings must supply WRITE_CANDIDATE="1", an absolute nontraversing
contract file path and the evidence root. Isolated/test boolean modes must be
unset/"0" and the TLS test-file selector absent. All existing mount/topology/
command/cron/restart/staged-change checks still apply.
CANDIDATE_CONFIG_COMPLETE reports production_ready=false and
runtime_acceptance_required=true. It does not read the file, inspect a target,
use a credential or authorize a deployment. See
[KM1_EXPLICIT_CANDIDATE_COMMAND.md](KM1_EXPLICIT_CANDIDATE_COMMAND.md) for passed
native command acceptance and recovery/backout. This is code capability,
not a new observation or change of the live Railway configuration.
