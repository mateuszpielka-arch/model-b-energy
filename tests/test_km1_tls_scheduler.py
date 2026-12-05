"""Scheduler TLS opt-in preserves explicit isolated guards and credential selection."""
from contextlib import redirect_stdout, redirect_stderr
from dataclasses import replace
from datetime import datetime
from io import StringIO
import json
import unittest
from unittest.mock import patch

from shadow_km1_collector import main as collector
from shadow_km1_cron import main as cron
from shadow_km1_config_preflight import assess
from shadow_km1_transport import TransportContract, connect_isolated_transport
from test_km1_config_preflight import candidate
from test_km1_transport import mapping

FLAGS = ("FIX1_KM1_WRITE_ISOLATED", "FIX1_KM1_REQUIRE_APPEND_ONLY", "FIX1_KM1_PROJECT_LEGACY_TEST",
         "FIX1_KM1_LEGACY_CONTRACT_TEST", "FIX1_KM1_EVIDENCE_CONTRACT_TEST")
CLI_FLAGS = ["--write-test", "--require-append-only", "--project-legacy-test",
             "--legacy-contract-test", "--evidence-contract-test"]


def settings():
    return {**{name: "1" for name in FLAGS}, "FIX1_KM1_EVIDENCE_ROOT": "/unused",
            "FIX1_KM1_TLS_CONTRACT_TEST_FILE": "/contract.json"}


class TLSSchedulerTests(unittest.TestCase):
    def test_isolated_tls_guard_refuses_remote_or_non_test_contract_before_connection(self):
        base = TransportContract.from_mapping(mapping())
        with patch("shadow_km1_transport.connect_transport") as connect:
            for contract in (replace(base, host="remote.invalid"), replace(base, hostaddr="10.0.0.1"),
                             replace(base, database="production")):
                with self.assertRaises(ValueError):
                    connect_isolated_transport(contract, "must-not-parse")
            connect.assert_not_called()

    def test_collector_requires_strict_pairing_absolute_file_and_dedicated_dsn_before_capture(self):
        base = ["--capture", "2026-12-05", "--evidence-root", "/unused"]
        for flags, file in (([], "/contract.json"), (CLI_FLAGS, "relative.json"),
                            (CLI_FLAGS, "/tmp/../contract.json"), (CLI_FLAGS, "/contract.json")):
            stderr = StringIO()
            with patch.dict("os.environ", {"FIX1_SHADOW_TEST_DSN": "not-a-fallback", "DATABASE_URL": "never"}, clear=True), \
                    patch("shadow_km1_collector.capture") as capture, redirect_stderr(stderr):
                with self.assertRaises(SystemExit) as result:
                    collector([*base, *flags, "--tls-contract-test", file])
                self.assertEqual(result.exception.code, 2)
                capture.assert_not_called()
                self.assertNotIn("not-a-fallback", stderr.getvalue())

    def test_scheduler_rejects_unpaired_or_missing_tls_credential_without_fallback(self):
        for changes, reason in (({"FIX1_KM1_EVIDENCE_CONTRACT_TEST": "0"}, "INVALID_TLS_CONTRACT_TEST_MODE"),
                                ({"FIX1_KM1_TLS_CONTRACT_TEST_FILE": "relative"}, "INVALID_TLS_CONTRACT_TEST_MODE"),
                                ({}, "MISSING_TLS_CANDIDATE_DSN")):
            output = StringIO()
            with patch.dict("os.environ", {**settings(), "FIX1_SHADOW_TEST_DSN": "not-a-fallback", **changes}, clear=True), \
                    patch("shadow_km1_cron.accept") as accept, redirect_stdout(output):
                self.assertEqual(cron(now=datetime.fromisoformat("2026-12-04T11:00:00+01:00")), 1)
                accept.assert_not_called()
            self.assertEqual(json.loads(output.getvalue())["reason"], reason)

    def test_scheduler_forwards_tls_contract_and_all_strict_flags_without_secret_arguments(self):
        with patch.dict("os.environ", {**settings(), "FIX1_KM1_CANDIDATE_DSN": "disposable-secret"}, clear=True), \
                patch("shadow_km1_cron.accept", return_value=0) as accept:
            self.assertEqual(cron(now=datetime.fromisoformat("2026-12-04T11:00:00+01:00")), 0)
        args = accept.call_args.args[0]
        self.assertTrue(all(flag in args for flag in CLI_FLAGS))
        self.assertEqual(args[-2:], ["--tls-contract-test", "/contract.json"])
        self.assertNotIn("disposable-secret", str(args))

    def test_metadata_preflight_selects_candidate_dsn_name_and_requires_explicit_tls_mode(self):
        data = candidate()
        data["candidateSettings"].update({**{name: "1" for name in FLAGS},
                                           "FIX1_KM1_TLS_CONTRACT_TEST_FILE": "/contract.json"})
        data["variableNames"].extend([*FLAGS[3:], "FIX1_KM1_TLS_CONTRACT_TEST_FILE"])
        self.assertIn("KM1_VARIABLE_NAMES_REQUIRED", assess(data)["findings"])
        data["variableNames"].append("FIX1_KM1_CANDIDATE_DSN")
        data["variableNames"].remove("FIX1_SHADOW_TEST_DSN")
        self.assertEqual(assess(data)["findings"], [])
        data["candidateSettings"]["FIX1_KM1_EVIDENCE_CONTRACT_TEST"] = "0"
        self.assertIn("INVALID_TLS_CONTRACT_TEST_MODE", assess(data)["findings"])
