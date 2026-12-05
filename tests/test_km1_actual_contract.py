"""Rehearse the actual.tge_fix1 contract only inside disposable loopback databases."""
from datetime import datetime
import json
import os
from pathlib import Path
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

import test_km1_integrated_projection as integration
from shadow_km1_legacy_projection import initialize_legacy_test
from shadow_km1_reconcile import reconcile_manifest
from shadow_postgres_archive import connect_test_database
from shadow_readonly_audit import connect_readonly
from test_shadow_km1_collector import run_cli


@unittest.skipUnless(integration.DSN, "explicit isolated PostgreSQL required")
class ActualContractTests(unittest.TestCase):
    models = integration.IntegratedProjectionTests.models
    tick = integration.IntegratedProjectionTests.tick

    def setUp(self):
        integration.IntegratedProjectionTests.setUp(self)
        from psycopg import sql
        initialize_legacy_test(self.admin, contract_test=True)
        self.admin.execute(sql.SQL("GRANT USAGE ON SCHEMA actual TO {}").format(sql.Identifier(self.role)))
        self.admin.execute(sql.SQL("GRANT SELECT, INSERT ON actual.tge_fix1 TO {}").format(sql.Identifier(self.role)))
        mode = patch.dict(os.environ, {"FIX1_KM1_LEGACY_CONTRACT_TEST": "1"})
        mode.start()
        self.addCleanup(mode.stop)

    def counts(self):
        return tuple(self.admin.execute("SELECT count(*) FROM " + name).fetchone()[0] for name in (
            "fix1_shadow_test.batches", "fix1_shadow_test.prices", "fix1_shadow_test.quarantine", "actual.tge_fix1"))

    def target(self):
        return self.admin.execute("SELECT * FROM actual.tge_fix1 ORDER BY delivery_date,hour").fetchall()

    def assert_other_targets_untouched(self):
        self.assertEqual(self.admin.execute("SELECT count(*) FROM km1_legacy_test.tge_fix1").fetchone()[0], 0)
        self.assertEqual(self.models(), self.models_before)

    def resume(self, manifest):
        return run_cli("--manifest", manifest, "--write-test", "--require-append-only",
                       "--project-legacy-test", "--legacy-contract-test")

    def test_scheduler_appends_then_replays_actual_contract_and_readonly_consumer_matches(self):
        from psycopg.errors import InsufficientPrivilege
        import test_km1_package as package
        with TemporaryDirectory() as root:
            root = Path(root)
            bundle = root / "contract.pyz"
            package.build_candidate(package.ROOT, bundle, package.REVISION)
            code, first = package.invoke(bundle, root, self.tmp.name, "2026-12-04T09:45:00+00:00")
            self.assertEqual((code, first["legacy_target"], first["legacy_inserted_periods"]),
                             (0, "actual.tge_fix1", 24))
            before = self.target()
            code, replay = package.invoke(bundle, root, self.tmp.name, "2026-12-04T10:00:00+00:00")
        self.assertEqual((code, replay["days_by_status"], replay["inserted_periods"],
                          replay["legacy_inserted_periods"]), (0, {"REPLAY": 1}, 0, 0))
        self.assertEqual(self.counts(), (1, 24, 0, 24))
        self.assertEqual(self.target(), before)
        with connect_test_database(self.writer_dsn) as writer:
            for statement in ("UPDATE actual.tge_fix1 SET price_pln_mwh=price_pln_mwh",
                              "DELETE FROM actual.tge_fix1", "TRUNCATE actual.tge_fix1"):
                with self.assertRaises(InsufficientPrivilege):
                    writer.execute(statement)
        with connect_readonly(self.writer_dsn) as reader:
            report = reconcile_manifest(reader, first["manifest"])
        self.assertEqual((report["status"], report["reference_periods"], report["archive_rows"]), ("MATCH", 24, 24))
        self.assertTrue(report["transaction_read_only"])
        self.assertEqual(self.target(), before)
        self.assert_other_targets_untouched()

    def test_actual_contract_sql_failure_rolls_back_both_and_exact_manifest_resumes(self):
        self.admin.execute("ALTER TABLE actual.tge_fix1 ADD CONSTRAINT reject_h12 CHECK(hour <> 12)")
        with patch("tools.capture_tge_validation._fetch_session", return_value=(200, self.raw)), self.assertNoLogs("psycopg", level="WARNING"):
            code, failed = self.tick()
        self.assertEqual((code, failed["phase"], failed["error_type"]), (1, "isolated_write", "CheckViolation"))
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        manifest = Path(failed["manifest"])
        before = {p.name: p.read_bytes() for p in manifest.parent.iterdir() if p.is_file()}
        self.admin.execute("ALTER TABLE actual.tge_fix1 DROP CONSTRAINT reject_h12")
        with patch("tools.capture_tge_validation._fetch_session") as fetch:
            code, first = self.resume(manifest)
            self.assertEqual((code, first["legacy_target"], first["legacy_inserted_periods"]), (0, "actual.tge_fix1", 24))
            code, replay = self.resume(manifest)
            self.assertEqual((code, replay["legacy_inserted_periods"]), (0, 0))
            fetch.assert_not_called()
        self.assertEqual({p.name: p.read_bytes() for p in manifest.parent.iterdir() if p.is_file()}, before)
        metadata = json.loads(before["manifest.json"])["entries"][0]
        self.assertEqual(self.target()[0][5], datetime.fromisoformat(metadata["retrieved_at_utc"]))
        self.assert_other_targets_untouched()

    def test_canonical_constraint_failure_has_one_sanitized_result_and_no_partial_target(self):
        self.admin.execute("ALTER TABLE fix1_shadow_test.prices ADD CONSTRAINT reject_all CHECK(false) NOT VALID")
        with patch("tools.capture_tge_validation._fetch_session", return_value=(200, self.raw)), self.assertNoLogs("psycopg", level="WARNING"):
            code, failed = self.tick()
        self.assertEqual((code, failed["phase"], failed["error_type"]), (1, "isolated_write", "CheckViolation"))
        self.assertEqual(failed["archive_outcome"], "UNCONFIRMED")
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        self.admin.execute("ALTER TABLE fix1_shadow_test.prices DROP CONSTRAINT reject_all")
        with patch("tools.capture_tge_validation._fetch_session") as fetch:
            code, result = self.resume(failed["manifest"])
            fetch.assert_not_called()
        self.assertEqual((code, result["inserted_periods"], result["legacy_inserted_periods"]), (0, 24, 24))
        self.assert_other_targets_untouched()

    def test_existing_partial_actual_prices_are_retained_with_sticky_quarantine(self):
        self.admin.execute("""INSERT INTO actual.tge_fix1 VALUES(
            DATE '2026-12-05',1,999,'https://tge.pl/energia-elektryczna-rdn',
            TIMESTAMPTZ '2026-12-04 11:00:00+00',TIMESTAMPTZ '2026-12-04 11:00:00+00','old')""")
        before = self.target()
        with patch("tools.capture_tge_validation._fetch_session", return_value=(200, self.raw)):
            for _ in range(2):
                code, result = self.tick()
                self.assertEqual((code, result["status"], result["legacy_target"]), (2, "BLOCKED_BY_QUARANTINE", "actual.tge_fix1"))
                self.assertTrue(result["results"][0]["scoring_blocked_by_quarantine"])
                self.assertIsNone(result["results"][0]["accepted_capture"])
        self.assertEqual(self.counts(), (1, 24, 1, 1))
        self.assertEqual(self.target(), before)
        self.assert_other_targets_untouched()

    def test_actual_update_privilege_is_rejected_before_canonical_write(self):
        from psycopg import sql
        self.admin.execute(sql.SQL("GRANT UPDATE(price_pln_mwh) ON actual.tge_fix1 TO {}").format(sql.Identifier(self.role)))
        with patch("tools.capture_tge_validation._fetch_session", return_value=(200, self.raw)):
            code, failed = self.tick()
        self.assertEqual((code, failed["phase"], failed["error_type"]), (1, "writer_permissions", "ValueError"))
        self.assertEqual(failed["archive_outcome"], "NOT_ATTEMPTED")
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        self.assert_other_targets_untouched()

    def test_same_actual_prices_with_different_original_metadata_are_not_silently_adopted(self):
        with patch("tools.capture_tge_validation._fetch_session", return_value=(200, self.raw)):
            code, first = self.tick()
        self.assertEqual(code, 0)
        self.admin.execute("UPDATE actual.tge_fix1 SET first_seen_at_utc=first_seen_at_utc-interval '1 hour'")
        before = self.target()
        code, result = self.resume(first["manifest"])
        self.assertEqual((code, result["legacy_inserted_periods"]), (2, 0))
        self.assertEqual(self.counts(), (1, 24, 1, 24))
        self.assertEqual(self.target(), before)
        self.assert_other_targets_untouched()


if __name__ == "__main__":
    unittest.main()
