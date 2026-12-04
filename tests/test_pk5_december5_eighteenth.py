"""Eighteen real December 5 captures preserve whole-profile revision evidence."""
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
DAY = date(2026, 12, 5)


class EighteenthDecember5Tests(unittest.TestCase):
    def test_latest_publications_choose_whole_eighteenth_profile_at_each_position(self):
        paths = [ROOT / ('tests/fixtures/pse_pk5_delivery_2026-12-05' + suffix) / 'capture.json'
                 for suffix in ('', '_second', '_third', '_fourth', '_fifth', '_sixth', '_seventh', '_eighth', '_ninth', '_tenth', '_eleventh', '_twelfth', '_thirteenth', '_fourteenth', '_fifteenth', '_sixteenth', '_seventeenth', '_eighteenth')]
        files = {p: p.read_bytes() for path in paths for p in path.parent.iterdir() if p.is_file()}
        self.assertEqual(len(files), 36)
        entries = [json.loads(p.read_text()) for p in paths]
        latest = entries[-1]
        self.assertEqual((latest['http_status'], latest['rows'], latest['bytes']), (200, 24, 18567))
        self.assertEqual(latest['url'],
            'https://api.raporty.pse.pl/api/pk5l-wp?%24filter=business_date+eq+%272026-12-05%27')
        self.assertEqual(latest['response_url'], latest['url'])
        self.assertEqual(latest['retrieved_at_utc'], '2026-12-04T06:19:15.362804+00:00')
        self.assertEqual(latest['retrieval_completed_at_utc'], '2026-12-04T06:19:22.331521+00:00')
        self.assertEqual(latest['raw_sha256'],
                         'd55ae3b836749a84543d9d7e1bc33dd0de64ac2446dd8a6f3ddb4c2996beb2bc')
        self.assertEqual(latest['snapshot_id'],
                         'pk5-capture-sha256:60ebf80ba02b567497450739a2cd78ed69bfe30620f5465071ff3ea49e7eaef4')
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
            self.assertEqual(sorted(original), [datetime(2026, 12, 4, 23, tzinfo=timezone.utc)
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
        self.assertEqual(sum(originals[-1][p][1] > originals[-2][p][1] for p in originals[-2]), 24)
        self.assertEqual(sum(originals[-1][p][1] == originals[-2][p][1] for p in originals[-2]), 0)
        expected = audit_pk5_captures(paths, day=DAY)
        self.assertEqual(expected['selected_snapshot_id'], latest['snapshot_id'])
        self.assertEqual(expected['cutoff_utc'], '2026-12-04T08:50:00+00:00')
        self.assertEqual({datetime.fromisoformat(r['period_start_utc']):
                          (Decimal(r['jwcd_mw']), datetime.fromisoformat(r['publication_ts_utc']))
                          for r in expected['selected_rows']}, originals[-1])
        self.assertEqual(dict(Counter(r['publication_ts_utc'] for r in expected['selected_rows'])),
                         {'2026-12-04T06:05:56.533000+00:00': 22, '2026-12-04T05:55:31.572000+00:00': 2})
        self.assertEqual((expected['selected_rows'][0]['jwcd_mw'],
                          expected['selected_rows'][-1]['jwcd_mw']), ('13610.00000', '13565.00000'))
        self.assertEqual({r['snapshot_id'] for r in expected['rejected_captures']},
                         {e['snapshot_id'] for e in entries[:-1]})
        self.assertEqual({r['reason'] for r in expected['rejected_captures']},
                         {'SUPERSEDED_JWCD_PUBLICATIONS'})
        differences = {r['snapshot_id']: r for r in expected['revision_differences_from_selected']}
        for entry, original, count in zip(entries[:-1], originals[:-1], (24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 23, 24), strict=True):
            self.assertTrue(all(originals[-1][p][1] >= original[p][1] for p in original))
            changed = sorted(p.isoformat() for p in original if original[p][0] != originals[-1][p][0])
            self.assertEqual(len(changed), count)
            self.assertEqual(differences[entry['snapshot_id']]['changed_periods_utc'], changed)
        self.assertEqual(differences[latest['snapshot_id']]['changed_periods'], 0)
        for prior in (paths[:-1], list(reversed(paths[:-1]))):
            for position in range(18):
                self.assertEqual(audit_pk5_captures(prior[:position]+[paths[-1]]+prior[position:],
                                                  day=DAY), expected)
        for ordered in (paths, list(reversed(paths))):
            result = subprocess.run([sys.executable, str(ROOT / 'shadow_pk5_audit.py'),
                '--day', DAY.isoformat(), '--require-selection', *map(str, ordered)],
                capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, '')
            self.assertEqual(json.loads(result.stdout), expected)
        self.assertEqual({p: p.read_bytes() for p in files}, files)


if __name__ == '__main__':
    unittest.main()
