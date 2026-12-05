"""Outside-checkout scheduler -> TLS -> atomic archive, only in disposable isolation."""
from dataclasses import asdict, replace
import json
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic, sleep
import unittest

import test_km1_package as package
import test_km1_transport_postgres as transport
from shadow_ingest_manifest import load_batches
from shadow_km1_package import build_candidate


@unittest.skipUnless(transport.bootstrap.reconciliation.DSN, "explicit isolated PostgreSQL required")
class TLSSchedulerPostgresTests(unittest.TestCase):
    snapshot = transport.TransportPostgresTests.snapshot
    apply = transport.TransportPostgresTests.apply
    assert_original_data = transport.TransportPostgresTests.assert_original_data

    def setUp(self):
        transport.TransportPostgresTests.setUp(self)
        self.bundle = self.root / "candidate.pyz"
        build_candidate(package.ROOT, self.bundle, package.REVISION)
        self.evidence = self.root / "evidence"
        self.evidence.mkdir()
        self.contract_path = self.root / "contract.json"
        self.write_contract(self.contract)
        self.env = {**os.environ, "PYTHONPATH": "", "FIX1_KM1_CANDIDATE_DSN": self.dsn,
                    "FIX1_KM1_TLS_CONTRACT_TEST_FILE": str(self.contract_path),
                    "FIX1_KM1_EVIDENCE_ROOT": str(self.evidence),
                    **{name: "1" for name in ("FIX1_KM1_WRITE_ISOLATED", "FIX1_KM1_REQUIRE_APPEND_ONLY",
                        "FIX1_KM1_PROJECT_LEGACY_TEST", "FIX1_KM1_LEGACY_CONTRACT_TEST",
                        "FIX1_KM1_EVIDENCE_CONTRACT_TEST")}}
        self.env.pop("FIX1_SHADOW_TEST_DSN", None)  # Prove the old credential input is unnecessary.

    def write_contract(self, contract):
        self.contract_path.write_text(json.dumps({"version": 1, **asdict(contract)}))

    def counts(self):
        return tuple(self.admin.execute("SELECT count(*) FROM fix1_evidence." + table).fetchone()[0]
                     for table in ("batches", "prices", "quarantine")) + (
                     self.admin.execute("SELECT count(*) FROM actual.tge_fix1 WHERE delivery_date='2026-12-05'").fetchone()[0],)

    def invoke(self, *, manifest=None, instant="2026-12-04T11:00:00+01:00", release_day_lock=False):
        if manifest is None:
            command = [sys.executable, "-c", package.RUN_CANDIDATE, str(self.bundle), str(package.FIXTURE), instant]
        else:
            script = ("import sys; sys.path.insert(0,sys.argv[1]); "
                      "from shadow_km1_collector import main; raise SystemExit(main(sys.argv[2:]))")
            command = [sys.executable, "-c", script, str(self.bundle), "--manifest", str(manifest),
                       "--write-test", "--require-append-only", "--project-legacy-test",
                       "--legacy-contract-test", "--evidence-contract-test",
                       "--tls-contract-test", str(self.contract_path)]
        child = subprocess.Popen(command, cwd=self.root, env=self.env, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True)
        released, saw_waiter = False, False
        try:
            if release_day_lock:
                # Observe a genuine advisory-lock timeout, then release during
                # the collector's post-rollback retry delay (not a timing guess).
                deadline = monotonic() + 15
                while monotonic() < deadline and child.poll() is None:
                    self.admin.execute("SELECT pg_stat_clear_snapshot()")
                    waiting = self.admin.execute("""SELECT EXISTS(
                        SELECT 1 FROM pg_catalog.pg_locks AS pending_lock
                        JOIN pg_catalog.pg_stat_activity AS activity ON activity.pid=pending_lock.pid
                        WHERE pending_lock.locktype='advisory' AND NOT pending_lock.granted
                          AND activity.datname=%s AND activity.usename=%s
                          AND activity.application_name='km1-transport-candidate')""",
                        (self.database, self.writer)).fetchone()[0]
                    if waiting:
                        saw_waiter = True
                    elif saw_waiter:
                        idle = self.admin.execute("""SELECT EXISTS(
                            SELECT 1 FROM pg_catalog.pg_stat_activity
                            WHERE datname=%s AND usename=%s
                              AND application_name='km1-transport-candidate'
                              AND state='idle' AND xact_start IS NULL)""",
                            (self.database, self.writer)).fetchone()[0]
                        if idle:
                            self.assertEqual(self.counts(), (0, 0, 0, 0))
                            self.admin.execute("COMMIT")
                            released = True
                            break
                    sleep(0.01)
                self.assertTrue(saw_waiter and released, "Expected real lock timeout before TLS retry")
            stdout, stderr = child.communicate(timeout=30)
            self.assertIn(child.returncode, (0, 1, 2))
            result = json.loads(stderr if child.returncode == 1 else stdout)
            for secret in (self.password, "Traceback"):
                self.assertNotIn(secret, stdout + stderr)
            return child.returncode, result
        finally:
            if child.poll() is None:
                child.kill()
                child.communicate()
            if release_day_lock and not released:
                self.admin.execute("ROLLBACK")

    def test_packaged_scheduler_uses_tls_for_insert_and_replay_with_first_metadata_unchanged(self):
        code, first = self.invoke()
        self.assertEqual((code, first["transport"], first["canonical_schema"], first["legacy_target"]),
                         (0, "VERIFIED_TLS_CONTRACT_TEST", "fix1_evidence", "actual.tge_fix1"))
        self.assertEqual((first["canonical_inserted_periods"], first["legacy_inserted_periods"]), (24, 24))
        accepted = self.snapshot()
        code, replay = self.invoke()
        self.assertEqual((code, replay["canonical_inserted_periods"], replay["legacy_inserted_periods"]), (0, 0, 0))
        self.assertEqual(first["results"][0]["accepted_capture"], replay["results"][0]["accepted_capture"])
        self.assertEqual(self.snapshot(), accepted)
        self.assertEqual(self.counts(), (1, 24, 0, 24))
        self.assert_original_data()

    def test_target_h12_failure_rolls_back_both_archives_then_offline_tls_resume(self):
        self.admin.execute("""ALTER TABLE actual.tge_fix1 ADD CONSTRAINT tls_fail_h12
            CHECK(delivery_date<>'2026-12-05' OR hour<>12)""")
        code, failed = self.invoke()
        self.assertEqual((code, failed["phase"], failed["recovery_action"]), (1, "isolated_write", "REPLAY_SAME_MANIFEST"))
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        batch, _ = load_batches(failed["manifest"])[0]
        self.admin.execute("ALTER TABLE actual.tge_fix1 DROP CONSTRAINT tls_fail_h12")
        code, resumed = self.invoke(manifest=failed["manifest"])
        self.assertEqual((code, resumed["canonical_inserted_periods"], resumed["legacy_inserted_periods"]), (0, 24, 24))
        self.assertEqual(self.admin.execute("SELECT DISTINCT first_seen_at_utc FROM actual.tge_fix1 WHERE delivery_date='2026-12-05'").fetchall(),
                         [(batch.retrieved_at,)])
        self.assert_original_data()

    def test_partial_target_conflict_is_retained_and_quarantine_stays_blocking_over_tls(self):
        batch, _ = load_batches(package.FIXTURE / "manifest.json")[0]
        self.admin.execute("INSERT INTO actual.tge_fix1 VALUES(%s,12,123,%s,%s,%s,%s)",
                           (batch.delivery_date, batch.source_url, batch.retrieved_at, batch.retrieved_at, batch.raw_sha256))
        before = self.snapshot()
        code, blocked = self.invoke()
        self.assertEqual((code, blocked["status"]), (2, "BLOCKED_BY_QUARANTINE"))
        self.assertEqual(self.counts(), (1, 24, 1, 1))
        code, replay = self.invoke(manifest=blocked["manifest"])
        self.assertEqual((code, replay["results"][0]["scoring_blocked_by_quarantine"]), (2, True))
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.counts(), (1, 24, 1, 1))
        self.assert_original_data()

    def test_tls_failure_retains_manifest_without_writes_and_reuses_it_after_contract_fix(self):
        from psycopg.conninfo import make_conninfo
        # Both endpoints stay loopback, but the cert has no IPv6 ::1 identity.
        bad = replace(self.contract, host="::1")
        self.write_contract(bad)
        self.env["FIX1_KM1_CANDIDATE_DSN"] = make_conninfo(self.dsn, host="::1", hostaddr="127.0.0.1")
        code, failed = self.invoke()
        self.assertEqual((code, failed["phase"], failed["archive_outcome"]), (1, "tls_transport", "NOT_ATTEMPTED"))
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        batch, _ = load_batches(failed["manifest"])[0]
        self.write_contract(self.contract)
        self.env["FIX1_KM1_CANDIDATE_DSN"] = self.dsn
        code, resumed = self.invoke(manifest=failed["manifest"])
        self.assertEqual((code, resumed["transport"], resumed["legacy_inserted_periods"]), (0, "VERIFIED_TLS_CONTRACT_TEST", 24))
        self.assertEqual(self.admin.execute("SELECT retrieved_at FROM fix1_evidence.batches").fetchone()[0], batch.retrieved_at)
        self.assert_original_data()

    def test_real_day_lock_timeout_retries_whole_tls_scheduler_manifest_after_rollback(self):
        from datetime import date
        from psycopg import sql
        self.admin.execute(sql.SQL("ALTER ROLE {} SET lock_timeout='500ms'").format(sql.Identifier(self.writer)))
        self.admin.execute("BEGIN")
        self.admin.execute("SELECT pg_advisory_xact_lock(716101,%s)", (date(2026, 12, 5).toordinal(),))
        code, result = self.invoke(release_day_lock=True)
        self.assertEqual((code, result["lock_retries"], result["lock_retry_delays_seconds"]), (0, 1, [0.25]))
        self.assertEqual(self.counts(), (1, 24, 0, 24))
        self.assert_original_data()

    def test_23_and_25h_events_remain_durable_without_loading_tls_contract_or_credentials(self):
        self.env["FIX1_KM1_CANDIDATE_DSN"] = "must-not-parse"
        self.env["FIX1_KM1_TLS_CONTRACT_TEST_FILE"] = str(self.root / "missing.json")
        for instant, periods in (("2026-03-28T11:00:00+01:00", 23), ("2026-10-24T11:00:00+02:00", 25)):
            code, result = self.invoke(instant=instant)
            self.assertEqual((code, result["expected_periods"], result["archive_written"]), (2, periods, False))
            self.assertTrue(Path(result["event_file"]).is_file())
            self.assertEqual(self.counts(), (0, 0, 0, 0))
        self.assert_original_data()
