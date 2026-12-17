"""Exercise the forecast CLI against an isolated in-memory DB adapter."""

from datetime import datetime
import io
import json
from contextlib import redirect_stdout
import unittest
from unittest.mock import patch

import forecast


class DbAdapter:
    """Small adapter for the SQL used in forecast.main; no live writes."""
    def __init__(self):
        self.snap = None
        self.record = None
        self.inserts = 0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def cursor(self):
        return self

    def commit(self):
        pass

    def fetchone(self):
        return self.result

    def execute(self, query, args=()):
        query = query.lstrip()
        if query.startswith("CREATE "):
            self.result = None
        elif query.startswith("SELECT id,payload,retrieved_at_utc "):
            self.result = self.snap
        elif query.startswith(("SELECT id FROM model.forecasts ",
                               "SELECT id,snapshot_id FROM model.forecasts ")):
            width = 2 if query.startswith("SELECT id,snapshot_id") else 1
            self.result = self.record[:width] if self.record else None
        elif query.startswith("INSERT INTO model.forecasts"):
            self.record = (41, args[1], json.loads(args[4]), args[5])
            self.inserts += 1
            self.result = (41,)
        else:
            raise AssertionError(query)


def snapshot(sid, mw, publication):
    return sid, {"pk5l-wp": [
        {"period": f"{h:02d}-{h+1:02d}", forecast.JWCD_FIELD: mw,
         "publication_ts": publication}
        for h in range(24)
    ]}, None


class ReplayTest(unittest.TestCase):
    def test_replay_does_not_publish_candidate_as_original(self):
        db = DbAdapter()
        def issue(snap):
            db.snap = snap
            buf = io.StringIO()
            with (patch.dict(forecast.os.environ, {
                    "DATABASE_URL": "unused", "BUSINESS_DATE": "2026-12-18",
                    "FORECAST_STATUS": "FROZEN"}),
                  patch.object(forecast.psycopg, "connect", return_value=db),
                  patch.object(forecast, "datetime") as clock,
                  redirect_stdout(buf)):
                clock.now.return_value = datetime(2026, 12, 17, 8, 0)
                forecast.main()
            return json.loads(buf.getvalue())

        first = issue(snapshot(101, 10000, "2026-12-17 06:00:00"))
        original_record = db.record
        self.assertEqual(first["event"], "forecast_saved")
        self.assertEqual((first["forecast_id"], first["snapshot_id"]), (41, 101))
        self.assertEqual(first["prices"], original_record[2])
        self.assertEqual(first["publication_ts"], original_record[3])

        replay = issue(snapshot(102, 15000, "2026-12-17 07:00:00"))
        self.assertEqual(replay, {"event": "forecast_already_frozen",
                                  "day": "2026-12-18", "forecast_id": 41,
                                  "snapshot_id": 101, "model_version": forecast.MODEL_VERSION,
                                  "status": "FROZEN"})
        self.assertEqual(db.record, original_record)
        self.assertEqual(db.inserts, 1)


if __name__ == "__main__":
    unittest.main()
