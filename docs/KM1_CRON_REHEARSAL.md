# KM1 scheduled acceptance run, test only

The pinned Railway production deployment (59f5cceed5dfa7df5da64ab01e0070ac49de2a09)
runs `python tge_collector.py` every 15 minutes. Its parser already validates
Fixing I headers and its inserts do not overwrite existing prices. The production
gap is the newer evidence and reconciliation path, not missing header validation.
Do not replace the Railway command with this rehearsal.

Run `python shadow_km1_cron.py` without arguments. Set an existing
`FIX1_KM1_EVIDENCE_ROOT` to retain each attempt separately. Default dry run does
not connect to a database. Writes require `FIX1_KM1_WRITE_ISOLATED=1` and an
explicit loopback `FIX1_SHADOW_TEST_DSN`. This code never reads `DATABASE_URL`.
It starts attempts no earlier than 10:35 Warsaw for tomorrow's delivery.
A 23/25-hour day is explicitly quarantined in the scheduler output, with
exit 2 and no DB or capture access. This is not a permanent quarantine
table record or support for ingesting nonstandard days.

Before production, require the archive difference report under a read-only
identity, staging credential checks, a durable quarantine path, and a rollback
of the deployment only. No live service or archive was changed by the rehearsal.
