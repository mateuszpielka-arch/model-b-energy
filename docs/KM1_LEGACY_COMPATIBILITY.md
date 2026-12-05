# KM1 legacy-column compatibility rehearsal

The new shadow_km1_legacy_projection.py is an isolated API prototype, not an
enabled production adapter or replacement scheduler command. Its fixed target
is km1_legacy_test.tge_fix1, never actual.tge_fix1. Both provisioning and runtime
require the existing explicit loopback fix1_shadow_test* database guard.

Provision the test schema separately with an administrator:
initialize_legacy_test(conn). The runtime project_accepted_day(conn, day)
requires the same append-only non-owner privileges on the canonical SHADOW
ledger plus SELECT/INSERT and schema USAGE on the compatibility table. It
rejects mutation/ownership/schema-CREATE privileges; it performs no DDL.

Only a complete single-batch accepted 24h day can be projected. The adapter
rebuilds/revalidates its batch from stored original HTML, prices, URL, parser,
hashes and capture time before using it. Existing quarantine blocks projection.
It takes the same READ COMMITTED delivery-day advisory lock as the canonical
archive. DST dates are refused rather than mapped to 24 labels.

| Target state | Result | Mutation |
| --- | --- | --- |
| Empty day | INSERT / 24 | Complete 24 rows in one transaction |
| Exact prices and metadata | REPLAY / 0 | Existing target rows retained |
| Partial/differing target | QUARANTINE / 0 | Target retained; source day marked with LEGACY_COMPATIBILITY_CONFLICT |
| Invalid/incomplete canonical source | Error | No target publication |
| SQL failure mid-insert | Error | Entire new projection rolled back |

The legacy column layout is copied from the repository's tge_collector.py:
delivery_date, hour, NUMERIC(12,4) price, source_url, first_seen_at_utc,
retrieved_at_utc and raw_hash. For this test mapping both timestamps retain
the accepted source's actual capture completion; replay does not replace them
with the time of projection or a later capture. This does not reinterpret or
rewrite the live archive's existing first-seen timestamps.

Values outside NUMERIC(12,4), or values requiring rounding, are refused before
insertion. Raw bytes remain in the canonical ledger. The function relies on
the canonical ledger's previously verified reference hash; it does not
fabricate new CSV provenance or admit data to model training.

Tests use fresh disposable loopback databases, a restricted LOGIN, the actual
legacy column definitions and protected FROZEN/score sentinels. They exercise
INSERT/REPLAY, denied UPDATE/DELETE/TRUNCATE, whole-day rollback after a mid-day
constraint failure, sticky quarantine without price repair, corrupt/partial
source rejection, exact four-decimal prices and overflow refusal. Controlled
overflow/four-decimal inputs are test modifications, not genuine TGE captures.

This step does not wire projection into shadow_km1_cron.py or touch the live
archive. Canonical capture and compatibility projection are separate API
operations in this prototype; a future entry-point integration must review
their transaction boundary, initial-state reconciliation, source/time semantics,
monitored failure behaviour and the existing scoring contract. A real read-only
archive difference report and approved target environment remain KM1 gates.
Do not request a production cutover based solely on these isolated tests.
