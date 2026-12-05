"""Deployment metadata checks do not connect to Railway, HTTP or PostgreSQL."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from shadow_km1_config_preflight import REQUIRED_NAMES, assess, main


def candidate():
    return {
        "config": {"deploy": {
            "startCommand": "python shadow_km1_cron.py",
            "cronSchedule": "*/15 * * * *", "restartPolicyType": "NEVER",
            "multiRegionConfig": {"sfo": {"numReplicas": 1}},
        }},
        "variableNames": list(REQUIRED_NAMES),
        "candidateSettings": {**{n: "1" for n in REQUIRED_NAMES[2:]},
                              "FIX1_KM1_EVIDENCE_ROOT": "/evidence/km1"},
        "volumes": [{"state": "live", "mountPath": "/evidence"}],
        "staged": None,
    }


class ConfigPreflightTests(unittest.TestCase):
    def test_candidate_metadata_never_certifies_runtime_or_production(self):
        data = candidate()
        before = deepcopy(data)
        result = assess(data)
        self.assertEqual(result["status"], "ISOLATED_CONFIG_COMPLETE")
        self.assertFalse(result["production_ready"])
        self.assertTrue(result["runtime_acceptance_required"])
        self.assertEqual(data, before)

    def test_observed_live_legacy_configuration_is_blocked(self):
        data = candidate()
        data["config"]["deploy"]["startCommand"] = "python tge_collector.py"
        data["variableNames"] = ["DATABASE_URL"]
        data["candidateSettings"] = {}
        data["volumes"] = []
        self.assertEqual(assess(data)["findings"], [
            "KM1_ENTRYPOINT_REQUIRED", "KM1_VARIABLE_NAMES_REQUIRED",
            "STRICT_ISOLATED_FLAGS_REQUIRED", "LIVE_EVIDENCE_VOLUME_REQUIRED"])

    def test_volume_requires_real_path_ancestry_and_live_state(self):
        for root, mount, state in (
            ("/evidence-other/km1", "/evidence", "live"),
            ("/evidence/../tmp/km1", "/evidence", "live"),
            ("relative/km1", "/evidence", "live"),
            ("/evidence/km1", "/", "live"),
            ("/evidence/km1", "/evidence", "staged-create"),
        ):
            with self.subTest(root=root, mount=mount, state=state):
                data = candidate()
                data["candidateSettings"]["FIX1_KM1_EVIDENCE_ROOT"] = root
                data["volumes"] = [{"state": state, "mountPath": mount}]
                self.assertIn("LIVE_EVIDENCE_VOLUME_REQUIRED", assess(data)["findings"])

    def test_multiple_regions_or_unknown_replica_count_are_blocked(self):
        for regions in ({}, {"a": {"numReplicas": 2}},
                        {"a": {"numReplicas": 1}, "b": {"numReplicas": 1}},
                        {"a": {"numReplicas": True}},
                        {"a": {"numReplicas": 1}, "b": None}):
            data = candidate()
            data["config"]["deploy"]["multiRegionConfig"] = regions
            self.assertIn("SINGLE_REPLICA_REGION_REQUIRED", assess(data)["findings"])

    def test_optional_actual_contract_requires_valid_flag_and_explicit_variable_name(self):
        data = candidate()
        data["candidateSettings"]["FIX1_KM1_LEGACY_CONTRACT_TEST"] = "bad"
        self.assertIn("INVALID_LEGACY_CONTRACT_TEST_MODE", assess(data)["findings"])
        data["candidateSettings"]["FIX1_KM1_LEGACY_CONTRACT_TEST"] = "1"
        self.assertIn("LEGACY_CONTRACT_VARIABLE_REQUIRED", assess(data)["findings"])
        data["variableNames"].append("FIX1_KM1_LEGACY_CONTRACT_TEST")
        self.assertEqual(assess(data)["findings"], [])

    def test_schedule_restart_flags_and_staged_changes_are_explicit(self):
        data = candidate()
        data["config"]["deploy"].update(cronSchedule="35 9 * * *", restartPolicyType="ALWAYS")
        data["candidateSettings"]["FIX1_KM1_REQUIRE_APPEND_ONLY"] = "0"
        data["staged"] = {"changeCount": 1}
        self.assertEqual(assess(data)["findings"], [
            "CRON_15_MINUTES_REQUIRED", "RESTART_NEVER_REQUIRED",
            "STRICT_ISOLATED_FLAGS_REQUIRED", "PENDING_STAGED_CHANGES"])

    def test_cli_reports_blocked_and_complete_without_echoing_input(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "metadata.json"
            for data, code in ((candidate(), 0), ({}, 2)):
                data["ignored_secret"] = "do-not-print-this"
                path.write_text(json.dumps(data))
                with redirect_stdout(StringIO()) as out:
                    self.assertEqual(main(["--snapshot", str(path)]), code)
                self.assertNotIn("do-not-print-this", out.getvalue())
                self.assertFalse(json.loads(out.getvalue())["production_ready"])

    def test_invalid_or_oversized_metadata_is_sanitized(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "metadata.json"
            for raw in ('bad-secret-input', '[]', '{"config": 42}', 'x' * 65537):
                path.write_text(raw)
                with redirect_stdout(StringIO()) as out:
                    self.assertEqual(main(["--snapshot", str(path)]), 1)
                self.assertEqual(json.loads(out.getvalue())["reason"], "INVALID_METADATA")


if __name__ == "__main__":
    unittest.main()
