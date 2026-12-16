from datetime import date, datetime, time, timedelta, timezone
import unittest

from shadow_km2 import WARSAW, peak_diagnostic, run, select_snapshot
from shadow_scoring import expected_periods, score_day


def fixture(n=7, start=date(2026, 11, 1)):
    rows = []
    for i in range(n):
        day = start + timedelta(days=i)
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

    def pinned_fixture(self, n=7, start=date(2026, 11, 1)):
        rows = fixture(n, start)
        for row in rows:
            snap = row["snapshots"][0]
            snap["payload_hash"] = f'hash-{snap["id"]}'
            snap["availability_evidence_id"] = f'snapshot-event-{snap["id"]}'
            row["actual"].update(version=f'fix1-v1-{row["day"]}',
                                 version_evidence_id=f'tge-price-observation-{row["day"]}')
            row.update(frozen_forecast_id=100+snap["id"],
                       frozen_snapshot_id=snap["id"], frozen_snapshot_hash=snap["payload_hash"])
        return rows

    def test_same_input_keeps_frozen_snapshot_even_when_newer_is_admissible(self):
        rows = self.pinned_fixture()
        target = rows[-1]
        newer = target["snapshots"][1]
        newer["available_at"] = target["origin_at"]
        self.assertEqual(self.run_fixture(rows)["folds"][-1]["snapshot_id"], "late-6")
        pinned = self.run_fixture(rows, same_frozen_input=True)["folds"][-1]
        self.assertEqual((pinned["snapshot_id"], pinned["snapshot_hash"],
                          pinned["frozen_forecast_id"]), (6, "hash-6", 106))

    def test_same_input_rejects_hash_mismatch_missing_identity_and_late_snapshot(self):
        for kind, reason in [
            ("hash", "FROZEN_SNAPSHOT_MISMATCH"), ("missing", "NO_FROZEN_SNAPSHOT_IDENTITY"),
            ("late", "FROZEN_SNAPSHOT_NOT_PRE_CUTOFF"), ("duplicate", "FROZEN_SNAPSHOT_MISMATCH"),
        ]:
            with self.subTest(kind=kind):
                rows = self.pinned_fixture()
                target = rows[-1]
                if kind == "hash":
                    target["frozen_snapshot_hash"] = "different"
                elif kind == "missing":
                    del target["frozen_forecast_id"]
                elif kind == "duplicate":
                    target["snapshots"].append(dict(target["snapshots"][0]))
                else:
                    target["snapshots"][0]["available_at"] = target["snapshots"][1]["available_at"]
                result = self.run_fixture(rows, same_frozen_input=True)
                self.assertEqual(result["skipped"][target["day"]], reason)

    def test_revised_actual_versions_produce_distinct_scoring_identities(self):
        day = date(2026, 11, 6)
        periods = expected_periods(day)
        at = datetime(2026, 11, 5, 6, tzinfo=timezone.utc)
        common = dict(day=day, forecast=[(p, 10) for p in periods], forecast_id="same-frozen",
                      model_version="90d", forecast_status="FROZEN", actual_verified=True,
                      issued_at=at, publication_ts=at, retrieved_at=at)
        first = score_day(**common, actual=[(p, 12) for p in periods], actual_version="v1")
        replay = score_day(**common, actual=[(p, 12) for p in periods], actual_version="v1")
        corrected = score_day(**common, actual=[(p, 14) for p in periods], actual_version="v2")
        self.assertEqual(first, replay)
        self.assertNotEqual(first.identity, corrected.identity)
        self.assertEqual((first.mae, corrected.mae), (2, 4))

    def test_peak_lag_and_error_at_actual_peak_not_at_forecast_peak(self):
        actual, forecast = [1] * 24, [1] * 24
        actual[14], actual[19] = 100, 79
        forecast[14], forecast[19] = 44, 80
        result = peak_diagnostic(forecast, actual)
        self.assertEqual((result["actual_peak_hour"], result["forecast_peak_hour"]), (15, 20))
        self.assertEqual((result["lag_hours"], result["error_at_actual_peak"]), (5, -56))
        self.assertFalse(result["within_one_hour"])

    def test_earliest_tied_peaks_are_labeled_and_one_hour_early_counts(self):
        actual, forecast = [-10] * 24, [-11] * 24
        actual[10] = actual[12] = -1
        forecast[9] = forecast[10] = -2
        result = peak_diagnostic(forecast, actual)
        self.assertEqual((result["actual_peak_hour"], result["forecast_peak_hour"]), (11, 10))
        self.assertEqual(result["lag_hours"], -1)
        self.assertTrue(result["within_one_hour"])
        self.assertTrue(result["actual_peak_tie"] and result["forecast_peak_tie"])

    def test_peak_summary_matches_frozen_comparison_days(self):
        rows = self.pinned_fixture()
        rows[-1]["frozen_prices"] = None
        result = self.run_fixture(rows)
        self.assertEqual(result["metrics"]["ols_3d"]["peak"]["n_days"], 4)
        self.assertEqual(result["matched_frozen_metrics"]["ols_3d"]["peak"]["n_days"], 3)
        f = result["matched_frozen_metrics"]["frozen"]["peak"]
        self.assertEqual((f["median_lag_hours"], f["within_one_hour_rate"],
                          f["bias_at_actual_peak"]), (0, 1, 10))

    def test_three_hour_shortfall_uses_observed_prices_in_selected_block(self):
        actual, forecast = [0] * 24, [0] * 24
        actual[13:16] = [100, 100, 100]
        actual[7:10] = [85, 90, 95]
        forecast[7:10] = [60, 60, 60]
        forecast[19] = 100
        peak = peak_diagnostic(forecast, actual)
        b = peak["block3"]
        self.assertEqual(peak["forecast_peak_hour"], 20)
        self.assertEqual((b["selected_start_hour"], b["actual_best_start_hour"]), (8, 14))
        self.assertEqual(b["realized_value_shortfall"], 10)
        self.assertEqual(b["forecast_error_in_actual_best_block"], -100)

    def test_three_hour_block_never_wraps_and_flags_exact_ties(self):
        actual, forecast = [-20] * 24, [-20] * 24
        actual[-3:] = [-2, -2, -2]
        forecast[0:3] = [-10, -10, -10]
        forecast[-3:] = [-10, -10, -10]
        b = peak_diagnostic(forecast, actual)["block3"]
        self.assertEqual((b["selected_start_hour"], b["actual_best_start_hour"]), (1, 22))
        self.assertTrue(b["forecast_tie"])
        self.assertEqual(b["realized_value_shortfall"], 18)

    def test_three_hour_summary_uses_matched_frozen_days(self):
        result = self.run_fixture(self.pinned_fixture(), same_frozen_input=True)
        for report in result["matched_frozen_metrics"].values():
            self.assertEqual(report["peak"]["n_days"], 4)
            self.assertGreaterEqual(report["peak"]["block3"]["mean_realized_value_shortfall"], 0)

    def test_strict_30d_rejects_hashless_history_at_coverage_boundary(self):
        rows = self.pinned_fixture(25, date(2026, 11, 10))
        for row in rows[:-1]:
            del row["frozen_prices"]  # Original linkage may exist without its output vector.
        unproven = rows[0]
        fingerprint = unproven["snapshots"][0].pop("payload_hash")
        out = run(rows, windows=(30,), same_frozen_input=True)
        self.assertEqual(out["skipped"][unproven["day"]], "FROZEN_SNAPSHOT_MISMATCH")
        self.assertEqual(out["skipped"][rows[-1]["day"]], "INSUFFICIENT_PRE_ORIGIN_TRAINING")
        self.assertEqual(out["folds"], [])
        unproven["snapshots"][0]["payload_hash"] = fingerprint
        out = run(rows, windows=(30,), same_frozen_input=True)
        self.assertEqual(len(out["folds"]), 1)
        fold = out["folds"][0]
        self.assertEqual(len(fold["training_evidence"]), 24)
        first = fold["training_evidence"][unproven["day"]]
        self.assertEqual((first["snapshot_id"], first["snapshot_hash"]), (0, fingerprint))
        self.assertEqual(first["actual_version"], unproven["actual"]["version"])
        self.assertEqual(first["snapshot_availability_evidence_id"], "snapshot-event-0")

    def test_strict_history_needs_original_link_availability_and_actual_version(self):
        rows = self.pinned_fixture()
        for row in rows[:3]:
            del row["frozen_prices"]
        del rows[0]["frozen_snapshot_id"]
        del rows[1]["snapshots"][0]["availability_evidence_id"]
        del rows[2]["actual"]["version_evidence_id"]
        out = self.run_fixture(rows, same_frozen_input=True)
        self.assertEqual([out["skipped"][row["day"]] for row in rows[:3]],
                         ["NO_FROZEN_SNAPSHOT_IDENTITY",
                          "NO_SNAPSHOT_AVAILABILITY_EVIDENCE", "NO_ACTUAL_VERSION_EVIDENCE"])

    def test_pre_gate_but_post_issue_revision_not_used_for_history(self):
        rows = self.pinned_fixture()
        row = rows[0]
        del row["frozen_prices"]
        at = datetime.fromisoformat(row["origin_at"]) - timedelta(minutes=10)
        row["origin_at"] = at.isoformat()
        unknown = row["snapshots"][1]
        unknown["available_at"] = (at + timedelta(minutes=5)).isoformat()
        unknown["published_at"] = (at + timedelta(minutes=1)).isoformat()
        r = self.run_fixture(rows, same_frozen_input=True)
        ev = r["folds"][0]["training_evidence"][row["day"]]
        self.assertEqual(ev["snapshot_id"], 0)

    def test_jwcd_timing_uses_pinned_input_without_price_metrics(self):
        rows = self.pinned_fixture()
        target = rows[-1]
        target["snapshots"][0]["jwcd_mw"] = [1000]*24
        target["snapshots"][0]["jwcd_mw"][4:7] = [1900, 2000, 1900]
        target["actual"]["fix1_pln_mwh"] = [0]*24
        target["actual"]["fix1_pln_mwh"][4:7] = [90, 100, 90]
        report = self.run_fixture(rows, same_frozen_input=True)
        fold = report["folds"][-1]
        timing = fold["jwcd_timing"]
        self.assertEqual(timing["forecast_peak_hour"], 6)
        self.assertEqual(timing["block3"]["selected_start_hour"], 5)
        self.assertEqual(timing["block3"]["realized_value_shortfall"], 0)
        self.assertNotIn("error_at_actual_peak", timing)
        self.assertNotIn("forecast_error_in_actual_best_block", timing["block3"])
        self.assertNotIn("jwcd", fold["predictions"])
        self.assertNotIn("jwcd", report["matched_frozen_metrics"])
        summary = report["same_input_timing_metrics"]
        self.assertEqual(summary["jwcd"]["n_days"], summary["frozen"]["n_days"])
        self.assertEqual(summary["jwcd"]["exact_peak_rate"], 1)
        self.assertEqual(self.run_fixture(rows)["same_input_timing_metrics"], {})


if __name__ == "__main__":
    unittest.main()
