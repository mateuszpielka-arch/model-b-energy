# KM1 collector acceptance

The production service still executes the legacy collector. This change is
isolated: no service deployment and no production writes. This command wraps
the existing capture, independent column extraction, manifest verification
and isolated PostgreSQL archive in one entry point; no new parsing logic.

```sh
python shadow_km1_collector.py --capture 2026-11-23 --evidence-root /tmp
python shadow_km1_collector.py --manifest tests/fixtures/km1_gap_prices_2026_11/manifest.json
# With an existing disposable loopback fix1_shadow_test database only:
python shadow_km1_collector.py --manifest tests/fixtures/km1_gap_prices_2026_11/manifest.json --write-test
```

Exit 0: evidence validated and, in explicit test mode, accepted or replayed.
Exit 1: phase failed; no unverified prices were written.
Exit 2: the isolated archive quarantined conflicting evidence or detected an
existing quarantine; do not score or promote that date. Retain the manifest
and files; replay them to reproduce, not a new download standing in for them.
The XPath comparison uses a different extractor on the same official HTML,
not a separate publication. `DATABASE_URL` is never read by this command.

The new fixture preserves 432 actual prices for 5–19, 23, 29 and 30 November
(24 each) with original HTML, independent extraction, raw and CSV hashes, and
real acquisition timestamps. It does not create missing pre-cutoff PK5
captures, prove production archive completeness, or close those dates for
a time-valid backtest. The archived TGE source must not be overwritten.

Before requesting a production cutover: test the actual deployment entry
point on isolated PostgreSQL with the scheduling identity and least-privilege
credentials; verify daylight-saving days or configure explicit quarantine
rather than truncating them; reconcile the old archive with a read-only
difference manifest; confirm monitored replay/conflict behaviour and plan
a rollback of the service without rewriting accepted rows. Only the
user-approved production cutover may alter Railway. Do not block testing the
collector on having a complete 30/60/90-day model-comparison dataset.


The strict scheduling-login rehearsal, tested privilege contract, remaining gates
and rollback procedure are documented in [KM1_APPEND_ONLY_REHEARSAL.md](KM1_APPEND_ONLY_REHEARSAL.md).
Enable `FIX1_KM1_REQUIRE_APPEND_ONLY=1` together with isolated write mode for
this acceptance; the compatibility write mode alone does not certify permissions.


Lock-contention acceptance now covers real PostgreSQL locks through the
restricted scheduler login, including exhausted retries and offline resume.
Collector JSON reports `lock_retries`, `lock_retry_delays_seconds`, and the
preserved `manifest` on write failure. Resume that same manifest after resolving
the error; do not replace its acquisition timestamps with a new download.


Unsupported 23h/25h dates now retain a private atomic `event.json` below the
configured evidence root before scheduler exit 2. Failure to retain/sync this
event returns exit 1 / `DST_EVENT_NOT_PERSISTED`; it never opens HTTP or the
archive. These files are refusal events, not price/PK5 captures or database
quarantine. See the durable-calendar-event contract in the rehearsal document.


Capture mode now excludes overlapping cooperating processes sharing one local
evidence root. An active lease produces exit 0 / SKIPPED /
COLLECTOR_ALREADY_RUNNING before HTTP/DB; it does not certify an archived day.
The lease spans the isolated transaction and is released on process death.
See the rehearsal document for topology limits and the source-level integration
comparison with the unchanged legacy collector/scoring path.


The price-only read-only reconciliation entry point now validates the complete
TGE manifest/HTML/CSV before connecting and reports missing, invalid and differing
legacy archive prices without repair. See [KM1_ARCHIVE_RECONCILIATION.md](KM1_ARCHIVE_RECONCILIATION.md).
Its isolated tests do not constitute a live archive difference report.


Capture and explicit isolated writes now require successful evidence file and
directory fsync acknowledgement before opening PostgreSQL. Failure reports
phase evidence_durability and retains the manifest for offline retry. Offline
dry-run validation stays read-only and does not request fsync. See the evidence
durability contract in KM1_APPEND_ONLY_REHEARSAL.md; this is not a production
volume or power-loss certification.


An isolated legacy-column projection API now targets only
km1_legacy_test.tge_fix1 from a previously accepted canonical SHADOW day.
See [KM1_LEGACY_COMPATIBILITY.md](KM1_LEGACY_COMPATIBILITY.md) for privileges,
atomicity/conflict behaviour and integration limits. It is not wired into the
scheduler or enabled against the existing actual archive.


The opt-in FIX1_KM1_PROJECT_LEGACY_TEST=1 / --project-legacy-test mode now wires
the fixed test projection through the scheduler and collector. Both writes
share one manifest transaction and retry boundary; strict isolated-write mode
is required. See KM1_LEGACY_COMPATIBILITY.md for separate row counts, forensic
quarantine semantics and remaining production integration gates.


Legacy-test mode now checks the exact target column/NUMERIC/key contract,
ordinary-table status and absence of active user triggers, rules and RLS before
canonical writes, then rechecks under a transaction table lock. A mismatched
provisioned table is rejected rather than auto-migrated. See the target-schema
preflight section of KM1_LEGACY_COMPATIBILITY.md.


Read-only live Railway metadata and the isolated-candidate configuration checker
are documented in [KM1_DEPLOYMENT_PREFLIGHT.md](KM1_DEPLOYMENT_PREFLIGHT.md).
The live legacy collector has no mounted evidence volume or KM1 variable names;
metadata preflight never certifies production readiness or runtime privileges.


Process loss before/after commit and uncertain write confirmations now have an
explicit isolated recovery rehearsal. See [KM1_CRASH_RECOVERY.md](KM1_CRASH_RECOVERY.md)
for the additive archive_outcome diagnostic and same-manifest replay protocol.
FAILED alone must never be interpreted as proof that no rows committed.


The archive-difference path now also accepts a bounded explicit price export,
without opening a database. See [KM1_EXPORT_RECONCILIATION.md](KM1_EXPORT_RECONCILIATION.md).
The supplied SQL is exercised with a SELECT-only login in isolation; a real
authorized archive export/report is still outstanding.


The collector now has a fixed-source standalone Python candidate build and
outside-checkout scheduler acceptance. See [KM1_ISOLATED_CANDIDATE.md](KM1_ISOLATED_CANDIDATE.md)
for Git/hash verification, pinned test dependencies, CI artifact and runtime/
backout limits. This remains an isolated package, not a production adapter.


The optional legacy-contract-test mode now carries the actual.tge_fix1 name
through the standalone scheduler package, exclusively in guarded disposable
loopback databases. The default clone target and production remain unchanged.
See [KM1_ACTUAL_CONTRACT_REHEARSAL.md](KM1_ACTUAL_CONTRACT_REHEARSAL.md).


A separate review-only database bootstrap generator now prepares a proposed
fix1_evidence namespace and SELECT/INSERT-only login contract. See
[KM1_BOOTSTRAP_PLAN.md](KM1_BOOTSTRAP_PLAN.md). It is executed only in disposable
isolation tests. An explicit guarded runtime mapping is described in
[KM1_EVIDENCE_CONTRACT_REHEARSAL.md](KM1_EVIDENCE_CONTRACT_REHEARSAL.md);
nothing is applied to Railway or the existing archive.


A separate verified-TLS transport candidate and read-only probe now require an
explicit target/CA contract and dedicated credential input; see
[KM1_TLS_TRANSPORT_CANDIDATE.md](KM1_TLS_TRANSPORT_CANDIDATE.md).
Native isolated TLS insert/replay and negative handshake acceptance passed.
The default scheduler/loopback archive guard is unchanged; production session
binding and scheduler wiring remain separate work, not an implied cutover.


The explicit --tls-contract-test / FIX1_KM1_TLS_CONTRACT_TEST_FILE selector now
connects the scheduler/collector through verified TLS to the existing isolated
atomic evidence/actual path. See
[KM1_TLS_SCHEDULER_REHEARSAL.md](KM1_TLS_SCHEDULER_REHEARSAL.md) for all strict
flags, credential selection, outcome/recovery and the passed native acceptance.
Default and remote-target guards remain unchanged; this is not a production
cutover or permission to write an existing live archive.


An explicit candidate archive-session factory now binds a reviewed TLS identity
to the fixed prepared evidence/actual append-only contract without relying on a
test database prefix. See
[KM1_CANDIDATE_ARCHIVE_SESSION.md](KM1_CANDIDATE_ARCHIVE_SESSION.md) for admission,
native proof in a non-prefix disposable TLS database and remaining release
gates. Existing raw/test guards and CLI/scheduler selection are unchanged; the
candidate API is not automatically used against a live archive.


The separately paired candidate collector/scheduler mode now uses the verified
archive-session API without test-name-prefix dependence; see
[KM1_EXPLICIT_CANDIDATE_COMMAND.md](KM1_EXPLICIT_CANDIDATE_COMMAND.md).
Its complete command passed isolated native acceptance (including rollback,
retry, quarantine, permission/TLS refusal and 23/25h events) and full regression.
This completes the candidate command's isolated acceptance, not live target
validation or production cutover. No Railway configuration was applied.
