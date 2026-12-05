"""Explicit candidate selection cannot silently fall back to another write mode."""
from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
from datetime import datetime
from io import StringIO
import json
import unittest
from unittest.mock import patch

from shadow_km1_collector import main as collector
from shadow_km1_cron import main as cron
from shadow_km1_config_preflight import assess
from test_km1_config_preflight import candidate


def settings():
    return {"FIX1_KM1_WRITE_CANDIDATE": "1", "FIX1_KM1_CANDIDATE_CONTRACT_FILE": "/contract.json",
            "FIX1_KM1_EVIDENCE_ROOT": "/unused"}


def snapshot():
    value = candidate()
    value["candidateSettings"] = {**settings(), "FIX1_KM1_EVIDENCE_ROOT": "/evidence/km1"}
    value["variableNames"] = ["FIX1_KM1_EVIDENCE_ROOT", "FIX1_KM1_CANDIDATE_DSN",
                              "FIX1_KM1_WRITE_CANDIDATE", "FIX1_KM1_CANDIDATE_CONTRACT_FILE"]
    return value


class CandidateSchedulerTests(unittest.TestCase):
    def test_collector_requires_paired_absolute_contract_and_excludes_all_test_modes(self):
        source = ["--capture", "2026-12-05", "--evidence-root", "/unused"]
        for flags in (["--write-candidate"], ["--candidate-contract", "/contract.json"],
                      ["--write-candidate", "--candidate-contract", "/contract.json", "--write-test"],
                      ["--write-candidate", "--candidate-contract", "/contract.json", "--evidence-contract-test"],
                      ["--write-candidate", "--candidate-contract", "relative.json"],
                      ["--write-candidate", "--candidate-contract", "/"]):
            with patch("shadow_km1_collector.capture") as capture, redirect_stderr(StringIO()):
                with self.assertRaises(SystemExit) as result:
                    collector([*source, *flags])
                self.assertEqual(result.exception.code, 2)
                capture.assert_not_called()

    def test_collector_never_uses_old_or_production_dsn_when_candidate_credential_is_missing(self):
        error = StringIO()
        with patch.dict("os.environ", {"FIX1_SHADOW_TEST_DSN": "_OLD_SECRET_", "DATABASE_URL": "_PROD_SECRET_"}, clear=True), \
                patch("shadow_km1_collector.capture") as capture, redirect_stderr(error):
            with self.assertRaises(SystemExit) as result:
                collector(["--capture", "2026-12-05", "--evidence-root", "/unused",
                           "--write-candidate", "--candidate-contract", "/contract.json"])
            self.assertEqual(result.exception.code, 2)
            capture.assert_not_called()
        self.assertIn("FIX1_KM1_CANDIDATE_DSN", error.getvalue())
        self.assertNotIn("_OLD_SECRET_", error.getvalue())
        self.assertNotIn("_PROD_SECRET_", error.getvalue())

    def test_scheduler_forwards_candidate_pair_only_without_secret_arguments(self):
        with patch.dict("os.environ", {**settings(), "FIX1_KM1_CANDIDATE_DSN": "_CANDIDATE_SECRET_"}, clear=True), \
                patch("shadow_km1_cron.accept", return_value=0) as accept:
            self.assertEqual(cron(now=datetime.fromisoformat("2026-12-04T11:00:00+01:00")), 0)
        args = accept.call_args.args[0]
        self.assertEqual(args[-3:], ["--write-candidate", "--candidate-contract", "/contract.json"])
        self.assertNotIn("--write-test", args)
        self.assertNotIn("_CANDIDATE_SECRET_", str(args))

    def test_scheduler_refuses_partial_mixed_or_missing_candidate_configuration(self):
        variants = [({"FIX1_KM1_WRITE_CANDIDATE": "0"}, "INVALID_CANDIDATE_MODE"),
                    ({"FIX1_KM1_CANDIDATE_CONTRACT_FILE": ""}, "INVALID_CANDIDATE_MODE"),
                    ({"FIX1_KM1_WRITE_CANDIDATE": "2"}, "INVALID_CANDIDATE_MODE"),
                    ({"FIX1_KM1_WRITE_ISOLATED": "1"}, "INVALID_CANDIDATE_MODE"),
                    ({"FIX1_KM1_TLS_CONTRACT_TEST_FILE": "/test.json"}, "INVALID_CANDIDATE_MODE"),
                    ({}, "MISSING_CANDIDATE_DSN")]
        for changes, reason in variants:
            output = StringIO()
            with patch.dict("os.environ", {**settings(), "FIX1_SHADOW_TEST_DSN": "_OLD_SECRET_", **changes}, clear=True), \
                    patch("shadow_km1_cron.accept") as accept, redirect_stdout(output):
                self.assertEqual(cron(now=datetime.fromisoformat("2026-12-04T11:00:00+01:00")), 1)
                accept.assert_not_called()
            self.assertEqual(json.loads(output.getvalue())["reason"], reason)

    def test_candidate_metadata_requires_exact_selection_and_never_certifies_production(self):
        value = snapshot()
        before = deepcopy(value)
        result = assess(value)
        self.assertEqual(result["status"], "CANDIDATE_CONFIG_COMPLETE")
        self.assertFalse(result["production_ready"])
        self.assertTrue(result["runtime_acceptance_required"])
        self.assertEqual(value, before)
        for key, setting, reason in (("FIX1_KM1_WRITE_CANDIDATE", "0", "INVALID_CANDIDATE_MODE"),
                ("FIX1_KM1_CANDIDATE_CONTRACT_FILE", "relative", "INVALID_CANDIDATE_MODE"),
                ("FIX1_KM1_REQUIRE_APPEND_ONLY", "1", "CANDIDATE_TEST_MODE_CONFLICT")):
            changed = snapshot()
            changed["candidateSettings"][key] = setting
            self.assertIn(reason, assess(changed)["findings"])
        value["variableNames"].remove("FIX1_KM1_CANDIDATE_DSN")
        self.assertIn("KM1_VARIABLE_NAMES_REQUIRED", assess(value)["findings"])
