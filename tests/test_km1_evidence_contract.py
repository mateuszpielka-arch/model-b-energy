"""Explicit prepared-namespace opt-in, without database access or production secrets."""
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime
from io import StringIO
import json
import unittest
from unittest.mock import Mock, patch

from shadow_km1_bootstrap_plan import render_plan, schema_preflight_sql
from shadow_km1_collector import main as collector
from shadow_km1_cron import main as cron
from shadow_km1_config_preflight import assess
from shadow_postgres_archive import bind_evidence_contract_test, initialize


class EvidenceContractTests(unittest.TestCase):
    def test_runtime_preflight_is_exact_catalog_fragment_without_bootstrap_mutations(self):
        fragment = schema_preflight_sql("km1_owner_test")
        self.assertIn(fragment, render_plan("fix1_shadow_test", owner="km1_owner_test"))
        for keyword in ("CREATE ", "ALTER ", "DROP ", "GRANT ", "REVOKE ", "SET ROLE", "INSERT ", "UPDATE ", "DELETE "):
            self.assertNotIn(keyword, fragment.upper())
        for owner in ("postgres", "km1_bad;COMMIT", None):
            with self.assertRaises(ValueError):
                schema_preflight_sql(owner)

    def test_bound_session_still_rejects_remote_or_nonisolated_database(self):
        for database, host, address in (("production", "127.0.0.1", "127.0.0.1"),
                                         ("fix1_shadow_test", "remote", "127.0.0.1"),
                                         ("fix1_shadow_test", "localhost", "10.0.0.1")):
            conn = Mock(autocommit=True)
            conn.info.dbname, conn.info.host, conn.info.hostaddr = database, host, address
            with self.assertRaises(ValueError):
                bind_evidence_contract_test(conn)
            conn.execute.assert_not_called()

    def test_absent_prepared_namespace_refuses_instead_of_running_ddl(self):
        conn = Mock(autocommit=True)
        conn.info.dbname, conn.info.host, conn.info.hostaddr = "fix1_shadow_test", "localhost", "127.0.0.1"
        conn.info.transaction_status = 0
        conn.transaction.return_value.__enter__ = Mock()
        conn.transaction.return_value.__exit__ = Mock(return_value=False)
        conn.execute.return_value.fetchone.return_value = (False,)
        with self.assertRaises(ValueError):
            initialize(bind_evidence_contract_test(conn))
        self.assertEqual(conn.execute.call_count, 2)
        self.assertTrue(all("CREATE" not in call.args[0] for call in conn.execute.call_args_list))

    def test_binding_refuses_active_or_failed_transactions_without_session_sql(self):
        for status in (1, 2, 3, 4):
            conn = Mock(autocommit=True)
            conn.info.dbname, conn.info.host, conn.info.hostaddr = "fix1_shadow_test", "localhost", "127.0.0.1"
            conn.info.transaction_status = status
            with self.assertRaises(ValueError):
                bind_evidence_contract_test(conn)
            conn.execute.assert_not_called()

    def test_existing_binding_is_idempotent_inside_a_transaction(self):
        conn = Mock(autocommit=True)
        conn.info.dbname, conn.info.host, conn.info.hostaddr = "fix1_shadow_test", "localhost", "127.0.0.1"
        conn.info.transaction_status = 0
        bound = bind_evidence_contract_test(conn)
        conn.info.transaction_status = 2
        self.assertIs(bind_evidence_contract_test(bound), bound)
        self.assertEqual(conn.execute.call_count, 1)

    def test_cli_requires_explicit_actual_and_strict_write_flags_before_capture(self):
        with patch("shadow_km1_collector.capture") as capture, redirect_stderr(StringIO()):
            with self.assertRaises(SystemExit) as result:
                collector(["--capture", "2026-12-05", "--evidence-root", "/unused", "--evidence-contract-test"])
            self.assertEqual(result.exception.code, 2)
            capture.assert_not_called()

    def test_scheduler_rejects_unpaired_or_malformed_flag_before_collector(self):
        for flag in ("1", "yes"):
            output = StringIO()
            with patch.dict("os.environ", {"FIX1_KM1_EVIDENCE_ROOT": "/unused",
                                           "FIX1_KM1_EVIDENCE_CONTRACT_TEST": flag}, clear=True), \
                    patch("shadow_km1_cron.accept") as accept, redirect_stdout(output):
                self.assertEqual(cron(now=datetime.fromisoformat("2026-12-04T11:00:00+01:00")), 1)
            accept.assert_not_called()
            self.assertEqual(json.loads(output.getvalue())["reason"], "INVALID_EVIDENCE_CONTRACT_TEST_MODE")

    def test_metadata_preflight_requires_pairing_and_variable_name(self):
        snapshot = {"candidateSettings": {"FIX1_KM1_EVIDENCE_CONTRACT_TEST": "1"}, "variableNames": []}
        findings = assess(snapshot)["findings"]
        self.assertIn("EVIDENCE_REQUIRES_LEGACY_CONTRACT", findings)
        self.assertIn("EVIDENCE_CONTRACT_VARIABLE_REQUIRED", findings)
        snapshot["candidateSettings"]["FIX1_KM1_EVIDENCE_CONTRACT_TEST"] = "bad"
        self.assertIn("INVALID_EVIDENCE_CONTRACT_TEST_MODE", assess(snapshot)["findings"])
