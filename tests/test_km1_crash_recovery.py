"""Abrupt process loss around a real isolated KM1 transaction's commit.

Only a child created by this test exits abruptly. No Railway process is touched.
"""
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

import test_km1_integrated_projection as integration
from shadow_km1_collector import _capture_lease
from test_shadow_km1_collector import run_cli

CHILD = r"""
from datetime import datetime
import json
import os
from pathlib import Path
from unittest.mock import patch

import shadow_ingest_manifest as ingest
import shadow_km1_legacy_projection as projection
from shadow_km1_cron import main
from test_shadow_km1_cron import fixture_raw

root = Path(os.environ["FIX1_KM1_EVIDENCE_ROOT"])
stage = os.environ["KM1_TEST_CRASH_STAGE"]

def record_and_exit(conn):
    counts = [conn.execute("SELECT count(*) FROM " + table).fetchone()[0]
              for table in ("fix1_shadow_test.batches", "fix1_shadow_test.prices",
                            "fix1_shadow_test.quarantine", "km1_legacy_test.tge_fix1")]
    (root / "crash-marker.json").write_text(json.dumps({
        "stage": stage, "counts": counts, "backend_pid": conn.info.backend_pid,
        "transaction": conn.info.transaction_status.name,
    }))
    os._exit(73)

real_projection = projection.project_accepted_day
def before_commit(conn, day):
    real_projection(conn, day)
    record_and_exit(conn)

real_ingest = ingest._ingest_batches
def after_commit(batches, conn, **options):
    result = real_ingest(batches, conn, **options)
    if conn is None:
        return result  # Initial dry validation is not a commit boundary.
    record_and_exit(conn)

target = ("shadow_km1_legacy_projection.project_accepted_day" if stage == "before"
          else "shadow_ingest_manifest._ingest_batches")
with patch(target, side_effect=before_commit if stage == "before" else after_commit), patch(
    "tools.capture_tge_validation._fetch_session", return_value=(200, fixture_raw())
):
    raise SystemExit(main(now=datetime.fromisoformat("2026-12-04T09:45:00+00:00")))
"""


@unittest.skipUnless(integration.DSN, "explicit isolated PostgreSQL required")
class CrashRecoveryTests(unittest.TestCase):
    # Reuse provisioning helpers without inheriting/discovering the other tests twice.
    setUp = integration.IntegratedProjectionTests.setUp
    models = integration.IntegratedProjectionTests.models
    counts = integration.IntegratedProjectionTests.counts
    target = integration.IntegratedProjectionTests.target
    tick = integration.IntegratedProjectionTests.tick

    def _crash_then_resume(self, stage):
        env = dict(os.environ, KM1_TEST_CRASH_STAGE=stage)
        # Credentials stay in the inherited isolated-test environment, never argv/logs.
        env["PYTHONPATH"] = os.pathsep.join((str(Path(__file__).parent.resolve()),
                                          str(Path(__file__).resolve().parents[1])))
        child = subprocess.run([sys.executable, "-c", CHILD], env=env,
                               capture_output=True, text=True, timeout=30)
        self.assertEqual(child.returncode, 73, "Test child did not reach its crash boundary")
        self.assertEqual(child.stdout, "")
        self.assertEqual(child.stderr, "")
        marker = json.loads((Path(self.tmp.name) / "crash-marker.json").read_text())
        self.assertEqual(marker["counts"], [1, 24, 0, 24])
        self.assertEqual(marker["transaction"], "INTRANS" if stage == "before" else "IDLE")
        # Child socket close triggers backend rollback; wait on state, not a fixed sleep.
        deadline = time.monotonic() + 5
        while self.admin.execute(
            "SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE pid=%s)",
            (marker["backend_pid"],)
        ).fetchone()[0]:
            self.assertLess(time.monotonic(), deadline, "Test child backend did not disconnect")
            time.sleep(0.02)
        expected = (0, 0, 0, 0) if stage == "before" else (1, 24, 0, 24)
        self.assertEqual(self.counts(), expected)
        manifests = list(Path(self.tmp.name).glob("fix1-*/manifest.json"))
        self.assertEqual(len(manifests), 1)
        manifest = manifests[0]
        before = {p.name: p.read_bytes() for p in manifest.parent.iterdir() if p.is_file()}
        metadata = json.loads(before["manifest.json"])["entries"][0]
        accepted_before = self.target()
        with _capture_lease(self.tmp.name) as acquired:
            self.assertTrue(acquired, "A dead collector must release its capture lease")
        with patch("tools.capture_tge_validation._fetch_session") as fetch:
            first_status = "INSERT" if stage == "before" else "REPLAY"
            for status, inserted in ((first_status, 24 if stage == "before" else 0), ("REPLAY", 0)):
                code, result = run_cli("--manifest", manifest, "--write-test",
                                       "--require-append-only", "--project-legacy-test")
                self.assertEqual((code, result["days_by_status"], result["inserted_periods"],
                                  result["legacy_inserted_periods"]),
                                 (0, {status: 1}, inserted, inserted))
                self.assertEqual(result["archive_outcome"], "COMMIT_ACKNOWLEDGED")
            fetch.assert_not_called()
        self.assertEqual(self.counts(), (1, 24, 0, 24))
        self.assertEqual(self.target()[0][5], datetime.fromisoformat(metadata["retrieved_at_utc"]))
        if stage == "after":
            self.assertEqual(self.target(), accepted_before)
        self.assertEqual({p.name: p.read_bytes() for p in manifest.parent.iterdir() if p.is_file()}, before)
        self.assertEqual(self.models(), self.models_before)

    def test_process_loss_after_both_inserts_before_commit_rolls_back_and_resumes(self):
        self._crash_then_resume("before")

    def test_process_loss_after_commit_before_result_replays_without_duplicate_rows(self):
        self._crash_then_resume("after")

    def test_exception_after_commit_reports_unconfirmed_and_same_manifest_replays(self):
        import shadow_km1_collector as collector
        real_ingest = collector.ingest_manifest
        def lose_confirmation(manifest, **options):
            result = real_ingest(manifest, **options)
            if options.get("conn") is not None:
                raise ConnectionError("secret-test-error-must-not-be-logged")
            return result
        with patch("tools.capture_tge_validation._fetch_session", return_value=(200, self.raw)), patch(
            "shadow_km1_collector.ingest_manifest", side_effect=lose_confirmation
        ):
            code, failed = self.tick()
        self.assertEqual((code, failed["phase"], failed["archive_outcome"], failed["recovery_action"]),
                         (1, "isolated_write", "UNCONFIRMED", "REPLAY_SAME_MANIFEST"))
        self.assertNotIn("secret-test-error", json.dumps(failed))
        self.assertEqual(failed["lock_retries"], 0)
        self.assertEqual(self.counts(), (1, 24, 0, 24))
        before = self.target()
        with patch("tools.capture_tge_validation._fetch_session") as fetch:
            code, replay = run_cli("--manifest", failed["manifest"], "--write-test",
                                   "--require-append-only", "--project-legacy-test")
            fetch.assert_not_called()
        self.assertEqual((code, replay["days_by_status"], replay["inserted_periods"],
                          replay["legacy_inserted_periods"]), (0, {"REPLAY": 1}, 0, 0))
        self.assertEqual(self.target(), before)
        self.assertEqual(self.models(), self.models_before)


if __name__ == "__main__":
    unittest.main()
