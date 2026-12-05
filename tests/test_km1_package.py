"""Candidate bundle isolation, deterministic bytes and schedule-shaped execution."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from shadow_km1_package import SOURCE_FILES, build_candidate, git_revision
import test_km1_integrated_projection as integration

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/tge_delivery_2026-12-05"
REVISION = "a" * 40

# This harness imports candidate code only from the ZIP, with cwd outside the repo.
# HTTP is fixture-controlled, and only the scheduler clock is injected.
RUN_CANDIDATE = r"""
from datetime import datetime
import gzip
import json
from pathlib import Path
import runpy
import sys
from unittest.mock import patch

bundle, fixture, instant = sys.argv[1:]
sys.path.insert(0, bundle)
import shadow_km1_cron as cron
assert cron.__file__.startswith(bundle + "/")
assert all(name not in sys.modules for name in ("tge_collector", "forecast_model_b"))
meta = json.loads((Path(fixture) / "manifest.json").read_text())["entries"][0]
raw = (Path(fixture) / meta["raw_file"]).read_bytes()
raw = gzip.decompress(raw) if raw.startswith(b"\x1f\x8b") else raw
class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        value = datetime.fromisoformat(instant)
        return value.astimezone(tz) if tz else value
with patch.object(cron, "datetime", Clock), patch(
    "tools.capture_tge_validation._fetch_session", return_value=(200, raw)
):
    runpy.run_path(bundle, run_name="__main__")
"""


def invoke(bundle, cwd, evidence, instant, env=None):
    settings = dict(os.environ if env is None else env)
    settings["PYTHONPATH"] = ""
    settings["FIX1_KM1_EVIDENCE_ROOT"] = str(evidence)
    child = subprocess.run([sys.executable, "-c", RUN_CANDIDATE, str(bundle), str(FIXTURE), instant],
                           cwd=cwd, env=settings, capture_output=True, text=True, timeout=30)
    # Never echo a child environment/DSN/traceback on a failed assertion.
    if child.returncode not in (0, 2):
        raise AssertionError("Candidate subprocess failed, exit=" + str(child.returncode))
    return child.returncode, json.loads(child.stdout)


class CandidatePackageTests(unittest.TestCase):
    def test_deterministic_bundle_hashes_and_allowlist_exclude_production_and_secrets(self):
        with TemporaryDirectory() as root:
            a, b = Path(root) / "a.pyz", Path(root) / "b.pyz"
            with patch.dict(os.environ, {"DATABASE_URL": "not-in-the-bundle"}):
                result = build_candidate(ROOT, a, REVISION)
            build_candidate(ROOT, b, REVISION)
            self.assertEqual(a.read_bytes(), b.read_bytes())
            self.assertEqual(sha256(a.read_bytes()).hexdigest(), result["sha256"])
            with ZipFile(a) as archive:
                names = set(archive.namelist())
                self.assertEqual(names, set(SOURCE_FILES) | {"__main__.py", "tools/__init__.py", "CANDIDATE_MANIFEST.json"})
                manifest = json.loads(archive.read("CANDIDATE_MANIFEST.json"))
                self.assertFalse(manifest["production_ready"])
                for name, digest in manifest["files"].items():
                    self.assertEqual(sha256(archive.read(name)).hexdigest(), digest)
                self.assertTrue(all(info.date_time == (1980, 1, 1, 0, 0, 0) for info in archive.infolist()))
            self.assertNotIn(b"not-in-the-bundle", a.read_bytes())
            self.assertNotIn("tge_collector.py", names)

    def test_existing_output_is_never_replaced(self):
        with TemporaryDirectory() as root:
            output = Path(root) / "existing.pyz"
            output.write_bytes(b"retain-this")
            with self.assertRaises(FileExistsError):
                build_candidate(ROOT, output, REVISION)
            self.assertEqual(output.read_bytes(), b"retain-this")

    def test_source_closure_refuses_missing_symlink_or_unreviewed_production_import(self):
        with TemporaryDirectory() as root:
            root = Path(root)
            for name in SOURCE_FILES:
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, target)
            source = root / "shadow_km1_cron.py"
            original = source.read_bytes()
            source.write_bytes(original + b"\nimport tge_collector\n")
            with self.assertRaisesRegex(ValueError, "reviewed"):
                build_candidate(root, root / "a.pyz", REVISION)
            source.unlink()
            source.symlink_to(ROOT / "shadow_km1_cron.py")
            with self.assertRaisesRegex(ValueError, "symlink"):
                build_candidate(root, root / "b.pyz", REVISION)
            source.unlink()
            with self.assertRaises(ValueError):
                build_candidate(root, root / "c.pyz", REVISION)

    def test_git_revision_reads_current_checkout_without_network(self):
        revision = git_revision(ROOT)
        self.assertRegex(revision, r"^[0-9a-f]{40}$")
        with TemporaryDirectory() as root:
            output = Path(root) / "verified.pyz"
            receipt = build_candidate(ROOT, output, revision, verify_revision=True)
            self.assertTrue(receipt["source_revision_verified"])
            from shadow_km1_verify_package import verify_candidate
            verified = verify_candidate(output, expected_sha256=receipt['sha256'], source_revision=revision)
            self.assertTrue(verified['artifact_bytes_verified'])
            self.assertFalse(verified['candidate_executed'])
            with ZipFile(output) as archive:
                self.assertTrue(json.loads(archive.read("CANDIDATE_MANIFEST.json"))["source_revision_verified"])

    def test_packaged_scheduler_outside_checkout_validates_standard_day_without_db(self):
        with TemporaryDirectory() as root:
            root = Path(root)
            evidence = root / "evidence"
            evidence.mkdir()
            bundle = root / "km1.pyz"
            build_candidate(ROOT, bundle, REVISION)
            env = {"FIX1_KM1_WRITE_ISOLATED": "0", "DATABASE_URL": "must-not-be-used"}
            code, result = invoke(bundle, root, evidence, "2026-12-04T09:45:00+00:00", env)
            self.assertEqual((code, result["status"], result["periods"], result["inserted_periods"]),
                             (0, "OK", 24, 0))
            self.assertEqual(result["archive_outcome"], "NOT_REQUESTED")

    def test_packaged_scheduler_retains_both_dst_refusals_without_price_archive(self):
        with TemporaryDirectory() as root:
            root = Path(root)
            evidence = root / "evidence"
            evidence.mkdir()
            bundle = root / "km1.pyz"
            build_candidate(ROOT, bundle, REVISION)
            for instant, periods in (("2026-03-28T09:45:00+00:00", 23),
                                     ("2026-10-24T08:45:00+00:00", 25)):
                code, result = invoke(bundle, root, evidence, instant, {})
                self.assertEqual((code, result["status"], result["expected_periods"]), (2, "QUARANTINED", periods))
                self.assertFalse(result["archive_written"])
                self.assertTrue(Path(result["event_file"]).is_file())


@unittest.skipUnless(integration.DSN, "explicit isolated PostgreSQL required")
class CandidatePostgresTests(unittest.TestCase):
    setUp = integration.IntegratedProjectionTests.setUp
    models = integration.IntegratedProjectionTests.models
    counts = integration.IntegratedProjectionTests.counts
    target = integration.IntegratedProjectionTests.target

    def test_packaged_scheduler_uses_restricted_login_and_replays_both_archives(self):
        with TemporaryDirectory() as root:
            root = Path(root)
            bundle = root / "km1.pyz"
            build_candidate(ROOT, bundle, REVISION)
            before_bundle = bundle.read_bytes()
            code, first = invoke(bundle, root, self.tmp.name, "2026-12-04T09:45:00+00:00")
            self.assertEqual((code, first["inserted_periods"], first["legacy_inserted_periods"]), (0, 24, 24))
            self.assertEqual(self.counts(), (1, 24, 0, 24))
            before = self.target()
            code, replay = invoke(bundle, root, self.tmp.name, "2026-12-04T10:00:00+00:00")
            self.assertEqual((code, replay["inserted_periods"], replay["legacy_inserted_periods"]), (0, 0, 0))
            self.assertEqual(replay["days_by_status"], {"REPLAY": 1})
            self.assertEqual(replay["archive_outcome"], "COMMIT_ACKNOWLEDGED")
            self.assertEqual(self.target(), before)
            self.assertEqual(self.counts(), (1, 24, 0, 24))
            self.assertEqual(bundle.read_bytes(), before_bundle)
            self.assertEqual(self.models(), self.models_before)


if __name__ == "__main__":
    unittest.main()

