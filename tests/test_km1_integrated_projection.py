"""Schedule-shaped atomic SHADOW + legacy-test projection acceptance."""
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime
import gzip
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from shadow_ingest_manifest import ingest_manifest
from shadow_km1_collector import main as collector
from shadow_km1_cron import main as cron
from shadow_km1_legacy_projection import initialize_legacy_test
from shadow_postgres_archive import connect_test_database, initialize
from test_shadow_km1_collector import run_cli
from test_shadow_km1_cron import fixture_raw, run_at

DSN = os.getenv('FIX1_SHADOW_TEST_DSN')
INSTANT = datetime.fromisoformat('2026-12-04T09:45:00+00:00')
FIXTURES = Path(__file__).parent / 'fixtures'


class ProjectionModeTests(unittest.TestCase):
    def test_schedule_projection_requires_strict_isolated_write_mode(self):
        for flag, write, strict in (('invalid', '1', '1'), ('1', '0', '1'), ('1', '1', '0')):
            with self.subTest(flag=flag, write=write, strict=strict), patch.dict(os.environ, {
                'FIX1_KM1_EVIDENCE_ROOT': '/unused', 'FIX1_KM1_PROJECT_LEGACY_TEST': flag,
                'FIX1_KM1_WRITE_ISOLATED': write, 'FIX1_KM1_REQUIRE_APPEND_ONLY': strict,
            }, clear=True), patch('shadow_km1_cron.accept') as accept, redirect_stdout(StringIO()) as out:
                self.assertEqual(cron(now=INSTANT), 1)
                self.assertEqual(json.loads(out.getvalue())['reason'], 'INVALID_LEGACY_PROJECTION_MODE')
                accept.assert_not_called()

    def test_cli_and_manifest_api_refuse_projection_without_explicit_strict_connection(self):
        for extra in ([], ['--write-test'], ['--require-append-only']):
            with self.subTest(extra=extra), redirect_stderr(StringIO()), patch(
                'shadow_postgres_archive.connect_test_database'
            ) as connect:
                with self.assertRaises(SystemExit) as raised:
                    collector(['--manifest', '/unused', '--project-legacy-test', *extra])
                self.assertEqual(raised.exception.code, 2)
                connect.assert_not_called()
        with self.assertRaisesRegex(ValueError, 'explicit isolated'):
            ingest_manifest('/unused', legacy_projection=True)


@unittest.skipUnless(DSN, 'explicit isolated PostgreSQL required')
class IntegratedProjectionTests(unittest.TestCase):
    def setUp(self):
        from psycopg import sql
        from psycopg.conninfo import make_conninfo
        cluster = connect_test_database(DSN)
        self.addCleanup(cluster.close)
        database = 'fix1_shadow_test_km1i_' + uuid4().hex
        cluster.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(database)))
        self.addCleanup(lambda: cluster.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(database))))
        self.admin_dsn = make_conninfo(DSN, dbname=database)
        self.admin = connect_test_database(self.admin_dsn)
        self.addCleanup(self.admin.close)
        initialize(self.admin)
        initialize_legacy_test(self.admin)
        self.admin.execute('CREATE SCHEMA model')
        self.admin.execute('CREATE TABLE model.forecasts(id int, status text, prices jsonb)')
        self.admin.execute("INSERT INTO model.forecasts VALUES(1,'FROZEN','[{\"hour\":1,\"price\":777}]')")
        self.admin.execute('CREATE TABLE model.forecast_scores(forecast_id int,hour int,abs_error numeric)')
        self.admin.execute('INSERT INTO model.forecast_scores VALUES(1,1,7.5)')
        self.models_before = self.models()
        self.role = 'km1_integrated_' + uuid4().hex
        password = uuid4().hex
        self.admin.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE').format(
            sql.Identifier(self.role), sql.Literal(password)))
        def drop_role():
            self.admin.execute(sql.SQL('DROP OWNED BY {}').format(sql.Identifier(self.role)))
            self.admin.execute(sql.SQL('DROP ROLE {}').format(sql.Identifier(self.role)))
        self.addCleanup(drop_role)
        self.admin.execute(sql.SQL('GRANT USAGE ON SCHEMA fix1_shadow_test, km1_legacy_test TO {}').format(sql.Identifier(self.role)))
        self.admin.execute(sql.SQL('GRANT SELECT, INSERT ON fix1_shadow_test.batches, fix1_shadow_test.prices, fix1_shadow_test.quarantine, km1_legacy_test.tge_fix1 TO {}').format(sql.Identifier(self.role)))
        self.admin.execute(sql.SQL('GRANT USAGE, SELECT ON SEQUENCE fix1_shadow_test.batches_id_seq TO {}').format(sql.Identifier(self.role)))
        self.writer_dsn = make_conninfo(self.admin_dsn, user=self.role, password=password)
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ, {
            'FIX1_KM1_EVIDENCE_ROOT': self.tmp.name, 'FIX1_KM1_WRITE_ISOLATED': '1',
            'FIX1_KM1_REQUIRE_APPEND_ONLY': '1', 'FIX1_KM1_PROJECT_LEGACY_TEST': '1',
            'FIX1_SHADOW_TEST_DSN': self.writer_dsn, 'DATABASE_URL': 'must-never-be-used',
        }, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.raw = fixture_raw()

    def models(self):
        return (self.admin.execute('SELECT * FROM model.forecasts ORDER BY id').fetchall(),
                self.admin.execute('SELECT * FROM model.forecast_scores ORDER BY forecast_id,hour').fetchall())

    def counts(self):
        return tuple(self.admin.execute('SELECT count(*) FROM ' + table).fetchone()[0] for table in (
            'fix1_shadow_test.batches', 'fix1_shadow_test.prices', 'fix1_shadow_test.quarantine',
            'km1_legacy_test.tge_fix1'))

    def target(self):
        return self.admin.execute('SELECT * FROM km1_legacy_test.tge_fix1 ORDER BY delivery_date,hour').fetchall()

    def tick(self):
        return run_at(INSTANT.isoformat())

    def test_scheduler_insert_then_recapture_replay_preserves_first_metadata_and_models(self):
        recap = FIXTURES / 'tge_delivery_2026-12-05_recaptured'
        entry = json.loads((recap / 'manifest.json').read_text())['entries'][0]
        raw = (recap / entry['raw_file']).read_bytes()
        raw = gzip.decompress(raw) if raw.startswith(b'\x1f\x8b') else raw
        self.assertNotEqual(raw, self.raw)
        with patch('tools.capture_tge_validation._fetch_session', side_effect=[(200, self.raw), (200, raw)]):
            code, first = self.tick()
            self.assertEqual((code, first['inserted_periods'], first['legacy_inserted_periods']), (0, 24, 24))
            self.assertTrue(first['legacy_projection_enabled'])
            accepted = first['results'][0]['accepted_capture']
            before = self.target()
            self.assertEqual(self.counts(), (1, 24, 0, 24))
            code, replay = self.tick()
        self.assertEqual((code, replay['inserted_periods'], replay['legacy_inserted_periods']), (0, 0, 0))
        self.assertEqual(replay['results'][0]['legacy_projection_status'], 'REPLAY')
        self.assertEqual(replay['results'][0]['accepted_capture'], accepted)
        self.assertEqual(self.target(), before)
        self.assertEqual(self.counts(), (2, 24, 0, 24))
        self.assertEqual(self.models(), self.models_before)

    def test_projection_sql_failure_rolls_back_both_archives_and_same_manifest_resumes(self):
        self.admin.execute('ALTER TABLE km1_legacy_test.tge_fix1 ADD CONSTRAINT reject_h12 CHECK(hour <> 12)')
        with patch('tools.capture_tge_validation._fetch_session', return_value=(200, self.raw)):
            code, failed = self.tick()
        self.assertEqual((code, failed['phase'], failed['error_type']), (1, 'isolated_write', 'CheckViolation'))
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        manifest = Path(failed['manifest'])
        before = {p: p.read_bytes() for p in manifest.parent.iterdir() if p.is_file()}
        metadata = json.loads(before[manifest])['entries'][0]
        self.admin.execute('ALTER TABLE km1_legacy_test.tge_fix1 DROP CONSTRAINT reject_h12')
        with patch('tools.capture_tge_validation._fetch_session') as fetch:
            for status, inserted in (('INSERT', 24), ('REPLAY', 0)):
                code, result = run_cli('--manifest', manifest, '--write-test', '--require-append-only', '--project-legacy-test')
                self.assertEqual((code, result['days_by_status'], result['inserted_periods'],
                                  result['legacy_inserted_periods']), (0, {status: 1}, inserted, inserted))
            fetch.assert_not_called()
        self.assertEqual(self.counts(), (1, 24, 0, 24))
        self.assertEqual(self.target()[0][5], datetime.fromisoformat(metadata['retrieved_at_utc']))
        self.assertEqual({p: p.read_bytes() for p in manifest.parent.iterdir() if p.is_file()}, before)
        self.assertEqual(self.models(), self.models_before)

    def test_real_target_table_lock_retries_entire_combined_transaction_without_refetch(self):
        from psycopg.conninfo import make_conninfo
        with connect_test_database(self.admin_dsn) as blocker:
            blocker.execute('BEGIN')
            blocker.execute('LOCK TABLE km1_legacy_test.tge_fix1 IN SHARE MODE')
            def release_after_rollback(delay):
                self.assertEqual(delay, 0.25)
                self.assertEqual(self.counts(), (0, 0, 0, 0))
                blocker.rollback()
            try:
                with patch.dict(os.environ, {'FIX1_SHADOW_TEST_DSN': make_conninfo(self.writer_dsn, options='-c lock_timeout=100ms')}), patch(
                    'tools.capture_tge_validation._fetch_session', return_value=(200, self.raw)
                ) as fetch, patch('shadow_ingest_manifest.sleep', side_effect=release_after_rollback) as sleep:
                    code, result = self.tick()
                self.assertEqual((code, result['lock_retries'], result['lock_retry_delays_seconds']), (0, 1, [0.25]))
                self.assertEqual((result['inserted_periods'], result['legacy_inserted_periods']), (24, 24))
                fetch.assert_called_once()
                sleep.assert_called_once_with(0.25)
            finally:
                blocker.rollback()
        self.assertEqual(self.counts(), (1, 24, 0, 24))
        self.assertEqual(self.models(), self.models_before)

    def test_existing_partial_target_is_retained_and_entire_day_is_quarantined(self):
        self.admin.execute("""INSERT INTO km1_legacy_test.tge_fix1
            VALUES(DATE '2026-12-05',1,999,'https://tge.pl/energia-elektryczna-rdn',
                   TIMESTAMPTZ '2026-12-04 11:00:00+00',TIMESTAMPTZ '2026-12-04 11:00:00+00','old')""")
        before = self.target()
        with patch('tools.capture_tge_validation._fetch_session', return_value=(200, self.raw)):
            code, result = self.tick()
            self.assertEqual((code, result['status'], result['days_by_status']),
                             (2, 'BLOCKED_BY_QUARANTINE', {'QUARANTINE': 1}))
            self.assertEqual((result['canonical_inserted_periods'], result['legacy_inserted_periods']), (24, 0))
            self.assertTrue(result['results'][0]['scoring_blocked_by_quarantine'])
            self.assertIsNone(result['results'][0]['accepted_capture'])
            self.assertEqual(self.counts(), (1, 24, 1, 1))
            code, replay = self.tick()
        self.assertEqual((code, replay['canonical_inserted_periods'], replay['legacy_inserted_periods']), (2, 0, 0))
        self.assertEqual(self.counts(), (1, 24, 1, 1))
        self.assertEqual(self.target(), before)
        self.assertEqual(self.models(), self.models_before)

    def test_target_column_update_privilege_is_rejected_before_canonical_write(self):
        from psycopg import sql
        self.admin.execute(sql.SQL('GRANT UPDATE(price_pln_mwh) ON km1_legacy_test.tge_fix1 TO {}').format(sql.Identifier(self.role)))
        with patch('tools.capture_tge_validation._fetch_session', return_value=(200, self.raw)):
            code, result = self.tick()
        self.assertEqual((code, result['phase'], result['error_type']), (1, 'writer_permissions', 'ValueError'))
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        self.assertEqual(self.models(), self.models_before)


    def test_numeric_scale_mismatch_is_refused_before_writes_and_not_auto_repaired(self):
        self.admin.execute('ALTER TABLE km1_legacy_test.tge_fix1 ALTER COLUMN price_pln_mwh TYPE numeric(12,2)')
        with patch('tools.capture_tge_validation._fetch_session', return_value=(200, self.raw)):
            code, failed = self.tick()
        self.assertEqual((code, failed['phase'], failed['error_type']), (1, 'writer_permissions', 'ValueError'))
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        with self.assertRaisesRegex(ValueError, 'column schema'):
            initialize_legacy_test(self.admin)
        self.assertEqual(self.admin.execute("""SELECT format_type(atttypid,atttypmod) FROM pg_attribute
            WHERE attrelid='km1_legacy_test.tge_fix1'::regclass AND attname='price_pln_mwh'""").fetchone()[0],
                         'numeric(12,2)')
        self.admin.execute('ALTER TABLE km1_legacy_test.tge_fix1 ALTER COLUMN price_pln_mwh TYPE numeric(12,4)')
        code, result = run_cli('--manifest', failed['manifest'], '--write-test', '--require-append-only', '--project-legacy-test')
        self.assertEqual((code, result['inserted_periods'], result['legacy_inserted_periods']), (0, 24, 24))
        self.assertEqual(self.models(), self.models_before)

    def test_missing_primary_key_is_rejected_before_canonical_insert(self):
        self.admin.execute('ALTER TABLE km1_legacy_test.tge_fix1 DROP CONSTRAINT tge_fix1_pkey')
        with patch('tools.capture_tge_validation._fetch_session', return_value=(200, self.raw)):
            code, result = self.tick()
        self.assertEqual((code, result['phase'], result['error_type']), (1, 'writer_permissions', 'ValueError'))
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        with self.assertRaisesRegex(ValueError, 'primary key'):
            initialize_legacy_test(self.admin)
        self.assertEqual(self.models(), self.models_before)

    def test_enabled_price_mutating_trigger_is_refused_without_running_it(self):
        from decimal import Decimal
        self.admin.execute("""CREATE FUNCTION km1_legacy_test.bump_price() RETURNS trigger LANGUAGE plpgsql
            AS $$ BEGIN NEW.price_pln_mwh := NEW.price_pln_mwh + 1; RETURN NEW; END; $$""")
        self.admin.execute("""CREATE TRIGGER bump_price BEFORE INSERT ON km1_legacy_test.tge_fix1
            FOR EACH ROW EXECUTE FUNCTION km1_legacy_test.bump_price()""")
        with patch('tools.capture_tge_validation._fetch_session', return_value=(200, self.raw)):
            code, failed = self.tick()
        self.assertEqual((code, failed['phase'], failed['error_type']), (1, 'writer_permissions', 'ValueError'))
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        self.admin.execute('ALTER TABLE km1_legacy_test.tge_fix1 DISABLE TRIGGER bump_price')
        code, result = run_cli('--manifest', failed['manifest'], '--write-test', '--require-append-only', '--project-legacy-test')
        self.assertEqual((code, result['legacy_inserted_periods']), (0, 24))
        self.assertEqual(self.target()[0][2], Decimal('1129.28'))
        self.assertEqual(self.models(), self.models_before)

    def test_row_security_is_refused_before_a_hidden_target_can_be_treated_as_empty(self):
        self.admin.execute('ALTER TABLE km1_legacy_test.tge_fix1 ENABLE ROW LEVEL SECURITY')
        with patch('tools.capture_tge_validation._fetch_session', return_value=(200, self.raw)):
            code, result = self.tick()
        self.assertEqual((code, result['phase'], result['error_type']), (1, 'writer_permissions', 'ValueError'))
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        with self.assertRaisesRegex(ValueError, 'RLS'):
            initialize_legacy_test(self.admin)
        self.assertEqual(self.models(), self.models_before)
