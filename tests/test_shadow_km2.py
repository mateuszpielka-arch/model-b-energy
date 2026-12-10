from datetime import date, datetime, time, timedelta, timezone
import unittest

from shadow_km2 import WARSAW, run, select_snapshot


def fixture():
    rows = []
    for i in range(7):
        day = date(2026, 11, 1) + timedelta(days=i)
        gate = datetime.combine(day - timedelta(days=1), time(9, 50), WARSAW)
        jwcd = [10_000 + i * 100 + h for h in range(24)]
        prices = [-22_000 + 2 * x + h for h, x in enumerate(jwcd)]
        rows.append({"day": day.isoformat(), "snapshots": [
            {"id": i, "published_at": (gate-timedelta(minutes=40)).isoformat(),
             "available_at": (gate-timedelta(minutes=20)).isoformat(), "jwcd_mw": jwcd},
            {"id": f"late-{i}", "published_at": (gate-timedelta(minutes=1)).isoformat(),
             "available_at": (gate+timedelta(minutes=1)).isoformat(), "jwcd_mw": [0]*24}],
            "actual": {"available_at": (gate+timedelta(hours=1)).isoformat(),
                       "fix1_pln_mwh": prices},
            "origin_at": gate.isoformat(), "frozen_prices": [x+10 for x in prices]})
    return rows


class KM2Test(unittest.TestCase):
    def run_fixture(self, rows, **kwargs):
        return run(rows, windows=(2, 3), k=2, **kwargs)

    def test_exact_linear_prices_including_negative_and_shared_folds(self):
        result = self.run_fixture(fixture(), require_frozen=True)
        for w in (2, 3):
            metric = result["matched_frozen_metrics"][f"ols_{w}d"]
            self.assertEqual(metric["pooled"]["mae"], 0)
            self.assertEqual(metric["hours"]["H01"]["rmse"], 0)
            self.assertEqual(metric["hours"]["H24"]["n"], 4)
        self.assertEqual(result["matched_frozen_metrics"]["frozen"]["pooled"]["mae"], 10)
        self.assertTrue(all(isinstance(f["snapshot_id"], int) for f in result["folds"]))

    def test_label_not_available_until_after_origin_is_not_used(self):
        rows = fixture()
        rows[2]["actual"]["available_at"] = rows[4]["actual"]["available_at"]
        result = self.run_fixture(rows)
        self.assertEqual(result["skipped"][rows[3]["day"]], "INSUFFICIENT_PRE_ORIGIN_TRAINING")
        self.assertEqual(result["skipped"][rows[4]["day"]], "INSUFFICIENT_PRE_ORIGIN_TRAINING")

    def test_own_actual_cannot_affect_same_day_prediction(self):
        rows = fixture()
        a = self.run_fixture(rows)["folds"][0]
        rows[3]["actual"]["fix1_pln_mwh"] = [-999]*24
        b = self.run_fixture(rows)["folds"][0]
        self.assertEqual(a["predictions"], b["predictions"])

    def test_frozen_is_excluded_before_its_issuance(self):
        result = self.run_fixture(fixture(), cutoff=time(9, 35), require_frozen=True)
        self.assertEqual(result["folds"], [])
        self.assertEqual(result["skipped"]["2026-11-07"], "NO_COMPARABLE_FROZEN")

    def test_naive_timestamp_refused(self):
        row = dict(fixture()[0]["snapshots"][0], published_at="2026-10-31T09:10:00")
        with self.assertRaisesRegex(ValueError, "Timezone-aware"):
            select_snapshot([row], datetime(2026, 11, 1, tzinfo=timezone.utc))

    def test_duplicate_day_and_dst_are_not_silently_counted(self):
        rows = fixture()
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.run_fixture(rows + rows[:1])
        result = self.run_fixture(rows + [{"day": "2026-10-25"}])
        self.assertEqual(result["skipped"]["2026-10-25"], "DST_UTC_MAPPING_REQUIRED")

    def test_ensemble_is_fixed_weight_not_fit_on_test_outcomes(self):
        for fold in self.run_fixture(fixture())["folds"]:
            p = fold["predictions"]
            for mixed, reg, analog in zip(p["ensemble"], p["ols_3d"], p["analogs"]):
                self.assertAlmostEqual(mixed, .7*reg+.3*analog, places=10)
            self.assertTrue(all(n < fold["day"] for n in fold["analog_days"]))


if __name__ == "__main__":
    unittest.main()
