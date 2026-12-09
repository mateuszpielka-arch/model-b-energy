"""Offline DST regression, no production or HTTP access.

TGE reported that the October 25 RDN publication originally lacked hour 2a:
https://tge.pl/rss-komunikaty-tge (2026-10-27 and 2026-11-17).
The label-to-time evidence here is synthetic, not a reconstruction of TGE.
"""
import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from shadow_dst_intervals import bind_verified_periods
from shadow_scoring import expected_periods, score_day


class ShadowDSTIntervalsTest(unittest.TestCase):
    def setUp(self):
        self.day = date(2026, 10, 25)
        start = datetime(2026, 10, 24, 22, tzinfo=timezone.utc)
        self.starts = {
            label: start + timedelta(hours=i)
            for i, label in enumerate(["first", "second", "early-02", "late-02"]
                                      + [f"remaining-{n}" for n in range(21)])
        }
        self.rows = [(label, Decimal(i) - 7) for i, label in enumerate(self.starts)]

    def test_repeated_local_hour_remains_two_distinct_utc_intervals(self):
        result = bind_verified_periods(self.day, reversed(self.rows), self.starts)
        self.assertEqual(len(result), 25)
        early, late = result[2:4]
        self.assertEqual((early[1], late[1]), ("early-02", "late-02"))
        self.assertEqual((early[0].hour, late[0].hour), (0, 1))
        warsaw = ZoneInfo("Europe/Warsaw")
        self.assertEqual([x[0].astimezone(warsaw).hour for x in (early, late)], [2, 2])
        self.assertEqual([x[0].astimezone(warsaw).fold for x in (early, late)], [0, 1])

    def test_original_publication_missing_a_period_is_rejected(self):
        without_repeat = [(label, v) for label, v in self.rows if label != "late-02"]
        with self.assertRaisesRegex(ValueError, "delivery calendar"):
            bind_verified_periods(self.day, without_repeat, self.starts)

    def test_twenty_five_rows_with_two_labels_on_one_utc_start_still_fail(self):
        starts = dict(self.starts, **{"late-02": self.starts["early-02"]})
        with self.assertRaisesRegex(ValueError, "Duplicate UTC"):
            bind_verified_periods(self.day, self.rows, starts)

    def test_unverified_or_naive_interval_mapping_is_rejected(self):
        for value in (None, datetime(2026, 10, 25, 2)):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "timezone-aware"):
                bind_verified_periods(self.day, self.rows,
                                      dict(self.starts, **{"late-02": value}))

    def test_order_and_label_differences_do_not_change_scoring(self):
        px = bind_verified_periods(self.day, reversed(self.rows), self.starts)
        starts = {f"PK5--{label}": period for label, period in self.starts.items()}
        forecast = [(f"PK5--{label}", value + 1) for label, value in self.rows]
        fw = bind_verified_periods(self.day, forecast, starts)
        before = datetime(2026, 10, 24, 6, tzinfo=timezone.utc)
        result = score_day(
            day=self.day, forecast=[(p, v) for p, _, v in fw],
            actual=[(p, v) for p, _, v in px], forecast_id="synthetic",
            model_version="test", actual_version="synthetic", forecast_status="SHADOW",
            actual_verified=True, issued_at=before, publication_ts=before, retrieved_at=before,
        )
        self.assertEqual((result.periods, result.mae), (25, Decimal(1)))

    def test_spring_calendar_accepts_23_not_24(self):
        day = date(2026, 3, 29)
        periods = expected_periods(day)
        self.assertEqual(len(periods), 23)
        starts = {str(i): p for i, p in enumerate(periods)}
        rows = [(label, i) for i, label in enumerate(starts)]
        self.assertEqual(len(bind_verified_periods(day, rows, starts)), 23)
        with self.assertRaisesRegex(ValueError, "Unexpected UTC"):
            bind_verified_periods(day, rows + [("extra", 0)],
                                  dict(starts, extra=periods[-1] + timedelta(hours=1)))


if __name__ == "__main__":
    unittest.main()
