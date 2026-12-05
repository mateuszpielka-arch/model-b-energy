"""Complete explicit candidate command in non-prefix disposable TLS databases."""
from dataclasses import asdict, replace
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
import signal
import shutil
from hashlib import sha256
from time import monotonic, sleep

import test_km1_archive_session_postgres as sessions
import test_km1_package as package
import test_km1_tls_scheduler_postgres as isolated
from shadow_ingest_manifest import load_batches
from shadow_km1_package import build_candidate


@unittest.skipUnless(sessions.reference.DSN, "explicit isolated PostgreSQL required")
class CandidateSchedulerPostgresTests(unittest.TestCase):
    snapshot = sessions.CandidateArchivePostgresTests.snapshot
    counts = sessions.CandidateArchivePostgresTests.counts
    assert_original = sessions.CandidateArchivePostgresTests.assert_original

    def setUp(self):
        sessions.CandidateArchivePostgresTests.setUp(self)
        self.bundle = self.root / "candidate.pyz"
        build_candidate(package.ROOT, self.bundle, package.REVISION)
        self.evidence = self.root / "evidence"
        self.evidence.mkdir()
        self.contract_path = self.root / "contract.json"
        self.write_contract(self.contract)
        self.env = {**os.environ, "PYTHONPATH": "", "FIX1_KM1_CANDIDATE_DSN": self.dsn,
                    "FIX1_KM1_CANDIDATE_CONTRACT_FILE": str(self.contract_path),
                    "FIX1_KM1_WRITE_CANDIDATE": "1", "FIX1_KM1_EVIDENCE_ROOT": str(self.evidence)}
        for name in ("FIX1_SHADOW_TEST_DSN", "FIX1_KM1_WRITE_ISOLATED", "FIX1_KM1_REQUIRE_APPEND_ONLY",
                     "FIX1_KM1_PROJECT_LEGACY_TEST", "FIX1_KM1_LEGACY_CONTRACT_TEST",
                     "FIX1_KM1_EVIDENCE_CONTRACT_TEST", "FIX1_KM1_TLS_CONTRACT_TEST_FILE"):
            self.env.pop(name, None)

    def write_contract(self, contract):
        self.contract_path.write_text(json.dumps({"version": 1, **asdict(contract)}))

    def invoke(self, *, manifest=None, instant="2026-12-04T11:00:00+01:00", release_day_lock=False):
        if manifest is None:
            # Reuse the real-lock observer and strict JSON subprocess harness.
            return isolated.TLSSchedulerPostgresTests.invoke(
                self, instant=instant, release_day_lock=release_day_lock)
        self.assertFalse(release_day_lock)
        script = ("import sys; sys.path.insert(0,sys.argv[1]); "
                  "from shadow_km1_collector import main; raise SystemExit(main(sys.argv[2:]))")
        command = [sys.executable, "-c", script, str(self.bundle), "--manifest", str(manifest),
                   "--write-candidate", "--candidate-contract", str(self.contract_path)]
        child = subprocess.run(command, cwd=self.root, env=self.env, capture_output=True, text=True, timeout=30)
        self.assertIn(child.returncode, (0, 1, 2))
        result = json.loads(child.stderr if child.returncode == 1 else child.stdout)
        for secret in (self.password, "Traceback"):
            self.assertNotIn(secret, child.stdout + child.stderr)
        return child.returncode, result

    def test_explicit_no_argument_candidate_scheduler_inserts_and_replays_both_archives(self):
        self.assertFalse(self.database.startswith("fix1_shadow_test"))
        code, first = self.invoke()
        self.assertEqual((code, first["transport"], first["canonical_schema"], first["legacy_target"]),
                         (0, "VERIFIED_CANDIDATE_ARCHIVE", "fix1_evidence", "actual.tge_fix1"))
        self.assertEqual((first["canonical_inserted_periods"], first["legacy_inserted_periods"]), (24, 24))
        accepted = self.snapshot()
        code, replay = self.invoke()
        self.assertEqual((code, replay["canonical_inserted_periods"], replay["legacy_inserted_periods"]), (0, 0, 0))
        self.assertEqual(first["results"][0]["accepted_capture"], replay["results"][0]["accepted_capture"])
        self.assertEqual(self.snapshot(), accepted)
        self.assertEqual(self.counts(), (1, 24, 0, 24))
        self.assert_original()

    def test_candidate_h12_failure_rolls_back_and_offline_command_reuses_first_capture(self):
        self.admin.execute("""ALTER TABLE actual.tge_fix1 ADD CONSTRAINT candidate_cli_h12
            CHECK(delivery_date<>'2026-12-05' OR hour<>12)""")
        code, failed = self.invoke()
        self.assertEqual((code, failed["phase"], failed["recovery_action"]), (1, "candidate_write", "REPLAY_SAME_MANIFEST"))
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        batch, _ = load_batches(failed["manifest"])[0]
        self.admin.execute("ALTER TABLE actual.tge_fix1 DROP CONSTRAINT candidate_cli_h12")
        code, resumed = self.invoke(manifest=failed["manifest"])
        self.assertEqual((code, resumed["canonical_inserted_periods"], resumed["legacy_inserted_periods"]), (0, 24, 24))
        self.assertEqual(self.admin.execute("SELECT DISTINCT first_seen_at_utc FROM actual.tge_fix1 WHERE delivery_date='2026-12-05'").fetchall(),
                         [(batch.retrieved_at,)])
        self.assert_original()

    def test_candidate_conflict_keeps_partial_target_and_blocks_replay_with_quarantine(self):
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
        self.assert_original()

    def test_candidate_permission_failure_is_prewrite_and_same_manifest_resumes_after_repair(self):
        from psycopg import sql
        self.admin.execute(sql.SQL("GRANT UPDATE ON actual.tge_fix1 TO {}").format(sql.Identifier(self.writer)))
        code, failed = self.invoke()
        self.assertEqual((code, failed["phase"], failed["archive_outcome"]), (1, "candidate_session", "NOT_ATTEMPTED"))
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        batch, _ = load_batches(failed["manifest"])[0]
        self.admin.execute(sql.SQL("REVOKE UPDATE ON actual.tge_fix1 FROM {}").format(sql.Identifier(self.writer)))
        code, resumed = self.invoke(manifest=failed["manifest"])
        self.assertEqual((code, resumed["legacy_inserted_periods"]), (0, 24))
        self.assertEqual(self.admin.execute("SELECT retrieved_at FROM fix1_evidence.batches").fetchone()[0], batch.retrieved_at)
        self.assert_original()

    def test_candidate_tls_failure_preserves_evidence_and_offline_recovery_does_not_redownload(self):
        from psycopg.conninfo import make_conninfo
        bad = replace(self.contract, host="wrong-certificate-name.invalid")
        self.write_contract(bad)
        self.env["FIX1_KM1_CANDIDATE_DSN"] = make_conninfo(self.dsn, host=bad.host, hostaddr=bad.hostaddr)
        code, failed = self.invoke()
        self.assertEqual((code, failed["phase"], failed["archive_outcome"]), (1, "candidate_session", "NOT_ATTEMPTED"))
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        batch, _ = load_batches(failed["manifest"])[0]
        self.write_contract(self.contract)
        self.env["FIX1_KM1_CANDIDATE_DSN"] = self.dsn
        code, resumed = self.invoke(manifest=failed["manifest"])
        self.assertEqual((code, resumed["transport"], resumed["legacy_inserted_periods"]), (0, "VERIFIED_CANDIDATE_ARCHIVE", 24))
        self.assertEqual(self.admin.execute("SELECT retrieved_at FROM fix1_evidence.batches").fetchone()[0], batch.retrieved_at)
        self.assert_original()

    def test_candidate_retries_observed_real_lock_timeout_only_after_rollback(self):
        from datetime import date
        from psycopg import sql
        self.admin.execute(sql.SQL("ALTER ROLE {} SET lock_timeout='500ms'").format(sql.Identifier(self.writer)))
        self.admin.execute("BEGIN")
        self.admin.execute("SELECT pg_advisory_xact_lock(716101,%s)", (date(2026, 12, 5).toordinal(),))
        code, result = self.invoke(release_day_lock=True)
        self.assertEqual((code, result["lock_retries"], result["lock_retry_delays_seconds"]), (0, 1, [0.25]))
        self.assertEqual(self.counts(), (1, 24, 0, 24))
        self.assert_original()

    def test_candidate_23_and_25h_events_precede_contract_and_credential_loading(self):
        self.env["FIX1_KM1_CANDIDATE_DSN"] = "must-not-parse"
        self.env["FIX1_KM1_CANDIDATE_CONTRACT_FILE"] = str(self.root / "missing.json")
        for instant, periods in (("2026-03-28T11:00:00+01:00", 23), ("2026-10-24T11:00:00+02:00", 25)):
            code, result = self.invoke(instant=instant)
            self.assertEqual((code, result["expected_periods"], result["archive_written"]), (2, periods, False))
            self.assertTrue(Path(result["event_file"]).is_file())
            self.assertEqual(self.counts(), (0, 0, 0, 0))
        self.assert_original()

    def invoke_killed_writer(self, boundary):
        """Test-only process fault; no fault hooks are shipped in the candidate."""
        capture = self.root / "preserved-capture"
        shutil.copytree(package.FIXTURE, capture)
        manifest = capture / "manifest.json"
        before = {str(p.relative_to(capture)): sha256(p.read_bytes()).hexdigest()
                  for p in capture.rglob("*") if p.is_file()}
        marker = self.root / "fault-boundary.json"
        script = r'''
import json, os, signal, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from shadow_km1_collector import main
import shadow_km1_collector as collector
import psycopg
mode, marker = sys.argv[2], Path(sys.argv[3])
def terminate(boundary):
    with marker.open('x') as out:
        json.dump({'boundary': boundary}, out)
        out.flush()
        os.fsync(out.fileno())
    os.kill(os.getpid(), signal.SIGKILL)
if mode == 'after_h12':
    original = psycopg.Cursor.execute
    def execute(self, query, params=None, *args, **kwargs):
        result = original(self, query, params, *args, **kwargs)
        if (isinstance(query, str) and query.startswith('INSERT INTO actual.tge_fix1 ')
                and params is not None and params[1] == 12):
            terminate('after_h12_before_commit')
        return result
    psycopg.Cursor.execute = execute
elif mode == 'after_commit':
    original = collector.ingest_manifest
    def ingest(*args, **kwargs):
        result = original(*args, **kwargs)
        if kwargs.get('conn') is not None:
            terminate('after_commit_before_collector_ack')
        return result
    collector.ingest_manifest = ingest
else:
    raise ValueError('Unknown test-only boundary')
raise SystemExit(main(sys.argv[4:]))
'''
        child = subprocess.run([sys.executable, "-c", script, str(self.bundle), boundary, str(marker),
                                "--manifest", str(manifest), "--write-candidate",
                                "--candidate-contract", str(self.contract_path)],
                               cwd=self.root, env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(child.returncode, -signal.SIGKILL, child.stderr)
        self.assertEqual(json.loads(marker.read_text())["boundary"],
                         "after_h12_before_commit" if boundary == "after_h12" else "after_commit_before_collector_ack")
        self.assertEqual(child.stdout, "")  # No success/commit acknowledgement escaped.
        self.assertEqual(child.stderr, "")
        after = {str(p.relative_to(capture)): sha256(p.read_bytes()).hexdigest()
                 for p in capture.rglob("*") if p.is_file()}
        self.assertEqual(after, before)
        return manifest

    def test_sigkill_after_h12_rolls_back_both_archives_and_replays_preserved_evidence(self):
        manifest = self.invoke_killed_writer("after_h12")
        # Connection teardown is asynchronous at the server. Wait for its
        # transaction to finish without running a replacement writer in parallel.
        deadline = monotonic() + 5
        while self.admin.execute("SELECT count(*) FROM pg_catalog.pg_stat_activity WHERE usename=%s",
                                 (self.writer,)).fetchone()[0]:
            self.assertLess(monotonic(), deadline)
            sleep(0.02)
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        self.assertEqual(self.snapshot(), self.before)
        code, result = self.invoke(manifest=manifest)
        self.assertEqual((code, result["canonical_inserted_periods"], result["legacy_inserted_periods"]), (0, 24, 24))
        self.assertEqual(self.counts(), (1, 24, 0, 24))
        self.assert_original()

    def test_sigkill_after_commit_replays_idempotently_without_replacing_first_metadata(self):
        manifest = self.invoke_killed_writer("after_commit")
        self.assertEqual(self.counts(), (1, 24, 0, 24))
        accepted = self.snapshot()
        metadata = self.admin.execute("SELECT * FROM fix1_evidence.batches").fetchall()
        code, result = self.invoke(manifest=manifest)
        self.assertEqual((code, result["canonical_inserted_periods"], result["legacy_inserted_periods"]), (0, 0, 0))
        self.assertEqual(self.counts(), (1, 24, 0, 24))
        self.assertEqual(self.snapshot(), accepted)
        self.assertEqual(self.admin.execute("SELECT * FROM fix1_evidence.batches").fetchall(), metadata)
        batch, _ = load_batches(manifest)[0]
        self.assertEqual(self.admin.execute("SELECT DISTINCT first_seen_at_utc FROM actual.tge_fix1 WHERE delivery_date=%s",
                                           (batch.delivery_date,)).fetchall(), [(batch.retrieved_at,)])
        self.assert_original()
