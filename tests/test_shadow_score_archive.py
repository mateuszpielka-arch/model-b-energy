"""Offline integration of archive scoring and a version-keyed test-only sink."""
from contextlib import closing
from copy import deepcopy
from dataclasses import asdict
from datetime import date
import json
import sqlite3
import unittest

from shadow_score_archive import score_archived_batch
from shadow_scoring import expected_periods


DAY = date(2026, 12, 19)


def fixture():
    prices = [{"start_utc": p.isoformat(), "price_pln_mwh": str(80 + i)}
              for i, p in enumerate(expected_periods(DAY))]
    return dict(
        forecast=dict(id=88, snapshot_id=98, delivery_date=DAY.isoformat(),
                      model_version="test-90d", status="FROZEN",
                      issued_at="2026-12-18T06:44:08Z", prices=prices),
        snapshot=dict(id=98, delivery_date=DAY.isoformat(), payload_hash="a"*64,
                      availability_evidence_id="fixture:persisted-snapshot",
                      published_at="2026-12-18T06:26:03Z", available_at="2026-12-18T06:32:00Z"),
        actual=dict(delivery_date=DAY.isoformat(), fetch_status="COMPLETE",
                    verified=True, version="fixture-v1", version_evidence_id="fixture:TGE-1",
                    prices=[dict(p, price_pln_mwh="100") for p in reversed(prices)]),
    )


def append_test_score(uri, score):
    if score is None:
        return
    with closing(sqlite3.connect(uri, uri=True)) as conn, conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS scores (
            forecast_id TEXT NOT NULL, model_version TEXT NOT NULL,
            actual_version TEXT NOT NULL, scoring_version TEXT NOT NULL, body TEXT NOT NULL,
            PRIMARY KEY(forecast_id, model_version, actual_version, scoring_version))""")
        conn.execute("""INSERT INTO scores VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(forecast_id, model_version, actual_version, scoring_version) DO NOTHING""",
            (*score.identity, json.dumps(asdict(score), sort_keys=True, default=str)))


class ArchiveScoringIntegration(unittest.TestCase):
    def test_waiting_complete_replay_and_corrected_prices(self):
        # Serialize first to exercise the normalization of archived JSON records.
        batch = json.loads(json.dumps(fixture()))
        uri = "file:km3_replay?mode=memory&cache=shared"
        with closing(sqlite3.connect(uri, uri=True)) as keepalive:
            waiting = deepcopy(batch)
            waiting["actual"]["fetch_status"] = "WAITING"
            waiting["actual"]["prices"] = waiting["actual"]["prices"][:-1]
            append_test_score(uri, score_archived_batch(**waiting))
            self.assertIsNone(keepalive.execute(
                "SELECT name FROM sqlite_master WHERE name = ?", ("scores",)).fetchone())

            original = score_archived_batch(**batch)
            self.assertEqual(original.periods, 24)
            self.assertAlmostEqual(float(original.mae), 216 / 24)
            self.assertEqual(original.bias, -8.5)
            append_test_score(uri, original)

            batch["actual"]["prices"].reverse()
            retry = score_archived_batch(**batch)
            self.assertEqual(original, retry)
            self.assertEqual(original.identity, retry.identity)
            append_test_score(uri, retry)

            batch["actual"]["prices"][0]["price_pln_mwh"] = "99.00"
            batch["actual"].update(version="fixture-v2", version_evidence_id="fixture:TGE-2")
            revision = score_archived_batch(**batch)
            self.assertNotEqual(original.mae, revision.mae)
            self.assertNotEqual(original.identity, revision.identity)
            append_test_score(uri, revision)
            with closing(sqlite3.connect(uri, uri=True)) as conn:
                results = conn.execute("SELECT actual_version, body FROM scores ORDER BY actual_version").fetchall()
            self.assertEqual([x[0] for x in results], ["fixture-v1", "fixture-v2"])
            self.assertEqual(json.loads(results[0][1])["mae"], str(original.mae))
            self.assertEqual(json.loads(results[1][1])["mae"], str(revision.mae))

    def test_rejected_then_complete_and_replayed(self):
        batch = fixture()
        uri = "file:km3_rejected?mode=memory&cache=shared"
        counts = []
        with closing(sqlite3.connect(uri, uri=True)) as keepalive:
            for status in ("REJECTED", "COMPLETE", "COMPLETE"):
                batch["actual"]["fetch_status"] = status
                result = score_archived_batch(**batch)
                if status == "REJECTED":
                    self.assertIsNone(result)
                append_test_score(uri, result)
                created = keepalive.execute(
                    "SELECT 1 FROM sqlite_master WHERE name = 'scores'").fetchone()
                counts.append(keepalive.execute("SELECT COUNT(*) FROM scores").fetchone()[0]
                              if created else 0)
        self.assertEqual(counts, [0, 1, 1])

    def test_rejects_later_snapshot_instead_of_exact_persisted_snapshot(self):
        batch = fixture()
        batch["snapshot"]["id"] = 99
        with self.assertRaisesRegex(ValueError, "snapshot IDs do not match"):
            score_archived_batch(**batch)

    def test_complete_label_is_not_enough(self):
        batch = fixture()
        batch["actual"]["prices"].pop()
        with self.assertRaisesRegex(ValueError, "Incomplete or mismatched"):
            score_archived_batch(**batch)
        batch = fixture()
        batch["actual"]["verified"] = False
        with self.assertRaisesRegex(ValueError, "Unverified actual batch"):
            score_archived_batch(**batch)

    def test_snapshot_availability_must_precede_issuance(self):
        batch = fixture()
        batch["snapshot"]["available_at"] = "2026-12-18T07:00:00Z"
        with self.assertRaisesRegex(ValueError, "retrieved_at is after issued_at"):
            score_archived_batch(**batch)


if __name__ == "__main__":
    unittest.main()
