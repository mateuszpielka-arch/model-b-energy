# Read-only target preflight and 18-day price audit

shadow_km1_preflight.py is a source-checkout review tool. It is not a writer,
deployment, repair command or scheduler mode. It is intentionally not added to
the candidate ZIP's runtime closure; run it from the reviewed checkout with
the existing pinned candidate dependencies.

```sh
python shadow_km1_preflight.py \
  --contract /private/km1/transport-contract.json \
  --manifest tests/fixtures/km1_gap_prices_2026_11/manifest.json
```

Only FIX1_KM1_CANDIDATE_DSN supplies a credential. DATABASE_URL, the old test DSN
and candidate write-selector flags are ignored. Validate/authorize the actual
read target and private credential outside the repository. This task executes
the command only against disposable CI TLS fixtures, not a live archive.

## What is checked

1. Validate original reference HTML/CSV hashes, dates, source URLs and acquisition
   times before reading credentials. The existing price-only reconciliation
   accepts 1..31 standard 24h reference days; the recovered 18 days/432 prices
   do not gain any PK5 timestamps or model admission.
2. Verify the exact TLS/CA/host/IP/database/login contract. The explicit
   read_only=True connection option sets default_transaction_read_only=on and
   a 30s statement timeout in startup options, before the first session SQL.
   The connector verifies that default. No write-capable session is opened
   temporarily to establish the audit.
3. Reuse the existing price comparison in a bounded REPEATABLE READ, READ ONLY
   transaction, UTC, with a 30s local timeout and at most 25 rows/reference day
   plus one cardinality sentinel. Read only the reference dates and the target's
   date/hour/price columns, not PK5 or complete raw archive payloads.
4. On a separate startup-read-only connection, verify the existing candidate
   append-only identity/schema contract. This never repairs roles, grants,
   schemas or prices. A SELECT-only login or an unprepared evidence namespace
   can still yield a price comparison, with writer readiness BLOCKED.

The two connections are separate snapshots, not a lease for later writes.
The writer revalidates its own live contract on each run. A contract fingerprint
binds the report to canonical nonsecret contract fields without echoing target
identity or credential values.

## Results

- Exit 0 / READY_FOR_REVIEW: all reference prices match and writer contract
  checks pass. production_ready remains false; explicit approval and the
  storage/single-writer cutover review are still required.
- Exit 2 / BLOCKED: price differences/missing/invalid days or writer contract
  refusal. The price report is retained even when writer readiness fails.
- Exit 1 / FAILED: invalid reference/contract/credential input, transport or
  unexpected price-query/schema failure. Only phase and exception type are
  emitted; no driver exception text or DSN.

Every successful report identifies archive_written=false,
read_only_enforced=true and model_admission_performed=false. Reference evidence
retains its real acquisition times. This is a bounded comparison of known
reference days, not a claim about all history or 23/25h legacy mappings.

## Isolation acceptance

Five local cases cover validation order, no fallback, redaction, blocked writer
with retained price report, and strict boolean connection mode.
Six native cases use guarded fresh non-prefix private TLS fixtures: 432 exact
prices, READ ONLY blocking an otherwise permitted INSERT while preserving role
defaults, changed/missing hour/missing day reporting without repair, comparison
before evidence preparation, SELECT-only reader reporting, and source CLI
execution outside the checkout with sanitized TLS failure.

Tests compare full target rows, ACLs, role settings, sequence state and FROZEN
sentinel before/after. Only fixture setup deliberately changes price/permission
state for negative cases. Local new/pre-existing validation and deterministic
candidate build passed; native/full CI results follow in the checkpoint.

No live report is claimed by this document. To obtain one, supply a separately
authorized real TLS contract/CA and credential to this read-only command, or
use the existing bounded price-export reconciliation path when direct access
is unavailable. Do not recover production secrets for test fixtures.
