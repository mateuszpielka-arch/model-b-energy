"""Genuine late-captured Fix1 without an invented pre-cutoff PK5 source pair."""
import csv
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
import unittest

from shadow_asof import cutoff_for_day
from shadow_ingest_manifest import load_batches
from shadow_postgres_archive import archive_batch, connect_test_database, initialize
from shadow_scoring import expected_periods
from shadow_source_history import load_history_day
from tge_parser_safe import parse_complete_standard_day
from tools.capture_tge_validation import extract_reference

DIRECTORY = Path(__file__).parent / 'fixtures/tge_delivery_2026-11-29'
DAY = date(2026, 11, 29)
DSN = os.environ.get('FIX1_SHADOW_TEST_DSN')


class November29SourcesTests(unittest.TestCase):
    def test_real_fix1_parser_xpath_and_reference_agree_without_inventing_pk5(self):
        files = {p: p.read_bytes() for p in DIRECTORY.iterdir() if p.is_file()}
        self.assertEqual(len(files), 3)
        manifest = json.loads((DIRECTORY / 'manifest.json').read_text())
        self.assertEqual(manifest['errors'], [])
        entry, = manifest['entries']
        self.assertEqual(entry['url'], 'https://tge.pl/energia-elektryczna-rdn?dateShow=28-11-2026')
        self.assertEqual((entry['session_date'], entry['http_status'], entry['hours']), ('2026-11-28', 200, 24))
        self.assertEqual(entry['retrieval_started_at_utc'], '2026-11-30T09:15:19.448273+00:00')
        self.assertEqual(entry['retrieved_at_utc'], '2026-11-30T09:15:30.469824+00:00')
        (batch, raw), = load_batches(DIRECTORY / 'manifest.json')
        reference = (DIRECTORY / entry['reference_file']).read_bytes()
        self.assertEqual(len(raw), 423079)
        self.assertEqual(entry['bytes'], len(raw))
        self.assertEqual(sha256(raw).hexdigest(), entry['raw_sha256'])
        self.assertEqual(entry['raw_sha256'],
                         'f0c03d8543b58cec785f838be79aa1dd43b0dc87f39ff4fb3f2e65c8378da207')
        self.assertEqual(sha256(reference).hexdigest(), entry['reference_sha256'])
        self.assertEqual(entry['reference_sha256'],
                         'd2a5671735e38ed09ab3688818565c029d247341e16ee833afe210ea2f189eca')
        self.assertLess(datetime.fromisoformat(entry['retrieval_started_at_utc']), batch.retrieved_at)
        rows = list(csv.DictReader(reference.decode().splitlines()))
        independent = extract_reference(raw, DAY.isoformat())
        parsed = parse_complete_standard_day(raw.decode(), DAY.isoformat(), exact=True)
        self.assertEqual(len(rows), 24)
        self.assertEqual(independent, [(r['hour'], Decimal(r['price_pln_mwh'])) for r in rows])
        self.assertEqual(parsed, dict(enumerate((price for _, price in independent), 1)))
        self.assertEqual([r['period_start_utc'] for r in rows],
                         [p.isoformat() for p in expected_periods(DAY)])
        self.assertEqual(batch.rows, tuple(zip(expected_periods(DAY),
                                              (price for _, price in independent), strict=True)))
        self.assertEqual((parsed[1], parsed[24]), (Decimal('516.59'), Decimal('624.20')))
        for target in (DAY, date(2026, 11, 30), date(2026, 12, 1)):
            self.assertGreater(batch.retrieved_at, cutoff_for_day(target))
        with self.assertRaisesRegex(ValueError, 'At least one PK5 capture path required'):
            load_history_day(DIRECTORY / 'manifest.json', [])
        self.assertEqual({p: p.read_bytes() for p in files}, files)


@unittest.skipUnless(DSN, 'Set FIX1_SHADOW_TEST_DSN for isolated PostgreSQL integration')
class November29PostgresTests(unittest.TestCase):
    def test_real_fix1_insert_and_replay_preserve_one_day_and_original_evidence(self):
        files = {p: p.read_bytes() for p in DIRECTORY.iterdir() if p.is_file()}
        (batch, raw), = load_batches(DIRECTORY / 'manifest.json')
        with connect_test_database(DSN) as conn:
            initialize(conn)
            conn.execute('TRUNCATE fix1_shadow_test.quarantine, fix1_shadow_test.prices, '
                         'fix1_shadow_test.batches RESTART IDENTITY CASCADE')
            self.assertEqual(archive_batch(conn, batch, raw), 'INSERT')
            queries = ('SELECT * FROM fix1_shadow_test.batches ORDER BY id',
                       'SELECT * FROM fix1_shadow_test.prices ORDER BY period_start_utc',
                       'SELECT * FROM fix1_shadow_test.quarantine ORDER BY batch_id')
            saved = [conn.execute(sql).fetchall() for sql in queries]
            self.assertEqual([len(records) for records in saved], [1, 24, 0])
            self.assertEqual(conn.execute('SELECT period_start_utc, price FROM '
                'fix1_shadow_test.prices ORDER BY period_start_utc').fetchall(), list(batch.rows))
            stored_raw, stored_url, stored_at = conn.execute('SELECT raw_html, source_url, '
                'retrieved_at FROM fix1_shadow_test.batches').fetchone()
            self.assertEqual((bytes(stored_raw), stored_url, stored_at),
                             (raw, batch.source_url, batch.retrieved_at))
            for _ in range(2):
                self.assertEqual(archive_batch(conn, batch, raw), 'REPLAY')
                self.assertEqual([conn.execute(sql).fetchall() for sql in queries], saved)
        self.assertEqual({p: p.read_bytes() for p in files}, files)


if __name__ == '__main__':
    unittest.main()
