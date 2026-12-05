"""Offline reconciliation and real SELECT-only export round-trip on test databases."""
from datetime import datetime, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from shadow_km1_price_export import FORMAT
from shadow_km1_reconcile import load_reference
from shadow_readonly_audit import connect_readonly
import test_km1_archive_reconciliation as reconciliation


def export_rows(rows):
    return dict(format=FORMAT, table="actual.tge_fix1",
                scope_dates=sorted({r["delivery_date"] for r in rows}),
                exported_at_utc=datetime.now(timezone.utc).isoformat(),
                table_present=True,
                rows=[dict(delivery_date=r["delivery_date"], hour=r["hour"],
                           price_pln_mwh=r["fix1"]) for r in rows])


class OfflineExportReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.reference, _ = load_reference(reconciliation.MANIFEST)
        self.export = export_rows(self.reference)
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "archive.json"

    def report(self):
        self.path.write_text(json.dumps(self.export))
        before = self.path.read_bytes()
        with patch.dict(os.environ, {"DATABASE_URL": "never-use-this"}), patch(
            "shadow_km1_reconcile.connect_readonly", side_effect=AssertionError("offline DB access")
        ) as connect:
            code, result = reconciliation.cli("--manifest", reconciliation.MANIFEST,
                                               "--archive-export", self.path)
            connect.assert_not_called()
        self.assertEqual(self.path.read_bytes(), before)
        return code, result

    def test_all_432_reference_prices_match_without_a_connection_or_timing_admission(self):
        code, result = self.report()
        self.assertEqual((code, result["status"], result["reference_periods"], result["archive_rows"]),
                         (0, "MATCH", 432, 432))
        self.assertEqual(result["comparison"]["matched_days"], 18)
        self.assertIsNone(result["transaction_read_only"])
        self.assertFalse(result["source_origin_verified"])
        self.assertFalse(result["archive_written"])
        self.assertFalse(result["model_admission_performed"])
        self.assertEqual(result["source_kind"], "OFFLINE_EXPORT")

    def test_missing_partial_duplicate_and_exact_cent_difference_are_not_repaired(self):
        absent, partial, conflict, duplicate = self.export["scope_dates"][:4]
        self.export["rows"] = [r for r in self.export["rows"]
                               if r["delivery_date"] != absent and not
                               (r["delivery_date"] == partial and r["hour"] == 24)]
        changed = next(r for r in self.export["rows"] if r["delivery_date"] == conflict and r["hour"] == 1)
        changed["price_pln_mwh"] = str(Decimal(changed["price_pln_mwh"]) + Decimal("0.01"))
        self.export["rows"].append(next(r.copy() for r in self.export["rows"] if r["delivery_date"] == duplicate))
        code, result = self.report()
        self.assertEqual((code, result["status"]), (3, "DIFFERENCES_FOUND"))
        comparison = result["comparison"]
        self.assertEqual(comparison["absent_history_days"], [absent])
        self.assertEqual(comparison["incomplete_or_invalid_price_days"], [partial, duplicate])
        self.assertEqual(comparison["different_periods"], 1)
        row = next(r for r in comparison["compared_days"] if r["day"] == conflict)
        self.assertEqual(Decimal(row["price_differences"][0]["history_minus_reference_pln_mwh"]), Decimal("0.01"))

    def test_empty_missing_table_and_nonfinite_prices_never_match(self):
        self.export["table_present"] = False
        self.export["rows"] = []
        code, result = self.report()
        self.assertEqual((code, result["table_present"], len(result["comparison"]["absent_history_days"])),
                         (3, False, 18))
        self.export = export_rows(self.reference)
        self.export["rows"][0]["price_pln_mwh"] = "NaN"
        code, result = self.report()
        self.assertEqual(code, 3)
        self.assertIn(self.export["scope_dates"][0], result["comparison"]["incomplete_or_invalid_price_days"])

    def test_invalid_export_is_sanitized_and_invalid_reference_precedes_export_read(self):
        self.export["rows"][0]["price_pln_mwh"] = "not-a-price-secret"
        code, result = self.report()
        self.assertEqual((code, result["phase"]), (1, "export_validation"))
        self.assertNotIn("secret", json.dumps(result))
        invalid = Path(self.tmp.name) / "bad-manifest.json"
        invalid.write_text('{"entries":[],"errors":[]}')
        with patch("shadow_km1_price_export.read_price_export") as read:
            code, result = reconciliation.cli("--manifest", invalid, "--archive-export", "/not-opened")
        read.assert_not_called()
        self.assertEqual((code, result["phase"]), (1, "reference_validation"))


@unittest.skipUnless(reconciliation.DSN, "explicit isolated PostgreSQL required")
class SelectOnlyExportRoundTripTests(unittest.TestCase):
    setUp = reconciliation.LegacyReconciliationTests.setUp
    snapshot = reconciliation.LegacyReconciliationTests.snapshot
    report = reconciliation.LegacyReconciliationTests.report

    def test_export_from_readonly_test_connection_has_same_differences_as_direct_read(self):
        day = self.batches[0][0].delivery_date
        self.admin.execute("UPDATE actual.tge_fix1 SET price_pln_mwh=price_pln_mwh+0.01 WHERE delivery_date=%s AND hour=1", (day,))
        before = self.snapshot()
        direct = self.report()
        with connect_readonly(self.reader_dsn) as reader, reader.transaction():
            reader.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            self.assertEqual(reader.execute("SHOW transaction_read_only").fetchone()[0], "on")
            sql = (Path(__file__).resolve().parents[1] / "tools/km1_readonly_export.sql").read_text()
            export = reader.execute(sql).fetchone()[0]
        self.assertEqual(len(export["rows"]), 432)
        with TemporaryDirectory() as root:
            path = Path(root) / "export.json"
            path.write_text(json.dumps(export))
            code, result = reconciliation.cli("--manifest", reconciliation.MANIFEST, "--archive-export", path)
        self.assertEqual((code, result["comparison"]), (3, direct["comparison"]))
        self.assertEqual(self.snapshot(), before)
        self.admin.execute("ALTER TABLE actual.tge_fix1 ADD COLUMN period_start_utc timestamptz")
        try:
            with connect_readonly(self.reader_dsn) as reader:
                self.assertIsNone(reader.execute(sql).fetchone())
        finally:
            self.admin.execute("ALTER TABLE actual.tge_fix1 DROP COLUMN period_start_utc")
        self.assertEqual(self.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
