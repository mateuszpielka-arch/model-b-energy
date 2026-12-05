"""Price export validation never opens a database or fabricates observation times."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from shadow_km1_price_export import FORMAT, MAX_EXPORT_BYTES, read_price_export

DAY = "2026-11-05"


def envelope():
    return dict(format=FORMAT, table="actual.tge_fix1", scope_dates=[DAY],
                exported_at_utc="2026-12-05T06:00:00Z", table_present=True,
                rows=[dict(delivery_date=DAY, hour=1, price_pln_mwh="1129.2800")])


class PriceExportTests(unittest.TestCase):
    def read(self, obj, days=(DAY,)):
        with TemporaryDirectory() as root:
            path = Path(root) / "archive.json"
            path.write_text(json.dumps(obj))
            before = path.read_bytes()
            result = read_price_export(path, days)
            self.assertEqual(path.read_bytes(), before)
            return result, sha256(before).hexdigest()

    def test_exact_decimal_text_digest_and_declared_provenance(self):
        (rows, provenance), digest = self.read(envelope())
        self.assertEqual(rows, [dict(delivery_date=DAY, hour=1, fix1="1129.2800")])
        self.assertEqual(provenance["source_sha256"], digest)
        self.assertEqual(provenance["source_kind"], "OFFLINE_EXPORT")
        self.assertFalse(provenance["source_origin_verified"])
        self.assertEqual(provenance["source_exported_at_utc"], "2026-12-05T06:00:00+00:00")
        self.assertNotIn("publication_ts", rows[0])
        self.assertNotIn("retrieved_at", rows[0])

    def test_exact_declared_scope_and_legacy_rows_are_required(self):
        for mutate in (
            lambda x: x.update(scope_dates=[]),
            lambda x: x.update(scope_dates=[DAY, DAY]),
            lambda x: x["rows"][0].update(delivery_date="2026-11-06"),
            lambda x: x["rows"][0].update(hour=True),
            lambda x: x["rows"][0].update(hour=25),
            lambda x: x["rows"][0].update(period_start_utc="2026-11-04T23:00:00Z"),
            lambda x: x.update(table="model.forecasts"),
            lambda x: x.update(password="must-not-accept"),
        ):
            obj = envelope()
            mutate(obj)
            with self.subTest(obj=obj), self.assertRaises(ValueError):
                self.read(obj)

    def test_float_prices_invalid_decimals_and_excessive_precision_are_refused(self):
        for value in (1129.28, True, "", "not-a-price", "1e1000000000", "1e-1000000000", "1" * 65):
            obj = envelope()
            obj["rows"][0]["price_pln_mwh"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.read(obj)

    def test_null_nonfinite_and_duplicate_hours_remain_visible_to_inventory(self):
        obj = envelope()
        obj["rows"] = [dict(delivery_date=DAY, hour=1, price_pln_mwh=p) for p in (None, "NaN", "Infinity")]
        (rows, _), _ = self.read(obj)
        self.assertEqual([r["fix1"] for r in rows], [None, "NaN", "Infinity"])
        self.assertEqual([r["hour"] for r in rows], [1, 1, 1])

    def test_missing_table_is_explicit_and_cannot_contain_rows(self):
        obj = envelope()
        obj["table_present"] = False
        with self.assertRaises(ValueError):
            self.read(obj)
        obj["rows"] = []
        (rows, provenance), _ = self.read(obj)
        self.assertEqual(rows, [])
        self.assertFalse(provenance["table_present"])

    def test_timestamp_requires_explicit_utc_and_no_implicit_local_time(self):
        for value in ("2026-12-05T06:00:00", "2026-12-05T07:00:00+01:00", None, 42):
            obj = envelope()
            obj["exported_at_utc"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.read(obj)

    def test_duplicate_json_keys_and_oversized_input_are_rejected(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "archive.json"
            for raw in ('{"format": "a", "format": "b"}', "x" * (MAX_EXPORT_BYTES + 1)):
                path.write_text(raw)
                with self.assertRaises(ValueError):
                    read_price_export(path, [DAY])

    def test_per_day_cardinality_is_bounded_even_when_global_scope_is_larger(self):
        obj = envelope()
        obj["scope_dates"] = [DAY, "2026-11-06"]
        obj["rows"] *= 26
        with self.assertRaises(ValueError):
            self.read(obj, obj["scope_dates"])


if __name__ == "__main__":
    unittest.main()
