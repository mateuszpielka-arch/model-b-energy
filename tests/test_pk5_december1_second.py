"""Two real December 1 captures retain row-level publication and revision evidence."""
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
DAY = date(2026, 12, 1)


class SecondDecember1Tests(unittest.TestCase):
    def test_newer_whole_profile_wins_in_both_orders_without_changing_sources(self):
        paths = [ROOT / ('tests/fixtures/pse_pk5_delivery_2026-12-01' + suffix) / 'capture.json'
                 for suffix in ('', '_second')]
        files = {p: p.read_bytes() for path in paths for p in path.parent.iterdir() if p.is_file()}
        self.assertEqual(len(files), 4)
        entries = [json.loads(p.read_text()) for p in paths]
        latest = entries[-1]
        self.assertEqual((latest['http_status'], latest['rows'], latest['bytes']), (200, 24, 18670))
        self.assertEqual(latest['url'],
            'https://api.raporty.pse.pl/api/pk5l-wp?%24filter=business_date+eq+%272026-12-01%27')
        self.assertEqual(latest['response_url'], latest['url'])
        self.assertEqual(latest['retrieved_at_utc'], '2026-11-30T01:16:48.328745+00:00')
        self.assertEqual(latest['retrieval_completed_at_utc'], '2026-11-30T01:16:55.648750+00:00')
        self.assertEqual(latest['raw_sha256'],
                         '5abe677526d4441ed0be77c0468ea3e788d0d368cf9a4d561868c54b14f567ce')
        self.assertEqual(latest['snapshot_id'],
                         'pk5-capture-sha256:fb9013c5c70cb3e3d4094402d5f5710be04ad895e59ba5364178278524ef54fe')
        originals = []
        for path, entry in zip(paths, entries, strict=True):
            raw = gzip.decompress((path.parent / entry['raw_file']).read_bytes())
            self.assertEqual(sha256(raw).hexdigest(), entry['raw_sha256'])
            self.assertEqual(len(raw), entry['bytes'])
            rows = json.loads(raw, parse_float=Decimal)['value']
            self.assertEqual(len(rows), 24)
            self.assertEqual({r['business_date'] for r in rows}, {DAY.isoformat()})
            original = {
                datetime.fromisoformat(r['plan_dtime_utc']).replace(tzinfo=timezone.utc)-timedelta(hours=1):
                    (Decimal(r['fcst_gen_unit_stor_prov']),
                     datetime.fromisoformat(r['publication_ts_utc']).replace(tzinfo=timezone.utc))
                for r in rows}
            originals.append(original)
            self.assertEqual(sorted(original), [datetime(2026, 11, 30, 23, tzinfo=timezone.utc)
                                               + timedelta(hours=h) for h in range(24)])
            snapshot = load_pk5_snapshot(path, day=DAY)
            self.assertEqual({r['period_start_utc']: (r['jwcd_mw'], r['publication_ts'])
                              for r in snapshot['rows']}, original)
            self.assertEqual(snapshot['id'], entry['snapshot_id'])
            self.assertLess(snapshot['retrieved_at'], snapshot['retrieval_completed_at'])
            self.assertLess(snapshot['retrieval_completed_at'], cutoff_for_day(DAY))
            for r in snapshot['rows']:
                self.assertLessEqual(r['publication_ts'], snapshot['retrieved_at'])
                self.assertLessEqual(r['publication_ts'], cutoff_for_day(DAY))
        self.assertTrue(all(originals[1][p][1] > originals[0][p][1] for p in originals[0]))
        changed = sorted(p.isoformat() for p in originals[0] if originals[0][p][0] != originals[1][p][0])
        self.assertEqual(len(changed), 24)
        expected = audit_pk5_captures(paths, day=DAY)
        self.assertEqual(expected['selected_snapshot_id'], latest['snapshot_id'])
        self.assertEqual(expected['cutoff_utc'], '2026-11-30T08:50:00+00:00')
        self.assertEqual({datetime.fromisoformat(r['period_start_utc']):
                          (Decimal(r['jwcd_mw']), datetime.fromisoformat(r['publication_ts_utc']))
                          for r in expected['selected_rows']}, originals[1])
        self.assertEqual(dict(Counter(r['publication_ts_utc'] for r in expected['selected_rows'])),
                         {'2026-11-30T01:04:16.186000+00:00': 10,
                          '2026-11-30T01:13:27.279000+00:00': 14})
        self.assertEqual((expected['selected_rows'][0]['jwcd_mw'],
                          expected['selected_rows'][-1]['jwcd_mw']), ('11837.00000', '12448.00000'))
        self.assertEqual(expected['rejected_captures'], [dict(
            snapshot_id=entries[0]['snapshot_id'], reason='SUPERSEDED_JWCD_PUBLICATIONS')])
        differences = {r['snapshot_id']: r for r in expected['revision_differences_from_selected']}
        self.assertEqual(differences[entries[0]['snapshot_id']]['changed_periods_utc'], changed)
        self.assertEqual(differences[latest['snapshot_id']]['changed_periods'], 0)
        for ordered in (paths, list(reversed(paths))):
            self.assertEqual(audit_pk5_captures(ordered, day=DAY), expected)
            result = subprocess.run([sys.executable, str(ROOT / 'shadow_pk5_audit.py'),
                '--day', DAY.isoformat(), '--require-selection', *map(str, ordered)],
                capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, '')
            self.assertEqual(json.loads(result.stdout), expected)
        self.assertEqual({p: p.read_bytes() for p in files}, files)


if __name__ == '__main__':
    unittest.main()
