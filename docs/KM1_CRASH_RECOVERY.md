# KM1 crash recovery acceptance

This rehearsal uses only disposable loopback fix1_shadow_test databases,
a SELECT/INSERT-only scheduling login, the fixed km1_legacy_test projection,
and a shared private evidence root. No Railway process is interrupted.

tests/test_km1_crash_recovery.py invokes the no-argument scheduler in a child
process with the captured official fixture supplied at the HTTP boundary.
The child exits abruptly with os._exit(73) at two deterministic boundaries:

1. Both canonical and legacy-shaped rows have been inserted in the child's
   transaction, before the manifest transaction commits.
2. The manifest transaction has committed, before the collector emits its
   success result.

The child records its own database PID, counts and transaction state in a
test-only marker (no credentials). The parent verifies that PostgreSQL closes
that exact backend, uncommitted rows disappear in case 1, all committed rows
survive in case 2, the capture lease is released, and the same durable manifest
can be replayed offline. Case 1 inserts 24+24 once; case 2 replays with zero
insertions. A second replay changes neither archive. Both preserve evidence
bytes, acquisition timestamps and FROZEN/scoring sentinels. Hooks exist only
in tests; there is no runtime crash flag.

A third test injects a lost return confirmation after a real successful
transaction. The collector reports FAILED / UNCONFIRMED with
REPLAY_SAME_MANIFEST, retains the manifest, omits exception text/credentials
and does not automatically retry a connection error. Offline replay confirms
the already committed data without duplication.

## Collector diagnostic contract

- NOT_REQUESTED: validation/capture without isolated archive write mode.
- NOT_ATTEMPTED: isolated write requested but ingestion was not entered
  (for example failed source validation, permissions, or a busy capture lease).
- UNCONFIRMED: ingestion was entered but did not return a commit acknowledgement.
  This does **not** mean rollback or zero rows. Replay the exact retained
  manifest after resolving the failure, using the same restricted identity.
- COMMIT_ACKNOWLEDGED: ingestion returned after the transaction completed.
  Consult status and quarantine fields as well: committing quarantine does not
  admit a day for scoring.

archive_outcome is additive in collector JSON. Failures also include
recovery_action, set to REPLAY_SAME_MANIFEST only for UNCONFIRMED.
The bounded lock-timeout retries remain unchanged. No general connection-error
retry is added, because the commit outcome can be uncertain. Abrupt process
death can prevent any JSON from being emitted; the durable manifest and replay
protocol are the recovery source.

These are process/socket-loss tests, not a PostgreSQL host power-loss, storage
volume, production topology or live archive reconciliation certification.
23/25h still use explicit durable refusal before HTTP/database work.
The deployment and rollback gates in KM1_APPEND_ONLY_REHEARSAL.md and
KM1_DEPLOYMENT_PREFLIGHT.md remain open. No production cutover is authorized.
