"""Exercise TGE URL provenance at isolated archive/scoring writer boundaries."""
from dataclasses import replace
import os
import unittest

from shadow_postgres_archive import archive_batch, connect_test_database, initialize
from shadow_postgres_scores import initialize_scores, score_archived_day
from test_tge_november28_scores import scoring_case

DSN = os.environ.get('FIX1_SHADOW_TEST_DSN')
QUERIES = (
    'SELECT * FROM fix1_shadow_test.batches ORDER BY id',
    'SELECT * FROM fix1_shadow_test.prices ORDER BY period_start_utc',
    'SELECT * FROM fix1_shadow_test.quarantine ORDER BY batch_id',
    'SELECT * FROM fix1_shadow_test.scores ORDER BY forecast_id',
)


def state(conn):
    return [conn.execute(sql).fetchall() for sql in QUERIES]


@unittest.skipUnless(DSN, 'Set FIX1_SHADOW_TEST_DSN for isolated PostgreSQL integration')
class TGEURLPostgresBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.conn = connect_test_database(DSN)
        self.addCleanup(self.conn.close)
        initialize(self.conn)
        initialize_scores(self.conn)
        self.reset()
        self.batch, self.raw, self.reference, self.inputs, _ = scoring_case()

    def reset(self):
        self.conn.execute('TRUNCATE fix1_shadow_test.quarantine, fix1_shadow_test.prices, '
                          'fix1_shadow_test.batches RESTART IDENTITY CASCADE')

    def score(self, reference, forecast_id=None):
        inputs = self.inputs if forecast_id is None else {**self.inputs, 'forecast_id': forecast_id}
        return score_archived_day(self.conn, **inputs, reference_csv=reference,
                                  evaluated_at=self.batch.retrieved_at)

    def bad_urls(self):
        url = self.batch.source_url
        return ('\x00' + url, url.replace('tge.pl', 'tge.\npl'),
                url.replace('/energia', '/ener\tgia'), url + '\u00a0')

    def test_incoming_invalid_source_never_changes_empty_or_accepted_archive(self):
        for accepted in (False, True):
            self.reset()
            if accepted:
                self.assertEqual(archive_batch(self.conn, self.batch, self.raw), 'INSERT')
                self.assertEqual(self.score(self.reference)[0], 'INSERT')
            before = state(self.conn)
            for url in self.bad_urls():
                with self.subTest(accepted=accepted, url=url):
                    with self.assertRaisesRegex(ValueError, 'Unexpected source URL'):
                        archive_batch(self.conn, replace(self.batch, source_url=url), self.raw)
                    self.assertEqual(state(self.conn), before)
            self.assertEqual(archive_batch(self.conn, self.batch, self.raw),
                             'REPLAY' if accepted else 'INSERT')

    def test_stored_invalid_source_blocks_score_replay_and_enters_sticky_quarantine(self):
        from psycopg import DataError
        for url in self.bad_urls():
            self.reset()
            self.assertEqual(archive_batch(self.conn, self.batch, self.raw), 'INSERT')
            self.assertEqual(self.score(self.reference)[0], 'INSERT')
            # Deliberate corruption only in the disposable, explicitly guarded test DB.
            # No retained fixture or external archive is modified.
            if '\x00' in url:
                # PostgreSQL cannot retain NUL in text; verify rejection, not impossible corruption.
                before = state(self.conn)
                with self.assertRaisesRegex(DataError, 'NUL'):
                    self.conn.execute('UPDATE fix1_shadow_test.batches SET source_url = %s', (url,))
                self.assertEqual(state(self.conn), before)
                continue
            self.conn.execute('UPDATE fix1_shadow_test.batches SET source_url = %s', (url,))
            corrupted = state(self.conn)
            for reference in (self.reference, None):
                for forecast_id in (self.inputs['forecast_id'], self.inputs['forecast_id'] + ':new'):
                    with self.subTest(url=url, reference=reference is not None, forecast_id=forecast_id):
                        with self.assertRaisesRegex(ValueError, 'Unexpected source URL'):
                            self.score(reference, forecast_id)
                        self.assertEqual(state(self.conn), corrupted)
            self.assertEqual(archive_batch(self.conn, self.batch, self.raw), 'QUARANTINE')
            quarantined = state(self.conn)
            self.assertEqual(quarantined[0], corrupted[0])
            self.assertEqual(quarantined[1], corrupted[1])
            self.assertEqual(quarantined[3], corrupted[3])
            self.assertEqual(self.conn.execute(
                'SELECT reason FROM fix1_shadow_test.quarantine').fetchall(),
                [('Existing price batch has invalid Fix1 source URL',)])
            self.assertEqual(archive_batch(self.conn, self.batch, self.raw), 'QUARANTINE')
            for reference in (self.reference, None):
                for forecast_id in (self.inputs['forecast_id'], self.inputs['forecast_id'] + ':new'):
                    with self.assertRaisesRegex(ValueError, 'Quarantined delivery day'):
                        self.score(reference, forecast_id)
                    self.assertEqual(state(self.conn), quarantined)

    def test_equivalent_encoded_source_replays_without_rewriting_evidence_or_score(self):
        equivalent = replace(self.batch, source_url=self.batch.source_url.replace('dateShow', '%64ateShow'))
        self.assertNotEqual(equivalent.source_url, self.batch.source_url)
        for original, replay in ((self.batch, equivalent), (equivalent, self.batch)):
            self.reset()
            self.assertEqual(archive_batch(self.conn, original, self.raw), 'INSERT')
            status, score = self.score(self.reference)
            self.assertEqual(status, 'INSERT')
            saved = state(self.conn)
            self.assertEqual(self.conn.execute(
                'SELECT source_url FROM fix1_shadow_test.batches').fetchone(), (original.source_url,))
            for reference in (self.reference, None):
                self.assertEqual(archive_batch(self.conn, replay, self.raw), 'REPLAY')
                self.assertEqual(self.score(reference), ('REPLAY', score))
                self.assertEqual(state(self.conn), saved)


if __name__ == '__main__':
    unittest.main()
