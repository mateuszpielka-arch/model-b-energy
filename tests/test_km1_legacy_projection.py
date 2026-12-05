"""Legacy-column compatibility, only fresh disposable loopback test databases."""
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
import unittest
from unittest.mock import Mock
from uuid import uuid4

from shadow_archive_batch import prepare_batch
from shadow_ingest_manifest import ingest_manifest, load_batches
from shadow_km1_legacy_projection import initialize_legacy_test, project_accepted_day
from shadow_postgres_archive import archive_batch, connect_test_database, initialize

DSN = os.getenv('FIX1_SHADOW_TEST_DSN')
MANIFEST = Path(__file__).parent / 'fixtures/tge_delivery_2026-12-05/manifest.json'
DAY = date(2026, 12, 5)


class ProjectionBoundaryTests(unittest.TestCase):
    def test_dst_non_dates_and_datetime_are_rejected_before_database_access(self):
        for day in (date(2026, 3, 29), date(2026, 10, 25), '2026-12-05', datetime(2026, 12, 5)):
            with self.subTest(day=day):
                conn = Mock()
                with self.assertRaises(ValueError):
                    project_accepted_day(conn, day)
                conn.execute.assert_not_called()

    def test_non_loopback_connection_is_rejected_before_any_ddl_or_query(self):
        conn = Mock()
        conn.info.dbname = 'production'
        conn.info.host = 'remote.invalid'
        conn.info.hostaddr = '192.0.2.1'
        conn.autocommit = True
        with self.assertRaises(ValueError):
            initialize_legacy_test(conn)
        with self.assertRaises(ValueError):
            project_accepted_day(conn, DAY)
        conn.execute.assert_not_called()


@unittest.skipUnless(DSN, 'explicit isolated PostgreSQL required')
class LegacyProjectionTests(unittest.TestCase):
    def setUp(self):
        from psycopg import sql
        from psycopg.conninfo import make_conninfo
        cluster = connect_test_database(DSN)
        self.addCleanup(cluster.close)
        database = 'fix1_shadow_test_km1c_' + uuid4().hex
        cluster.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(database)))
        self.addCleanup(lambda: cluster.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(database))))
        isolated_dsn = make_conninfo(DSN, dbname=database)
        self.admin = connect_test_database(isolated_dsn)
        self.addCleanup(self.admin.close)
        initialize(self.admin)
        initialize_legacy_test(self.admin)
        # Production-shaped sentinels exist only in this disposable database.
        self.admin.execute('CREATE SCHEMA model')
        self.admin.execute('CREATE TABLE model.forecasts(id int, business_date date, status text, prices jsonb)')
        self.admin.execute("INSERT INTO model.forecasts VALUES(1,DATE '2026-12-05','FROZEN','[{\"hour\":1,\"price\":777}]')")
        self.admin.execute('CREATE TABLE model.forecast_scores(forecast_id int,hour int,abs_error numeric)')
        self.admin.execute('INSERT INTO model.forecast_scores VALUES(1,1,7.5)')
        self.batch, self.raw = load_batches(MANIFEST)[0]
        self.assertEqual(archive_batch(self.admin, self.batch, self.raw), 'INSERT')
        self.role = 'km1_projection_' + uuid4().hex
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
        self.writer_dsn = make_conninfo(isolated_dsn, user=self.role, password=password)

    def target(self):
        return self.admin.execute('SELECT * FROM km1_legacy_test.tge_fix1 ORDER BY delivery_date,hour').fetchall()

    def source(self):
        batches = self.admin.execute('SELECT id,delivery_date,raw_sha256,reference_sha256,retrieved_at,source_url,parser_version,raw_html FROM fix1_shadow_test.batches ORDER BY id').fetchall()
        return ([(row[:-1], sha256(bytes(row[-1])).hexdigest()) for row in batches],
                self.admin.execute('SELECT * FROM fix1_shadow_test.prices ORDER BY period_start_utc').fetchall())

    def models(self):
        return (self.admin.execute('SELECT * FROM model.forecasts ORDER BY id').fetchall(),
                self.admin.execute('SELECT * FROM model.forecast_scores ORDER BY forecast_id,hour').fetchall())

    def project(self):
        with connect_test_database(self.writer_dsn) as writer:
            return project_accepted_day(writer, DAY)

    def test_insert_and_replay_preserve_first_capture_source_and_frozen_sentinels(self):
        from psycopg.errors import InsufficientPrivilege
        before_source = self.source()
        before_models = self.models()
        with connect_test_database(self.writer_dsn) as writer:
            for statement in (
                'UPDATE km1_legacy_test.tge_fix1 SET price_pln_mwh=price_pln_mwh',
                'DELETE FROM km1_legacy_test.tge_fix1',
                'TRUNCATE km1_legacy_test.tge_fix1',
            ):
                with self.assertRaises(InsufficientPrivilege):
                    writer.execute(statement)
            self.assertEqual(project_accepted_day(writer, DAY), dict(status='INSERT', inserted_periods=24))
        expected = [(DAY, h, price, self.batch.source_url, self.batch.retrieved_at,
                     self.batch.retrieved_at, self.batch.raw_sha256)
                    for h, (_, price) in enumerate(self.batch.rows, 1)]
        self.assertEqual(self.target(), expected)
        self.assertEqual(self.project(), dict(status='REPLAY', inserted_periods=0))
        self.assertEqual(self.target(), expected)
        self.assertEqual(self.source(), before_source)
        self.assertEqual(self.models(), before_models)

    def test_partial_insert_failure_rolls_back_whole_projection_then_retry_succeeds(self):
        from psycopg.errors import CheckViolation
        before_source, before_models = self.source(), self.models()
        self.admin.execute('ALTER TABLE km1_legacy_test.tge_fix1 ADD CONSTRAINT reject_h12 CHECK(hour <> 12)')
        with self.assertRaises(CheckViolation):
            self.project()
        self.assertEqual(self.target(), [])
        self.assertEqual(self.source(), before_source)
        self.assertEqual(self.models(), before_models)
        self.admin.execute('ALTER TABLE km1_legacy_test.tge_fix1 DROP CONSTRAINT reject_h12')
        self.assertEqual(self.project(), dict(status='INSERT', inserted_periods=24))

    def test_conflict_retains_legacy_rows_and_sticky_quarantine_blocks_source_replay(self):
        self.project()
        self.admin.execute('UPDATE km1_legacy_test.tge_fix1 SET price_pln_mwh=price_pln_mwh+1 WHERE hour=1')
        before_target, before_source, before_models = self.target(), self.source(), self.models()
        self.assertEqual(self.project(), dict(status='QUARANTINE', inserted_periods=0))
        self.assertEqual(self.project(), dict(status='QUARANTINE', inserted_periods=0))
        self.assertEqual(self.admin.execute('SELECT reason FROM fix1_shadow_test.quarantine').fetchall(),
                         [('LEGACY_COMPATIBILITY_CONFLICT',)])
        with connect_test_database(self.writer_dsn) as writer:
            report = ingest_manifest(MANIFEST, conn=writer)
        self.assertEqual(report['days_by_status'], {'QUARANTINE': 1})
        self.assertTrue(report['results'][0]['scoring_blocked_by_quarantine'])
        self.assertEqual(self.target(), before_target)
        self.assertEqual(self.source(), before_source)
        self.assertEqual(self.models(), before_models)

    def test_incomplete_or_corrupt_canonical_source_is_not_projected(self):
        saved = self.admin.execute('SELECT * FROM fix1_shadow_test.prices ORDER BY period_start_utc DESC LIMIT 1').fetchone()
        self.admin.execute('DELETE FROM fix1_shadow_test.prices WHERE period_start_utc=%s', (saved[1],))
        with self.assertRaisesRegex(ValueError, 'Complete single-batch'):
            self.project()
        self.assertEqual(self.target(), [])
        self.admin.execute('INSERT INTO fix1_shadow_test.prices VALUES(%s,%s,%s,%s)', saved)
        self.admin.execute("UPDATE fix1_shadow_test.batches SET raw_html=%s", (b'tampered',))
        with self.assertRaises(ValueError):
            self.project()
        self.assertEqual(self.target(), [])

    def test_numeric_target_overflow_is_refused_and_four_decimal_price_remains_exact(self):
        self.admin.execute('TRUNCATE fix1_shadow_test.batches RESTART IDENTITY CASCADE')
        for replacement, price, accepted in ((b'100 000 000,00', Decimal('100000000.00'), False),
                                             (b'1 129,2801', Decimal('1129.2801'), True)):
            with self.subTest(price=price):
                raw = self.raw.replace(b'1 129,28', replacement)
                self.assertNotEqual(raw, self.raw)
                references = [(f'H{hour:02d}', price if hour == 1 else value)
                              for hour, (_, value) in enumerate(self.batch.rows, 1)]
                artifact = json.dumps([(hour, str(value)) for hour, value in references]).encode()
                batch = prepare_batch(raw=raw, day=DAY.isoformat(), source_url=self.batch.source_url,
                                      retrieved_at=self.batch.retrieved_at, reference_rows=references,
                                      reference_sha256=sha256(artifact).hexdigest())
                self.assertEqual(archive_batch(self.admin, batch, raw), 'INSERT')
                if accepted:
                    self.assertEqual(self.project(), dict(status='INSERT', inserted_periods=24))
                    self.assertEqual(self.target()[0][2], price)
                else:
                    with self.assertRaisesRegex(ValueError, 'NUMERIC'):
                        self.project()
                    self.assertEqual(self.target(), [])
                    self.admin.execute('TRUNCATE fix1_shadow_test.batches RESTART IDENTITY CASCADE')
