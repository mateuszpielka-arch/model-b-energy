"""Review-only target command cannot mutate or silently fall back to another DSN."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
import unittest
from unittest.mock import MagicMock, patch

from shadow_km1_preflight import _run_checks, main
from shadow_km1_transport import TransportContract, connect_archive_session, connect_transport
from test_km1_transport import mapping


class TargetPreflightTests(unittest.TestCase):
    def test_reference_validation_precedes_contract_and_connection(self):
        error = StringIO()
        with patch("shadow_km1_preflight.load_reference", side_effect=ValueError("invalid evidence")), \
                patch("shadow_km1_preflight.load_contract") as contract, \
                patch("shadow_km1_preflight._run_checks") as checks, redirect_stderr(error):
            self.assertEqual(main(["--contract", "/unused", "--manifest", "/bad"]), 1)
            contract.assert_not_called()
            checks.assert_not_called()
        self.assertEqual(json.loads(error.getvalue())["phase"], "reference_validation")

    def test_missing_candidate_credential_has_no_test_or_production_fallback(self):
        error = StringIO()
        with patch("shadow_km1_preflight.load_reference", return_value=([], [])), \
                patch("shadow_km1_preflight.load_contract"), \
                patch("shadow_km1_preflight._run_checks") as checks, \
                patch.dict("os.environ", {"DATABASE_URL": "_PROD_SECRET_", "FIX1_SHADOW_TEST_DSN": "_TEST_SECRET_"}, clear=True), \
                redirect_stderr(error):
            self.assertEqual(main(["--contract", "/unused", "--manifest", "/unused"]), 1)
            checks.assert_not_called()
        report = json.loads(error.getvalue())
        self.assertEqual(report["phase"], "credential_input")
        self.assertNotIn("_PROD_SECRET_", error.getvalue())
        self.assertFalse(report["archive_written"])

    def test_blocked_writer_preserves_price_comparison_and_uses_startup_read_only(self):
        contract = TransportContract.from_mapping(mapping())
        reader = MagicMock()
        with patch("shadow_km1_preflight.connect_transport", return_value=reader) as connect, \
                patch("shadow_km1_preflight._compare", return_value={"status": "MATCH", "reference_periods": 432}), \
                patch("shadow_km1_preflight.connect_archive_session", side_effect=ValueError("_SECRET_DRIVER_TEXT_")) as writer:
            result = _run_checks(contract, "_EXPLICIT_SECRET_", [], [])
        connect.assert_called_once_with(contract, "_EXPLICIT_SECRET_", read_only=True)
        writer.assert_called_once_with(contract, "_EXPLICIT_SECRET_", read_only=True)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["archive_comparison"]["reference_periods"], 432)
        self.assertEqual(result["writer_contract"]["error_type"], "ValueError")
        self.assertNotIn("_SECRET_DRIVER_TEXT_", json.dumps(result))
        self.assertFalse(result["production_ready"])
        self.assertFalse(result["model_admission_performed"])

    def test_transport_failure_is_sanitized_without_driver_message_or_dsns(self):
        error = StringIO()
        with patch("shadow_km1_preflight.load_reference", return_value=([], [])), \
                patch("shadow_km1_preflight.load_contract"), \
                patch("shadow_km1_preflight._run_checks", side_effect=RuntimeError("_SECRET_DRIVER_TEXT_")), \
                patch.dict("os.environ", {"FIX1_KM1_CANDIDATE_DSN": "_EXPLICIT_SECRET_"}, clear=True), redirect_stderr(error):
            self.assertEqual(main(["--contract", "/unused", "--manifest", "/unused"]), 1)
        self.assertEqual(json.loads(error.getvalue())["phase"], "read_only_target_audit")
        self.assertNotIn("_SECRET_DRIVER_TEXT_", error.getvalue())
        self.assertNotIn("_EXPLICIT_SECRET_", error.getvalue())

    def test_read_only_api_option_rejects_non_booleans_before_driver_import(self):
        for value in (None, 0, 1, "1"):
            for connect in (connect_transport, connect_archive_session):
                with self.subTest(value=value, function=connect.__name__), self.assertRaises(ValueError):
                    connect(None, "must-not-parse", read_only=value)
