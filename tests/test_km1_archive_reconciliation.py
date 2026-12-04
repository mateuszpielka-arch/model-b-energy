"""KM1 reference-to-legacy-archive reconciliation, never production fixtures."""
from contextlib import redirect_stdout, redirect_stderr
from datetime import date
from decimal import Decimal
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from shadow_ingest_manifest import load_batches
from shadow_km1_reconcile import load_reference, main, reconcile_manifest
from shadow_postgres_archive import connect_test_database
from shadow_readonly_audit import connect_readonly

MANIFEST = Path(__file__).parent / 'fixtures/km1_gap_prices_2026_11/manifest.json'
DSN = os.getenv('FIX1_SHADOW_TEST_DSN')


def cli(*args):
    with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
        code = main(list(map(str, args)))
    return code, json.loads(out.getvalue() or err.getvalue())


class ReferenceValidationTests(unittest.TestCase):
    def test_eighteen_verified_days_are_reference_only_and_source_files_unchanged(self):
        before = {p: sha256(p.read_bytes()).hexdigest() for p in MANIFEST.parent.iterdir() if p.is_file()}
        rows, evidence = load_reference(MANIFEST)
        self.assertEqual((len(rows), len(evidence)), (432, 18))
        self.assertEqual([e['delivery_date'] for e in evidence],
                         [f'2026-11-{n:02d}' for n in range(5, 20)] + ['2026-11-23', '2026-11-29', '2026-11-30'])
        self.assertTrue(all('reference_retrieved_at_utc' in e and 'publication_ts' not in e for e in evidence))
        self.assertEqual({p: sha256(p.read_bytes()).hexdigest() for p in before}, before)

    def test_invalid_reference_fails_before_credentials_or_database_access(self):
        with TemporaryDirectory() as root:
            invalid = Path(root) / 'manifest.json'
            invalid.write_text('{"entries":[],"errors":[]}')
            conn = Mock()
            with self.assertRaises(ValueError):
                reconcile_manifest(conn, invalid)
            conn.execute.assert_not_called()
            with patch('shadow_km1_reconcile.connect_readonly') as connect:
                code, result = cli('--manifest', invalid, '--dsn-file', Path(root) / 'not-read')
                self.assertEqual((code, result['phase']), (1, 'reference_validation'))
                connect.assert_not_called()

    def test_connection_errors_are_sanitized_and_ambient_database_url_is_not_used(self):
        with TemporaryDirectory() as root:
            private = Path(root) / 'dsn'
            private.write_text('explicit-disposable-test-dsn')
            private.chmod(0o600)
            with patch.dict(os.environ, {'DATABASE_URL': 'must-never-be-used'}), patch(
                'shadow_km1_reconcile.connect_readonly',
                side_effect=RuntimeError('do not publish password or driver details')
            ) as connect:
                code, result = cli('--manifest', MANIFEST, '--dsn-file', private)
            connect.assert_called_once_with('explicit-disposable-test-dsn')
            self.assertEqual((code, result['phase'], result['error_type']), (1, 'read_only_connect', 'RuntimeError'))
            self.assertNotIn('password', json.dumps(result))
            self.assertNotIn('must-never', json.dumps(result))


@unittest.skipUnless(DSN, 'explicit isolated PostgreSQL required')
class LegacyReconciliationTests(unittest.TestCase):
    def setUp(self):
        from psycopg import sql
        from psycopg.conninfo import make_conninfo
        cluster = connect_test_database(DSN)  # Guard before any test DDL/fixture mutation.
        self.addCleanup(cluster.close)
        database = 'fix1_shadow_test_km1r_' + uuid4().hex
        cluster.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(database)))
        self.addCleanup(lambda: cluster.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(database))))
        isolated_dsn = make_conninfo(DSN, dbname=database)
        self.admin = connect_test_database(isolated_dsn)
        self.addCleanup(self.admin.close)
        self.admin.execute('CREATE SCHEMA actual')
        self.addCleanup(lambda: self.admin.execute('DROP SCHEMA actual CASCADE'))
        self.admin.execute('''CREATE TABLE actual.tge_fix1(
            delivery_date DATE NOT NULL, hour SMALLINT NOT NULL CHECK(hour BETWEEN 1 AND 24),
            price_pln_mwh NUMERIC(12,4) NOT NULL, source_url TEXT NOT NULL,
            first_seen_at_utc TIMESTAMPTZ NOT NULL, retrieved_at_utc TIMESTAMPTZ NOT NULL,
            raw_hash TEXT, PRIMARY KEY(delivery_date,hour))''')
        self.batches = load_batches(MANIFEST)
        with self.admin.cursor() as cursor:
            cursor.executemany('INSERT INTO actual.tge_fix1 VALUES(%s,%s,%s,%s,%s,%s,%s)', [
                (batch.delivery_date, hour, price, batch.source_url, batch.retrieved_at,
                 batch.retrieved_at, batch.raw_sha256)
                for batch, _ in self.batches for hour, (_, price) in enumerate(batch.rows, 1)
            ])
        self.role = 'km1_reader_' + uuid4().hex
        password = uuid4().hex
        self.admin.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE').format(
            sql.Identifier(self.role), sql.Literal(password)))
        def drop_role():
            self.admin.execute(sql.SQL('DROP OWNED BY {}').format(sql.Identifier(self.role)))
            self.admin.execute(sql.SQL('DROP ROLE {}').format(sql.Identifier(self.role)))
        self.addCleanup(drop_role)
        self.admin.execute(sql.SQL('GRANT USAGE ON SCHEMA actual TO {}').format(sql.Identifier(self.role)))
        self.admin.execute(sql.SQL('GRANT SELECT ON actual.tge_fix1 TO {}').format(sql.Identifier(self.role)))
        self.reader_dsn = make_conninfo(isolated_dsn, user=self.role, password=password)

    def snapshot(self):
        return self.admin.execute('SELECT * FROM actual.tge_fix1 ORDER BY delivery_date,hour').fetchall()

    def report(self):
        with connect_readonly(self.reader_dsn) as reader:
            return reconcile_manifest(reader, MANIFEST)

    def test_exact_legacy_shape_matches_432_prices_with_select_only_role_and_readonly_cli(self):
        from psycopg.errors import ReadOnlySqlTransaction
        before = self.snapshot()
        with connect_readonly(self.reader_dsn) as reader:
            self.assertEqual(reader.execute("SELECT has_table_privilege(current_user,'actual.tge_fix1','SELECT'), "
                                            "has_table_privilege(current_user,'actual.tge_fix1','INSERT,UPDATE,DELETE')").fetchone(),
                             (True, False))
            result = reconcile_manifest(reader, MANIFEST)
            with self.assertRaises(ReadOnlySqlTransaction):
                reader.execute('DELETE FROM actual.tge_fix1 WHERE FALSE')
        self.assertEqual((result['status'], result['reference_days'], result['reference_periods'], result['archive_rows']),
                         ('MATCH', 18, 432, 432))
        self.assertEqual((result['comparison']['matched_days'], result['comparison']['different_periods']), (18, 0))
        self.assertTrue(result['transaction_read_only'])
        self.assertFalse(result['archive_written'])
        self.assertFalse(result['model_admission_performed'])
        with TemporaryDirectory() as root:
            private = Path(root) / 'dsn'
            private.write_text(self.reader_dsn)
            private.chmod(0o600)
            code, command = cli('--manifest', MANIFEST, '--dsn-file', private)
        self.assertEqual((code, command['status']), (0, 'MATCH'))
        self.assertEqual(command['comparison'], result['comparison'])
        self.assertEqual(self.snapshot(), before)

    def test_missing_partial_and_differing_days_are_reported_without_repairs(self):
        missing, partial, conflict = [batch.delivery_date for batch, _ in self.batches[:3]]
        self.admin.execute('DELETE FROM actual.tge_fix1 WHERE delivery_date=%s', (missing,))
        self.admin.execute('DELETE FROM actual.tge_fix1 WHERE delivery_date=%s AND hour=24', (partial,))
        self.admin.execute('UPDATE actual.tge_fix1 SET price_pln_mwh=price_pln_mwh+0.01 WHERE delivery_date=%s AND hour=1',
                           (conflict,))
        before = self.snapshot()
        result = self.report()
        comparison = result['comparison']
        self.assertEqual(result['status'], 'DIFFERENCES_FOUND')
        self.assertEqual((comparison['matched_days'], comparison['compared_periods'], comparison['different_periods']),
                         (15, 384, 1))
        self.assertEqual(comparison['absent_history_days'], [missing.isoformat()])
        self.assertEqual(comparison['incomplete_or_invalid_price_days'], [partial.isoformat()])
        differences = next(r for r in comparison['compared_days'] if r['day'] == conflict.isoformat())['price_differences']
        self.assertEqual(Decimal(differences[0]['history_minus_reference_pln_mwh']), Decimal('0.01'))
        with TemporaryDirectory() as root:
            private = Path(root) / 'dsn'
            private.write_text(self.reader_dsn)
            code, command = cli('--manifest', MANIFEST, '--dsn-file', private)
        self.assertEqual((code, command['status']), (3, 'DIFFERENCES_FOUND'))
        self.assertEqual(command['comparison'], comparison)
        self.assertEqual(self.snapshot(), before)

    def test_nonfinite_prices_and_unexpected_schema_cannot_look_like_a_match(self):
        day = self.batches[0][0].delivery_date
        self.admin.execute("UPDATE actual.tge_fix1 SET price_pln_mwh='NaN' WHERE delivery_date=%s AND hour=1", (day,))
        result = self.report()
        self.assertEqual(result['status'], 'DIFFERENCES_FOUND')
        self.assertIn(day.isoformat(), result['comparison']['incomplete_or_invalid_price_days'])
        self.admin.execute('ALTER TABLE actual.tge_fix1 ADD COLUMN period_start_utc timestamptz')
        with self.assertRaisesRegex(ValueError, 'UTC archive schema'):
            self.report()
        self.admin.execute('ALTER TABLE actual.tge_fix1 DROP COLUMN period_start_utc, DROP COLUMN price_pln_mwh')
        with self.assertRaisesRegex(ValueError, 'Expected legacy'):
            self.report()

    def test_missing_table_is_visible_and_active_caller_transaction_is_rejected(self):
        with connect_readonly(self.reader_dsn) as reader, reader.transaction():
            reader.execute('SELECT 1')
            with self.assertRaisesRegex(ValueError, 'idle autocommit'):
                reconcile_manifest(reader, MANIFEST)
        self.admin.execute('DROP TABLE actual.tge_fix1')
        result = self.report()
        self.assertEqual((result['status'], result['table_present'], result['archive_rows']),
                         ('DIFFERENCES_FOUND', False, 0))
        self.assertEqual(len(result['comparison']['absent_history_days']), 18)
