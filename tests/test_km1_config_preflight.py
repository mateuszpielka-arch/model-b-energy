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
    def packaged_candidate(self):
        data = candidate()
        data['config']['deploy']['startCommand'] = 'python /opt/km1/candidate.pyz'
        data['reviewedCandidate'] = dict(path='/opt/km1/candidate.pyz', sha256='a' * 64,
                                         source_revision='b' * 40)
        data['variableNames'] = ['FIX1_KM1_EVIDENCE_ROOT', 'FIX1_KM1_CANDIDATE_DSN',
                                 'FIX1_KM1_WRITE_CANDIDATE', 'FIX1_KM1_CANDIDATE_CONTRACT_FILE']
        data['candidateSettings'] = dict(FIX1_KM1_EVIDENCE_ROOT='/evidence/km1',
                                         FIX1_KM1_WRITE_CANDIDATE='1',
                                         FIX1_KM1_CANDIDATE_CONTRACT_FILE='/private/transport.json')
        return data

    def test_declared_package_metadata_is_accepted_without_certifying_artifact_or_production(self):
        data = self.packaged_candidate()
        before = deepcopy(data)
        result = assess(data)
        self.assertEqual(result['status'], 'CANDIDATE_CONFIG_COMPLETE')
        self.assertEqual(result['entrypoint_kind'], 'DECLARED_SOURCE_PACKAGE')
        self.assertFalse(result['artifact_bytes_verified'])
        self.assertFalse(result['production_ready'])
        self.assertTrue(result['runtime_acceptance_required'])
        self.assertEqual(data, before)

    def test_package_command_must_match_exact_canonical_path_without_shell_syntax(self):
        for path, command in (
            ('relative.pyz', 'python relative.pyz'),
            ('/opt/../tmp/candidate.pyz', 'python /opt/../tmp/candidate.pyz'),
            ('/opt/./candidate.pyz', 'python /opt/./candidate.pyz'),
            ('/opt//candidate.pyz', 'python /opt//candidate.pyz'),
            ('/opt/candidate.pyz', 'python /opt/other.pyz'),
            ('/opt/candidate.pyz', 'python /opt/candidate.pyz --write-test'),
            ('/opt/candidate.pyz', 'python /opt/candidate.pyz; echo secret'),
            ('/opt/$(secret).pyz', 'python /opt/$(secret).pyz'),
        ):
            with self.subTest(path=path, command=command):
                data = self.packaged_candidate()
                data['reviewedCandidate']['path'] = path
                data['config']['deploy']['startCommand'] = command
                self.assertIn('KM1_ENTRYPOINT_REQUIRED', assess(data)['findings'])

    def test_package_requires_exact_review_metadata_and_full_lowercase_digests(self):
        for artifact in (None, {}, {'path': '/opt/km1/candidate.pyz'},
                         dict(path='/opt/km1/candidate.pyz', sha256='A' * 64, source_revision='b' * 40),
                         dict(path='/opt/km1/candidate.pyz', sha256='a' * 63, source_revision='b' * 40),
                         dict(path='/opt/km1/candidate.pyz', sha256='a' * 64, source_revision='b' * 7),
                         dict(path='/opt/km1/candidate.pyz', sha256='a' * 64, source_revision='b' * 40, verified=True)):
            data = self.packaged_candidate()
            data['reviewedCandidate'] = artifact
            self.assertIn('KM1_ENTRYPOINT_REQUIRED', assess(data)['findings'])

    def test_package_requires_explicit_mode_and_still_checks_mount_and_mixed_flags(self):
        data = candidate()
        package = self.packaged_candidate()
        data['config']['deploy']['startCommand'] = package['config']['deploy']['startCommand']
        data['reviewedCandidate'] = package['reviewedCandidate']
        self.assertIn('PACKAGE_REQUIRES_EXPLICIT_CANDIDATE_MODE', assess(data)['findings'])
        package['volumes'] = []
        package['candidateSettings']['FIX1_KM1_WRITE_ISOLATED'] = '1'
        self.assertEqual(assess(package)['findings'], ['CANDIDATE_TEST_MODE_CONFLICT', 'LIVE_EVIDENCE_VOLUME_REQUIRED'])

    def test_package_cli_does_not_read_artifact_or_echo_contract_and_credential_values(self):
        with TemporaryDirectory() as root:
            path = Path(root) / 'metadata.json'
            data = self.packaged_candidate()
            data['ignored_secret'] = 'do-not-echo'
            path.write_text(json.dumps(data))
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(main(['--snapshot', str(path)]), 0)
            for value in ('do-not-echo', '/opt/km1/candidate.pyz', '/private/transport.json', 'a' * 64):
                self.assertNotIn(value, out.getvalue())
            self.assertFalse(json.loads(out.getvalue())['artifact_bytes_verified'])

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

