"""Test the no-argument scheduler-shaped KM1 entry point."""
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime
import gzip
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from shadow_km1_cron import main
from shadow_postgres_archive import connect_test_database, initialize

FIXTURE = Path(__file__).parent / "fixtures" / "tge_delivery_2026-12-05"
DSN = os.getenv("FIX1_SHADOW_TEST_DSN")


def run_at(instant):
    with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
        code = main(now=datetime.fromisoformat(instant))
    return code, json.loads(out.getvalue() or err.getvalue())


def fixture_raw():
    manifest = json.loads((FIXTURE / "manifest.json").read_text())
    raw = (FIXTURE / manifest["entries"][0]["raw_file"]).read_bytes()
    return gzip.decompress(raw) if raw.startswith(b"\x1f\x8b") else raw


class KM1CronTests(unittest.TestCase):
    def test_skip_at_1030_warsaw_and_attempt_at_1045_in_both_seasons(self):
        for early, due, day in (
            ("2026-12-04T09:30:00+00:00", "2026-12-04T09:45:00+00:00", "2026-12-05"),
            ("2026-07-14T08:30:00+00:00", "2026-07-14T08:45:00+00:00", "2026-07-15"),
        ):
            with self.subTest(day=day), patch.dict(os.environ, {"FIX1_KM1_EVIDENCE_ROOT": "/unused", "FIX1_KM1_WRITE_ISOLATED": "0"}), patch("shadow_km1_cron.accept", return_value=0) as accept:
                code, payload = run_at(early)
                self.assertEqual((code, payload["status"], payload["delivery_date"]),
                                 (0, "SKIPPED", day))
                accept.assert_not_called()
                self.assertEqual(main(now=datetime.fromisoformat(due)), 0)
                accept.assert_called_once_with(["--capture", day, "--evidence-root", "/unused"])

    def test_change_of_clock_never_calls_archive_for_incomplete_calendar(self):
        for instant, day, count in (
            ("2026-03-28T09:45:00+00:00", "2026-03-29", 23),
            ("2026-10-24T08:45:00+00:00", "2026-10-25", 25),
        ):
            with self.subTest(day=day), TemporaryDirectory() as root, patch.dict(os.environ, {
                "FIX1_KM1_EVIDENCE_ROOT": root
            }), patch("shadow_km1_cron.accept") as accept:
                code, result = run_at(instant)
                self.assertEqual((code, result["status"], result["delivery_date"],
                                  result["expected_periods"], result["archive_written"]),
                                 (2, "QUARANTINED", day, count, False))
                accept.assert_not_called()

    def test_cron_defaults_to_dry_run_even_with_production_database_url(self):
        with TemporaryDirectory() as root, patch.dict(os.environ, {
            "FIX1_KM1_EVIDENCE_ROOT": root,
            "DATABASE_URL": "not-used"
        }, clear=True), patch("tools.capture_tge_validation._fetch_session", return_value=(200, fixture_raw())), patch(
            "shadow_postgres_archive.connect_test_database", side_effect=AssertionError("unexpected DB")
        ):
            code, result = run_at("2026-12-04T09:45:00+00:00")
        self.assertEqual((code, result["periods"], result["inserted_periods"]), (0, 24, 0))

    def test_write_never_falls_back_to_production_database_url(self):
        with patch.dict(os.environ, {"FIX1_KM1_EVIDENCE_ROOT": "/unused", "FIX1_KM1_WRITE_ISOLATED": "1",
                                     "FIX1_SHADOW_TEST_DSN": "", "DATABASE_URL": "not-used"}), patch(
            "shadow_km1_cron.accept"
        ) as accept:
            code, payload = run_at("2026-12-04T09:45:00+00:00")
            self.assertEqual((code, payload["reason"]), (1, "MISSING_ISOLATED_TEST_DSN"))
            accept.assert_not_called()

    @unittest.skipUnless(DSN, "explicit isolated PostgreSQL required")
    def test_after_cutoff_archives_24_once_even_on_next_cron_tick(self):
        with connect_test_database(DSN) as conn:
            initialize(conn)
            conn.execute("TRUNCATE fix1_shadow_test.batches RESTART IDENTITY CASCADE")
        try:
            with TemporaryDirectory() as root, patch.dict(os.environ, {
                "FIX1_KM1_EVIDENCE_ROOT": root, "FIX1_KM1_WRITE_ISOLATED": "1"
            }), patch("tools.capture_tge_validation._fetch_session", return_value=(200, fixture_raw())) as fetch:
                early, _ = run_at("2026-12-04T09:30:00+00:00")
                fetch.assert_not_called()
                first, accepted = run_at("2026-12-04T09:45:00+00:00")
                second, replay = run_at("2026-12-04T10:00:00+00:00")
                self.assertEqual((early, first, second, fetch.call_count), (0, 0, 0, 2))
                self.assertEqual((accepted["inserted_periods"], replay["inserted_periods"]), (24, 0))
                self.assertEqual(replay["days_by_status"], {"REPLAY": 1})
        finally:
            with connect_test_database(DSN) as conn:
                conn.execute("TRUNCATE fix1_shadow_test.batches RESTART IDENTITY CASCADE")
