"""Retain genuine December 6 JWCD evidence before its own issuance cutoff."""
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import unittest

from shadow_asof import cutoff_for_day
from shadow_pk5_audit import audit_pk5_captures
from shadow_source_history import load_pk5_snapshot

ROOT = Path(__file__).resolve().parents[1]
DAY = date(2026, 12, 6)
CAPTURE = ROOT / 'tests/fixtures/pse_pk5_delivery_2026-12-06/capture.json'


class December6SourceTests(unittest.TestCase):
    def test_real_jwcd_preserves_publications_utc_and_pre_cutoff_retrieval(self):
        files = {p: p.read_bytes() for p in CAPTURE.parent.iterdir() if p.is_file()}
        self.assertEqual(len(files), 2)
        entry = json.loads(CAPTURE.read_text())
        self.assertEqual((entry['http_status'], entry['rows'], entry['bytes']), (200, 24, 18590))
        self.assertEqual(entry['delivery_date'], DAY.isoformat())
        self.assertEqual(entry['url'],
            'https://api.raporty.pse.pl/api/pk5l-wp?%24filter=business_date+eq+%272026-12-06%27')
        self.assertEqual(entry['response_url'], entry['url'])
        self.assertEqual(entry['retrieved_at_utc'], '2026-12-04T09:17:53.222471+00:00')
        self.assertEqual(entry['retrieval_completed_at_utc'], '2026-12-04T09:17:59.991966+00:00')
        raw = gzip.decompress((CAPTURE.parent / entry['raw_file']).read_bytes())
        self.assertEqual(len(raw), entry['bytes'])
        self.assertEqual(sha256(raw).hexdigest(), entry['raw_sha256'])
        self.assertEqual(entry['raw_sha256'],
                         '462d40a4cdc77146e8d823fc0b170668b356ac5274152e85cb83d8b03c4c7eb8')
        self.assertEqual(entry['snapshot_id'],
                         'pk5-capture-sha256:27004fe913268e2fa0fc0785e2c67b4f65625b15f84faff9eef6fc9a62ba7304')
        original_rows = json.loads(raw, parse_float=Decimal)['value']
        self.assertEqual(len(original_rows), 24)
        self.assertEqual({r['business_date'] for r in original_rows}, {DAY.isoformat()})
        # PSE labels the period end; the canonical key is its UTC start.
        original = {
            datetime.fromisoformat(r['plan_dtime_utc']).replace(tzinfo=timezone.utc)-timedelta(hours=1):
                (Decimal(r['fcst_gen_unit_stor_prov']),
                 datetime.fromisoformat(r['publication_ts_utc']).replace(tzinfo=timezone.utc))
            for r in original_rows}
        self.assertEqual(len(original), 24)
        self.assertEqual(sorted(original), [datetime(2026, 12, 5, 23, tzinfo=timezone.utc)
                                           + timedelta(hours=h) for h in range(24)])
        snapshot = load_pk5_snapshot(CAPTURE, day=DAY)
        self.assertEqual({r['period_start_utc']: (r['jwcd_mw'], r['publication_ts'])
                          for r in snapshot['rows']}, original)
        self.assertEqual(snapshot['id'], entry['snapshot_id'])
        self.assertLess(snapshot['retrieved_at'], snapshot['retrieval_completed_at'])
        self.assertLess(snapshot['retrieval_completed_at'], cutoff_for_day(DAY))
        for row in snapshot['rows']:
            self.assertLessEqual(row['publication_ts'], snapshot['retrieved_at'])
            self.assertLessEqual(row['publication_ts'], cutoff_for_day(DAY))
        report = audit_pk5_captures([CAPTURE], day=DAY)
        self.assertEqual(report['selected_snapshot_id'], entry['snapshot_id'])
        self.assertEqual(report['cutoff_utc'], '2026-12-05T08:50:00+00:00')
        self.assertEqual(report['rejected_captures'], [])
        self.assertEqual({datetime.fromisoformat(r['period_start_utc']):
                          (Decimal(r['jwcd_mw']), datetime.fromisoformat(r['publication_ts_utc']))
                          for r in report['selected_rows']}, original)
        self.assertEqual(dict(Counter(r['publication_ts_utc'] for r in report['selected_rows'])),
                         {'2026-12-04T09:06:21.727000+00:00': 24})
        self.assertEqual((report['selected_rows'][0]['jwcd_mw'],
                          report['selected_rows'][-1]['jwcd_mw']), ('11555.00000', '12492.00000'))
        self.assertEqual(report['revision_differences_from_selected'], [dict(
            snapshot_id=entry['snapshot_id'], changed_periods=0, changed_periods_utc=[])])
        result = subprocess.run([sys.executable, str(ROOT / 'shadow_pk5_audit.py'),
            '--day', DAY.isoformat(), '--require-selection', str(CAPTURE)],
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, '')
        self.assertEqual(json.loads(result.stdout), report)
        self.assertEqual({p: p.read_bytes() for p in files}, files)


if __name__ == '__main__':
    unittest.main()
