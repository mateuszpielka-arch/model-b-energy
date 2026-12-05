"""KM1 scheduler acceptance under a real, non-owner PostgreSQL login."""
from contextlib import redirect_stdout, redirect_stderr
from datetime import date, datetime
from hashlib import sha256
from io import StringIO
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from shadow_km1_cron import main
from shadow_postgres_archive import archive_batch, connect_test_database, initialize
from test_shadow_km1_cron import fixture_raw
from test_shadow_km1_collector import run_cli

DSN = os.getenv('FIX1_SHADOW_TEST_DSN')
INSTANT = datetime.fromisoformat('2026-12-04T09:45:00+00:00')
TABLES = ('batches', 'prices', 'quarantine')


def tick():
    with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
        code = main(now=INSTANT)
    return code, json.loads(out.getvalue() or err.getvalue())


class ModeTests(unittest.TestCase):
    def test_strict_mode_requires_explicit_isolated_write(self):
        for flag, write in (('invalid', '1'), ('1', '0')):
            with self.subTest(flag=flag, write=write), patch.dict(os.environ, {
                'FIX1_KM1_EVIDENCE_ROOT': '/unused', 'FIX1_KM1_WRITE_ISOLATED': write,
                'FIX1_KM1_REQUIRE_APPEND_ONLY': flag,
            }, clear=True), patch('shadow_km1_cron.accept') as accept:
                code, payload = tick()
                self.assertEqual((code, payload['reason']), (1, 'INVALID_APPEND_ONLY_MODE'))
                accept.assert_not_called()


@unittest.skipUnless(DSN, 'explicit isolated PostgreSQL required')
class AppendOnlyAcceptanceTests(unittest.TestCase):
    def setUp(self):
        from psycopg import sql
        from psycopg.conninfo import make_conninfo
        self.admin = connect_test_database(DSN)
        initialize(self.admin)
        self.admin.execute('TRUNCATE fix1_shadow_test.batches RESTART IDENTITY CASCADE')
        self.role = 'km1_writer_' + uuid4().hex
        self.password = uuid4().hex  # Disposable isolated credential, never a secret from production.
        self.admin.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION').format(
            sql.Identifier(self.role), sql.Literal(self.password)))
        self.admin.execute(sql.SQL('GRANT USAGE ON SCHEMA fix1_shadow_test TO {}').format(sql.Identifier(self.role)))
        self.admin.execute(sql.SQL('GRANT SELECT, INSERT ON fix1_shadow_test.batches, fix1_shadow_test.prices, fix1_shadow_test.quarantine TO {}').format(sql.Identifier(self.role)))
        self.admin.execute(sql.SQL('GRANT USAGE, SELECT ON SEQUENCE fix1_shadow_test.batches_id_seq TO {}').format(sql.Identifier(self.role)))
        self.writer_dsn = make_conninfo(DSN, user=self.role, password=self.password)
        self.tmp = TemporaryDirectory()
        self.env = patch.dict(os.environ, {
            'FIX1_KM1_EVIDENCE_ROOT': self.tmp.name, 'FIX1_KM1_WRITE_ISOLATED': '1',
            'FIX1_KM1_REQUIRE_APPEND_ONLY': '1', 'FIX1_SHADOW_TEST_DSN': self.writer_dsn,
            'DATABASE_URL': 'must-never-be-used',
        }, clear=True)
        self.env.start()
        self.raw = fixture_raw()

    def tearDown(self):
        from psycopg import sql
        self.env.stop()
        self.tmp.cleanup()
        self.admin.execute('TRUNCATE fix1_shadow_test.batches RESTART IDENTITY CASCADE')
        self.admin.execute(sql.SQL('DROP OWNED BY {}').format(sql.Identifier(self.role)))
        self.admin.execute(sql.SQL('DROP ROLE {}').format(sql.Identifier(self.role)))
        self.admin.close()

    def counts(self):
        return tuple(self.admin.execute('SELECT count(*) FROM fix1_shadow_test.' + t).fetchone()[0] for t in TABLES)

    def prices(self):
        return self.admin.execute('SELECT * FROM fix1_shadow_test.prices ORDER BY period_start_utc').fetchall()

    def test_scheduler_login_insert_replay_conflict_and_sticky_quarantine(self):
        from psycopg.errors import InsufficientPrivilege
        with connect_test_database(self.writer_dsn) as writer:
            self.assertEqual(writer.execute('SELECT current_user').fetchone()[0], self.role)
            for table in TABLES:
                for statement in ('UPDATE fix1_shadow_test.' + table + ' SET ' +
                                  ('price=price' if table == 'prices' else 'id=id' if table == 'batches' else 'reason=reason'),
                                  'DELETE FROM fix1_shadow_test.' + table,
                                  'TRUNCATE fix1_shadow_test.' + table):
                    with self.assertRaises(InsufficientPrivilege):
                        writer.execute(statement)
        with patch('tools.capture_tge_validation._fetch_session', return_value=(200, self.raw)):
            code, first = tick()
            self.assertEqual((code, first['inserted_periods']), (0, 24))
            accepted = self.prices()
            code, replay = tick()
            self.assertEqual((code, replay['days_by_status']), (0, {'REPLAY': 1}))
            self.assertEqual(replay['results'][0]['accepted_capture'], first['results'][0]['accepted_capture'])
        conflict = self.raw.replace(b'1 129,28', b'1 130,28')
        self.assertNotEqual(conflict, self.raw)
        with patch('tools.capture_tge_validation._fetch_session', return_value=(200, conflict)):
            code, result = tick()
            self.assertEqual((code, result['days_by_status']), (2, {'QUARANTINE': 1}))
        self.assertEqual(self.counts(), (2, 24, 1))
        with patch('tools.capture_tge_validation._fetch_session', return_value=(200, self.raw)):
            code, result = tick()
            self.assertEqual((code, result['status']), (2, 'BLOCKED_BY_QUARANTINE'))
        self.assertEqual(self.prices(), accepted)
        self.assertEqual(self.counts(), (2, 24, 1))

    def test_late_failure_rolls_back_raw_and_prices_then_next_tick_succeeds(self):
        def late_failure(*args):
            archive_batch(*args)
            raise RuntimeError('injected after full batch insert')
        with patch('tools.capture_tge_validation._fetch_session', return_value=(200, self.raw)), patch(
            'shadow_postgres_archive.archive_batch', side_effect=late_failure
        ):
            code, result = tick()
        self.assertEqual((code, result['phase']), (1, 'isolated_write'))
        self.assertEqual((result['lock_retries'], result['lock_retry_delays_seconds']), (0, []))
        self.assertEqual(self.counts(), (0, 0, 0))
        saved = list(Path(self.tmp.name).glob('*/manifest.json'))
        self.assertEqual(len(saved), 1)  # Original capture remains available for an offline retry.
        self.assertEqual(Path(result['manifest']), saved[0])
        with patch('tools.capture_tge_validation._fetch_session', return_value=(200, self.raw)):
            code, result = tick()
        self.assertEqual((code, result['inserted_periods'], self.counts()), (0, 24, (1, 24, 0)))

    def test_lock_retry_rolls_back_first_attempt_and_reuses_one_capture(self):
        from psycopg.errors import LockNotAvailable
        calls = []
        def fail_once(*args):
            result = archive_batch(*args)
            calls.append(result)
            if len(calls) == 1:
                raise LockNotAvailable('injected retryable failure after insert')
            return result
        with patch('tools.capture_tge_validation._fetch_session', return_value=(200, self.raw)) as fetch, patch(
            'shadow_postgres_archive.archive_batch', side_effect=fail_once
        ), patch('shadow_ingest_manifest.sleep') as sleep:
            code, result = tick()
        self.assertEqual((code, result['inserted_periods'], calls, self.counts()),
                         (0, 24, ['INSERT', 'INSERT'], (1, 24, 0)))
        fetch.assert_called_once()
        sleep.assert_called_once_with(0.25)

    def test_effective_column_update_grant_is_rejected_before_writing(self):
        from psycopg import sql
        self.admin.execute(sql.SQL('GRANT UPDATE(price) ON fix1_shadow_test.prices TO {}').format(sql.Identifier(self.role)))
        with patch('tools.capture_tge_validation._fetch_session', return_value=(200, self.raw)):
            code, result = tick()
        self.assertEqual((code, result['phase'], result['error_type']), (1, 'writer_permissions', 'ValueError'))
        self.assertEqual(self.counts(), (0, 0, 0))

    def test_owner_identity_is_rejected_before_writing(self):
        with patch.dict(os.environ, {'FIX1_SHADOW_TEST_DSN': DSN}), patch(
            'tools.capture_tge_validation._fetch_session', return_value=(200, self.raw)
        ):
            code, result = tick()
        self.assertEqual((code, result['phase']), (1, 'writer_permissions'))
        self.assertEqual(self.counts(), (0, 0, 0))

    def test_inherited_delete_privilege_is_rejected_before_writing(self):
        from psycopg import sql
        group = 'km1_group_' + uuid4().hex
        self.admin.execute(sql.SQL('CREATE ROLE {} NOLOGIN').format(sql.Identifier(group)))
        try:
            self.admin.execute(sql.SQL('GRANT DELETE ON fix1_shadow_test.prices TO {}').format(sql.Identifier(group)))
            self.admin.execute(sql.SQL('GRANT {} TO {}').format(sql.Identifier(group), sql.Identifier(self.role)))
            with patch('tools.capture_tge_validation._fetch_session', return_value=(200, self.raw)):
                code, result = tick()
            self.assertEqual((code, result['phase']), (1, 'writer_permissions'))
            self.assertEqual(self.counts(), (0, 0, 0))
        finally:
            self.admin.execute(sql.SQL('DROP OWNED BY {}').format(sql.Identifier(group)))
            self.admin.execute(sql.SQL('DROP ROLE {}').format(sql.Identifier(group)))

    def test_no_argument_scheduler_process_uses_restricted_login(self):
        # Freeze only the scheduling instant and HTTP response. Run the actual
        # __main__ entry point, argument parser, evidence writes and PostgreSQL.
        script = '''
from datetime import datetime
import runpy
from unittest.mock import patch
from test_shadow_km1_cron import fixture_raw
class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime.fromisoformat('2026-12-04T09:45:00+00:00').astimezone(tz)
with patch('tools.capture_tge_validation._fetch_session', return_value=(200, fixture_raw())), patch('datetime.datetime', Clock):
    runpy.run_module('shadow_km1_cron', run_name='__main__')
'''
        env = dict(os.environ, PYTHONPATH=os.pathsep.join((str(Path(__file__).parent.resolve()), str(Path(__file__).parent.parent.resolve()))))
        for status, inserted in (('INSERT', 24), ('REPLAY', 0)):
            completed = subprocess.run([sys.executable, '-c', script], env=env,
                                       capture_output=True, text=True, timeout=30)
            self.assertEqual((completed.returncode, completed.stderr), (0, ''))
            result = json.loads(completed.stdout)
            self.assertEqual((result['days_by_status'], result['inserted_periods']), ({status: 1}, inserted))
            self.assertNotIn(self.password, completed.stdout)
        self.assertEqual(self.counts(), (1, 24, 0))

    def test_dst_days_fail_closed_without_network_or_database(self):
        for instant, periods in (('2026-03-28T09:45:00+00:00', 23), ('2026-10-24T08:45:00+00:00', 25)):
            with self.subTest(periods=periods), patch('tools.capture_tge_validation._fetch_session') as fetch, patch(
                'shadow_postgres_archive.connect_test_database'
            ) as connect, redirect_stdout(StringIO()) as out:
                self.assertEqual(main(now=datetime.fromisoformat(instant)), 2)
            result = json.loads(out.getvalue())
            self.assertEqual((result['expected_periods'], result['archive_written']), (periods, False))
            fetch.assert_not_called()
            connect.assert_not_called()
        self.assertEqual(self.counts(), (0, 0, 0))

    def test_capture_lease_is_held_during_restricted_database_write_and_released_after_commit(self):
        from test_km1_capture_lease import probe_lease
        observed = []
        def write_and_probe(*args):
            result = archive_batch(*args)
            observed.append(probe_lease(self.tmp.name))
            return result
        with patch('tools.capture_tge_validation._fetch_session', return_value=(200, self.raw)), patch(
            'shadow_postgres_archive.archive_batch', side_effect=write_and_probe
        ):
            code, result = tick()
        self.assertEqual((code, result['inserted_periods'], observed), (0, 24, ['BUSY']))
        self.assertEqual(self.counts(), (1, 24, 0))
        self.assertEqual(probe_lease(self.tmp.name), 'LOCKED')

    def test_real_day_lock_retries_under_restricted_scheduler_login(self):
        from psycopg.conninfo import make_conninfo
        key = date(2026, 12, 5).toordinal()
        self.admin.execute('SELECT pg_advisory_lock(716101, %s)', (key,))
        observed = []
        def unlock_after_rollback(delay):
            observed.append(delay)
            self.assertEqual(self.counts(), (0, 0, 0))
            self.assertTrue(self.admin.execute('SELECT pg_advisory_unlock(716101, %s)', (key,)).fetchone()[0])
        try:
            with patch.dict(os.environ, {'FIX1_SHADOW_TEST_DSN': make_conninfo(
                self.writer_dsn, options='-c lock_timeout=100ms'
            )}), patch('tools.capture_tge_validation._fetch_session', return_value=(200, self.raw)) as fetch, patch(
                'shadow_ingest_manifest.sleep', side_effect=unlock_after_rollback
            ) as wait:
                code, result = tick()
            self.assertEqual((code, result['lock_retries'], result['lock_retry_delays_seconds']), (0, 1, [0.25]))
            self.assertEqual(observed, [0.25])
            self.assertEqual((result['days_by_status'], self.counts()), ({'INSERT': 1}, (1, 24, 0)))
            fetch.assert_called_once()
            wait.assert_called_once_with(0.25)
        finally:
            self.admin.execute('SELECT pg_advisory_unlock_all()')

    def test_exhausted_real_lock_preserves_manifest_for_offline_resume(self):
        from psycopg.conninfo import make_conninfo
        key = date(2026, 12, 5).toordinal()
        self.admin.execute('SELECT pg_advisory_lock(716101, %s)', (key,))
        observed = []
        def observe_rollback(delay):
            observed.append(delay)
            self.assertEqual(self.counts(), (0, 0, 0))
        try:
            with patch.dict(os.environ, {'FIX1_SHADOW_TEST_DSN': make_conninfo(
                self.writer_dsn, options='-c lock_timeout=100ms'
            )}), patch('tools.capture_tge_validation._fetch_session', return_value=(200, self.raw)) as fetch, patch(
                'shadow_ingest_manifest.sleep', side_effect=observe_rollback
            ) as wait:
                code, failed = tick()
            self.assertEqual((code, failed['phase'], failed['error_type']), (1, 'isolated_write', 'LockNotAvailable'))
            self.assertEqual((failed['lock_retries'], failed['lock_retry_delays_seconds']), (2, [0.25, 0.5]))
            self.assertEqual(observed, [0.25, 0.5])
            self.assertEqual(wait.call_count, 2)
            self.assertEqual(self.counts(), (0, 0, 0))
            fetch.assert_called_once()
            manifest = Path(failed['manifest'])
            self.assertTrue(manifest.is_file())
            self.assertEqual(list(Path(self.tmp.name).glob('*/manifest.json')), [manifest])
            evidence = {p: p.read_bytes() for p in manifest.parent.iterdir() if p.is_file()}
            metadata = json.loads(evidence[manifest])['entries'][0]
            self.assertEqual(metadata['raw_sha256'], sha256(self.raw).hexdigest())
            self.assertNotIn(self.password, json.dumps(failed))
            self.assertNotIn(self.writer_dsn, json.dumps(failed))
        finally:
            self.admin.execute('SELECT pg_advisory_unlock_all()')

        with patch('tools.capture_tge_validation._fetch_session', side_effect=AssertionError('offline resume must not fetch')) as fetch:
            for status, inserted in (('INSERT', 24), ('REPLAY', 0)):
                code, result = run_cli('--manifest', manifest, '--write-test', '--require-append-only')
                self.assertEqual((code, result['days_by_status'], result['inserted_periods']), (0, {status: 1}, inserted))
                self.assertEqual((result['lock_retries'], result['lock_retry_delays_seconds']), (0, []))
                self.assertEqual(result['results'][0]['accepted_capture']['raw_sha256'], metadata['raw_sha256'])
                accepted = self.admin.execute('SELECT retrieved_at::text FROM fix1_shadow_test.batches').fetchone()[0]
                self.assertEqual(datetime.fromisoformat(accepted), datetime.fromisoformat(metadata['retrieved_at_utc']))
            fetch.assert_not_called()
        self.assertEqual(self.counts(), (1, 24, 0))
        self.assertEqual({p: p.read_bytes() for p in manifest.parent.iterdir() if p.is_file()}, evidence)


    def test_evidence_sync_completes_before_opening_restricted_database(self):
        from shadow_km1_durability import sync_manifest_evidence
        acknowledged = []
        def sync_first(manifest):
            sync_manifest_evidence(manifest)
            acknowledged.append(str(manifest))
            self.assertEqual(self.counts(), (0, 0, 0))
        def connect_after_sync(dsn):
            self.assertEqual(len(acknowledged), 1)
            return connect_test_database(dsn)
        with patch('tools.capture_tge_validation._fetch_session', return_value=(200, self.raw)), patch(
            'shadow_km1_collector.sync_manifest_evidence', side_effect=sync_first
        ), patch('shadow_postgres_archive.connect_test_database', side_effect=connect_after_sync):
            code, result = tick()
        self.assertEqual((code, result['inserted_periods'], self.counts()), (0, 24, (1, 24, 0)))
        self.assertEqual(acknowledged, [result['manifest']])

    def test_failed_directory_sync_leaves_database_empty_and_same_manifest_resumes(self):
        with patch('tools.capture_tge_validation._fetch_session', return_value=(200, self.raw)), patch(
            'shadow_km1_durability._sync_directory', side_effect=OSError('injected durability failure')
        ):
            code, result = tick()
        self.assertEqual((code, result['phase']), (1, 'evidence_durability'))
        self.assertEqual(self.counts(), (0, 0, 0))
        manifest = Path(result['manifest'])
        before = {p: p.read_bytes() for p in manifest.parent.iterdir() if p.is_file()}
        metadata = json.loads(before[manifest])['entries'][0]
        with patch('tools.capture_tge_validation._fetch_session', side_effect=AssertionError('offline replay must not fetch')) as fetch:
            for status, inserted in (('INSERT', 24), ('REPLAY', 0)):
                code, replay = run_cli('--manifest', manifest, '--write-test', '--require-append-only')
                self.assertEqual((code, replay['days_by_status'], replay['inserted_periods']), (0, {status: 1}, inserted))
                accepted = self.admin.execute('SELECT retrieved_at::text FROM fix1_shadow_test.batches').fetchone()[0]
                self.assertEqual(datetime.fromisoformat(accepted), datetime.fromisoformat(metadata['retrieved_at_utc']))
            fetch.assert_not_called()
        self.assertEqual({p: p.read_bytes() for p in manifest.parent.iterdir() if p.is_file()}, before)
        self.assertEqual(self.counts(), (1, 24, 0))
