"""Exercise the acceptance command, not the legacy production collector."""
from contextlib import redirect_stdout, redirect_stderr
from datetime import date
import gzip
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from shadow_km1_collector import main
from shadow_postgres_archive import connect_test_database, initialize

FIXTURE = Path(__file__).parent / "fixtures" / "tge_delivery_2026-12-05"
MANIFEST = FIXTURE / "manifest.json"
DAY = date(2026, 12, 5)
DSN = os.getenv("FIX1_SHADOW_TEST_DSN")


def run_cli(*args):
    with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
        code = main(list(map(str, args)))
    return code, json.loads(out.getvalue() or err.getvalue())


class KM1CollectorTests(unittest.TestCase):
    def test_capture_preserves_raw_html_and_validates_every_period_without_db(self):
        meta = json.loads(MANIFEST.read_text())["entries"][0]
        raw = (FIXTURE / meta["raw_file"]).read_bytes()
        if raw.startswith(b"\x1f\x8b"):
            raw = gzip.decompress(raw)
        with TemporaryDirectory() as tmp, patch(
            "tools.capture_tge_validation._fetch_session", return_value=(200, raw)
        ) as fetch, patch(
            "shadow_postgres_archive.connect_test_database", side_effect=AssertionError("unexpected DB")
        ), patch.dict(os.environ, {"DATABASE_URL": "not-used", "FIX1_SHADOW_TEST_DSN": "not-used"}):
            code, result = run_cli("--capture", DAY, "--evidence-root", tmp)
            self.assertEqual((code, result["status"], result["periods"]), (0, "OK", 24))
            self.assertEqual(result["days_by_status"], {"VALIDATED_DRY_RUN": 1})
            self.assertEqual(result["inserted_periods"], 0)
            self.assertEqual(result["archive_outcome"], "NOT_REQUESTED")
            saved_path = Path(result["manifest"])
            saved = json.loads(saved_path.read_text())["entries"][0]
            self.assertEqual((saved_path.parent / saved["raw_file"]).read_bytes(), raw)
            self.assertEqual(saved["raw_sha256"], meta["raw_sha256"])
            self.assertEqual(result["results"][0]["raw_sha256"], meta["raw_sha256"])
            fetch.assert_called_once()
            code, replay = run_cli("--manifest", saved_path)
            self.assertEqual((code, replay), (0, result))
            fetch.assert_called_once()

    def test_invalid_or_partial_page_fails_before_creating_an_archive(self):
        with TemporaryDirectory() as tmp, patch(
            "tools.capture_tge_validation._fetch_session", return_value=(200, b"<html>not RDN</html>")
        ), patch("shadow_postgres_archive.connect_test_database") as connect:
            code, info = run_cli("--capture", DAY, "--evidence-root", tmp)
            self.assertEqual((code, info["status"], info["phase"]), (1, "FAILED", "capture"))
            self.assertFalse(list(Path(tmp).glob("*/manifest.json")))
            connect.assert_not_called()

    def test_unverified_manifest_cannot_open_an_archive_even_in_write_mode(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {"FIX1_SHADOW_TEST_DSN": "not-used"}):
            empty = Path(tmp) / "manifest.json"
            empty.write_text('{"entries":[],"errors":[]}')
            with patch("shadow_postgres_archive.connect_test_database") as connect:
                code, result = run_cli("--manifest", empty, "--write-test")
            self.assertEqual((code, result["phase"]), (1, "validate"))
            self.assertEqual(result["archive_outcome"], "NOT_ATTEMPTED")
            self.assertIsNone(result["recovery_action"])
            connect.assert_not_called()

    @unittest.skipUnless(DSN, "explicit isolated PostgreSQL required")
    def test_same_verified_observation_is_inserted_once_by_the_entry_point(self):
        with connect_test_database(DSN) as conn:
            initialize(conn)
            conn.execute("TRUNCATE fix1_shadow_test.batches RESTART IDENTITY CASCADE")
        try:
            code, first = run_cli("--manifest", MANIFEST, "--write-test")
            self.assertEqual((code, first["days_by_status"], first["inserted_periods"]),
                             (0, {"INSERT": 1}, 24))
            code, replay = run_cli("--manifest", MANIFEST, "--write-test")
            self.assertEqual((code, replay["days_by_status"], replay["inserted_periods"]),
                             (0, {"REPLAY": 1}, 0))
            self.assertEqual(replay["results"][0]["accepted_capture"], first["results"][0]["accepted_capture"])
        finally:
            with connect_test_database(DSN) as conn:
                conn.execute("TRUNCATE fix1_shadow_test.batches RESTART IDENTITY CASCADE")

    def test_eighteen_known_historical_gaps_have_verifiable_actual_prices(self):
        manifest = FIXTURE.parent / "km1_gap_prices_2026_11" / "manifest.json"
        code, result = run_cli("--manifest", manifest)
        self.assertEqual((code, result["days"], result["periods"]), (0, 18, 432))
        self.assertEqual([r["day"] for r in result["results"]],
                         [f"2026-11-{n:02d}" for n in range(5, 20)]
                         + ["2026-11-23", "2026-11-29", "2026-11-30"])
        self.assertTrue(all(r["periods"] == 24 for r in result["results"]))
