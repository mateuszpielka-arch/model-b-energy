"""Contract-mode flags cannot turn the loopback adapter into production access."""
from contextlib import redirect_stdout, redirect_stderr
from datetime import date, datetime
from io import StringIO
import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from shadow_ingest_manifest import ingest_manifest
from shadow_km1_collector import main as collector
from shadow_km1_cron import main as cron
from shadow_km1_legacy_projection import (
    _relation, initialize_legacy_test, project_accepted_day, require_legacy_test_writer,
)


class ContractModeTests(unittest.TestCase):
    def test_contract_table_is_rejected_outside_guarded_loopback_before_any_sql(self):
        for dbname, host, address in (("production", "127.0.0.1", "127.0.0.1"),
                                       ("fix1_shadow_test_x", "db.example", "10.0.0.1")):
            conn = Mock(info=SimpleNamespace(dbname=dbname, host=host, hostaddr=address), autocommit=True)
            for operation in (initialize_legacy_test, require_legacy_test_writer,
                              lambda c, **kw: project_accepted_day(c, date(2026, 12, 5), **kw)):
                with self.subTest(db=dbname, operation=operation), self.assertRaises(ValueError):
                    operation(conn, contract_test=True)
                conn.execute.assert_not_called()
                conn.transaction.assert_not_called()

    def test_relation_selection_is_boolean_only_and_has_no_arbitrary_schema_input(self):
        conn = Mock(info=SimpleNamespace(dbname="fix1_shadow_test_x", host="127.0.0.1", hostaddr="127.0.0.1"),
                    autocommit=True)
        for flag in (1, "actual.tge_fix1", None):
            with self.subTest(flag=flag), self.assertRaises(ValueError):
                _relation(conn, flag)
        self.assertEqual(_relation(conn, False), "km1_legacy_test.tge_fix1")
        self.assertEqual(_relation(conn, True), "actual.tge_fix1")
        conn.execute.assert_not_called()

    def test_collector_requires_explicit_strict_projection_for_contract_mode(self):
        for args in (["--legacy-contract-test"],
                     ["--legacy-contract-test", "--project-legacy-test"],
                     ["--legacy-contract-test", "--project-legacy-test", "--write-test"]):
            with self.subTest(args=args), redirect_stderr(StringIO()), patch(
                "shadow_postgres_archive.connect_test_database"
            ) as connect:
                with self.assertRaises(SystemExit) as raised:
                    collector(["--manifest", "/not-read", *args])
                self.assertEqual(raised.exception.code, 2)
                connect.assert_not_called()

    def test_scheduler_rejects_unknown_or_unpaired_contract_flag_before_capture(self):
        for flag, projection in (("bad", "1"), ("1", "0")):
            with patch.dict(os.environ, {"FIX1_KM1_EVIDENCE_ROOT": "/unused",
                "FIX1_KM1_LEGACY_CONTRACT_TEST": flag, "FIX1_KM1_PROJECT_LEGACY_TEST": projection},
                clear=True), patch("shadow_km1_cron.accept") as accept, redirect_stdout(StringIO()) as out:
                self.assertEqual(cron(now=datetime.fromisoformat("2026-12-04T09:45:00+00:00")), 1)
                self.assertEqual(json.loads(out.getvalue())["reason"], "INVALID_LEGACY_CONTRACT_TEST_MODE")
                accept.assert_not_called()

    def test_manifest_api_rejects_unpaired_or_nonboolean_contract_selection(self):
        for options in (dict(legacy_contract_test=True),
                        dict(legacy_contract_test="actual", legacy_projection=True)):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, "Contract test"):
                ingest_manifest("/not-read", **options)
        with self.assertRaisesRegex(ValueError, "explicit isolated"):
            ingest_manifest("/not-read", legacy_projection=True, legacy_contract_test=True)


if __name__ == "__main__":
    unittest.main()
