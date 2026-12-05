"""Verified candidate API in a disposable TLS DB outside the old test prefix."""
from dataclasses import asdict, replace
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

import test_km1_archive_reconciliation as reference
from shadow_ingest_manifest import ingest_manifest, load_batches
from shadow_km1_bootstrap_plan import render_plan
from shadow_km1_legacy_projection import initialize_legacy_test, require_legacy_test_writer
from shadow_km1_package import build_candidate
from shadow_km1_transport import TransportContract, connect_archive_session, connect_transport
from shadow_postgres_archive import _guard, bind_evidence_contract_test, connect_test_database

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "tests/fixtures/tge_delivery_2026-12-05/manifest.json"


@unittest.skipUnless(reference.DSN, "explicit isolated PostgreSQL required")
class CandidateArchivePostgresTests(unittest.TestCase):
    def setUp(self):
        from psycopg import sql
        from psycopg.conninfo import conninfo_to_dict, make_conninfo
        # This existing guard precedes CREATE DATABASE or any fixture mutation.
        cluster = connect_test_database(reference.DSN)
        self.addCleanup(cluster.close)
        self.database = "km1_candidate_test_" + uuid4().hex
        self.assertIn(cluster.info.hostaddr, ("127.0.0.1", "::1"))
        self.assertTrue(self.database.startswith("km1_candidate_test_"))
        cluster.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(self.database)))
        self.addCleanup(lambda: cluster.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(self.database))))
        self.admin_dsn = make_conninfo(reference.DSN, dbname=self.database)
        fields = conninfo_to_dict(self.admin_dsn)
        ca = Path(os.environ["FIX1_KM1_TLS_ROOT_CERT"]).resolve(strict=True)
        self.admin_contract = TransportContract.from_mapping(dict(version=1, host=fields["host"],
            hostaddr=cluster.info.hostaddr, port=int(fields.get("port", 5432)), database=self.database,
            user=fields["user"], ca_file=str(ca), ca_sha256=sha256(ca.read_bytes()).hexdigest()))
        # Only the just-created, loopback-bound fixture DB is opened as admin.
        self.admin = connect_transport(self.admin_contract, self.admin_dsn)
        self.addCleanup(self.admin.close)
        self.admin.execute("CREATE SCHEMA actual")
        self.admin.execute("""CREATE TABLE actual.tge_fix1(
            delivery_date DATE NOT NULL, hour SMALLINT NOT NULL CHECK(hour BETWEEN 1 AND 24),
            price_pln_mwh NUMERIC(12,4) NOT NULL, source_url TEXT NOT NULL,
            first_seen_at_utc TIMESTAMPTZ NOT NULL, retrieved_at_utc TIMESTAMPTZ NOT NULL,
            raw_hash TEXT, PRIMARY KEY(delivery_date,hour))""")
        self.batches = load_batches(reference.MANIFEST)
        with self.admin.cursor() as cursor:
            cursor.executemany("INSERT INTO actual.tge_fix1 VALUES(%s,%s,%s,%s,%s,%s,%s)", [
                (batch.delivery_date, hour, price, batch.source_url, batch.retrieved_at, batch.retrieved_at, batch.raw_sha256)
                for batch, _ in self.batches for hour, (_, price) in enumerate(batch.rows, 1)])
        self.admin.execute("CREATE SCHEMA model")
        self.admin.execute("CREATE TABLE model.forecasts(id int,status text,prices jsonb)")
        self.admin.execute("""INSERT INTO model.forecasts VALUES(1,'FROZEN','[{"hour":1,"price":777}]')""")
        self.before = self.snapshot()
        self.frozen = self.admin.execute("SELECT * FROM model.forecasts").fetchall()
        self.owner, self.writer = "km1_owner_" + uuid4().hex, "km1_writer_" + uuid4().hex
        def cleanup(role):
            if self.admin.execute("SELECT EXISTS(SELECT 1 FROM pg_catalog.pg_roles WHERE rolname=%s)", (role,)).fetchone()[0]:
                self.admin.execute(sql.SQL("DROP OWNED BY {}").format(sql.Identifier(role)))
                self.admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))
        self.addCleanup(cleanup, self.owner)
        self.addCleanup(cleanup, self.writer)
        try:
            cursor = self.admin.execute(render_plan(self.database, writer=self.writer, owner=self.owner), prepare=False)
            while cursor.nextset():
                pass
        except Exception:
            self.admin.rollback()
            raise
        self.password = uuid4().hex  # Disposable fixture password, never production.
        self.admin.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(sql.Identifier(self.writer), sql.Literal(self.password)))
        self.dsn = make_conninfo(self.admin_dsn, user=self.writer, password=self.password)
        self.contract = replace(self.admin_contract, user=self.writer)
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def snapshot(self):
        return self.admin.execute("SELECT * FROM actual.tge_fix1 ORDER BY delivery_date,hour").fetchall()

    def counts(self):
        return tuple(self.admin.execute("SELECT count(*) FROM fix1_evidence." + table).fetchone()[0]
                     for table in ("batches", "prices", "quarantine")) + (
                     self.admin.execute("SELECT count(*) FROM actual.tge_fix1 WHERE delivery_date='2026-12-05'").fetchone()[0],)

    def assert_original(self):
        days = {batch.delivery_date for batch, _ in self.batches}
        self.assertEqual([row for row in self.snapshot() if row[0] in days], self.before)
        self.assertEqual(self.admin.execute("SELECT * FROM model.forecasts").fetchall(), self.frozen)
        for namespace in ("fix1_shadow_test", "km1_legacy_test"):
            self.assertIsNone(self.admin.execute("SELECT to_regnamespace(%s)", (namespace,)).fetchone()[0])

    def ingest(self):
        with connect_archive_session(self.contract, self.dsn) as session:
            return ingest_manifest(MANIFEST, conn=session, retry_lock=True,
                                   legacy_projection=True, legacy_contract_test=True)

    def test_exact_verified_candidate_writes_and_replays_without_test_database_prefix(self):
        self.assertFalse(self.database.startswith("fix1_shadow_test"))
        first = self.ingest()
        accepted = self.snapshot()
        replay = self.ingest()
        self.assertEqual((first["canonical_inserted_periods"], first["legacy_inserted_periods"]), (24, 24))
        self.assertEqual((replay["canonical_inserted_periods"], replay["legacy_inserted_periods"]), (0, 0))
        self.assertEqual(first["results"][0]["accepted_capture"], replay["results"][0]["accepted_capture"])
        self.assertEqual(self.snapshot(), accepted)
        self.assertEqual(self.counts(), (1, 24, 0, 24))
        self.assert_original()

    def test_h12_failure_rolls_back_both_archives_and_new_session_resumes_same_manifest(self):
        from psycopg.errors import CheckViolation
        self.admin.execute("""ALTER TABLE actual.tge_fix1 ADD CONSTRAINT candidate_fail
            CHECK(delivery_date<>'2026-12-05' OR hour<>12)""")
        with self.assertRaises(CheckViolation):
            self.ingest()
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        self.admin.execute("ALTER TABLE actual.tge_fix1 DROP CONSTRAINT candidate_fail")
        self.assertEqual(self.ingest()["legacy_inserted_periods"], 24)
        batch, _ = load_batches(MANIFEST)[0]
        self.assertEqual(self.admin.execute("SELECT DISTINCT first_seen_at_utc FROM actual.tge_fix1 WHERE delivery_date='2026-12-05'").fetchall(),
                         [(batch.retrieved_at,)])
        self.assert_original()

    def test_partial_target_conflict_is_retained_and_quarantine_blocks_candidate_replay(self):
        batch, _ = load_batches(MANIFEST)[0]
        self.admin.execute("INSERT INTO actual.tge_fix1 VALUES(%s,12,123,%s,%s,%s,%s)",
                           (batch.delivery_date, batch.source_url, batch.retrieved_at, batch.retrieved_at, batch.raw_sha256))
        before = self.snapshot()
        for _ in range(2):
            result = self.ingest()
            self.assertTrue(result["results"][0]["scoring_blocked_by_quarantine"])
            self.assertEqual(self.counts(), (1, 24, 1, 1))
            self.assertEqual(self.snapshot(), before)
        self.assert_original()

    def test_privileged_login_excessive_grant_and_schema_drift_refuse_without_repair(self):
        from psycopg import sql
        from psycopg.errors import RaiseException
        with self.assertRaises(ValueError):
            connect_archive_session(self.admin_contract, self.admin_dsn)
        self.admin.execute(sql.SQL("GRANT UPDATE ON actual.tge_fix1 TO {}").format(sql.Identifier(self.writer)))
        with self.assertRaises(ValueError):
            connect_archive_session(self.contract, self.dsn)
        self.assertTrue(self.admin.execute("SELECT has_table_privilege(%s,'actual.tge_fix1','UPDATE')", (self.writer,)).fetchone()[0])
        self.admin.execute(sql.SQL("REVOKE UPDATE ON actual.tge_fix1 FROM {}").format(sql.Identifier(self.writer)))
        self.admin.execute("ALTER TABLE fix1_evidence.prices ALTER COLUMN price TYPE numeric(12,2)")
        with self.assertRaises(RaiseException):
            connect_archive_session(self.contract, self.dsn)
        self.assertEqual(self.admin.execute("""SELECT format_type(atttypid,atttypmod) FROM pg_catalog.pg_attribute
            WHERE attrelid='fix1_evidence.prices'::regclass AND attname='price'""").fetchone()[0], "numeric(12,2)")
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        self.assert_original()

    def test_raw_test_modes_and_candidate_omission_or_provisioning_remain_forbidden(self):
        with self.assertRaises(ValueError):
            connect_test_database(self.dsn)
        with connect_transport(self.contract, self.dsn) as raw:
            with self.assertRaises(ValueError):
                _guard(raw)
            with self.assertRaises(ValueError):
                bind_evidence_contract_test(raw)
        with connect_archive_session(self.contract, self.dsn) as session:
            for action in (lambda: ingest_manifest(MANIFEST, conn=session),
                           lambda: ingest_manifest(MANIFEST, conn=session, legacy_projection=True),
                           lambda: initialize_legacy_test(session, contract_test=True),
                           lambda: require_legacy_test_writer(session)):
                with self.assertRaises(ValueError):
                    action()
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        self.assert_original()

    def test_packaged_factory_and_ingest_work_outside_checkout_without_old_guard_exemption(self):
        bundle = self.root / "candidate.pyz"
        build_candidate(ROOT, bundle, "a" * 40)
        path = self.root / "contract.json"
        path.write_text(json.dumps({"version": 1, **asdict(self.contract)}))
        script = """
import json, os, sys
sys.path.insert(0,sys.argv[1])
import shadow_km1_transport as transport
from shadow_ingest_manifest import ingest_manifest
assert transport.__file__.startswith(sys.argv[1]+'/')
with transport.connect_archive_session(transport.load_contract(sys.argv[2]),os.environ['FIX1_KM1_CANDIDATE_DSN']) as session:
    report=ingest_manifest(sys.argv[3],conn=session,legacy_projection=True,legacy_contract_test=True)
print(json.dumps(report))
"""
        env = {**os.environ, "PYTHONPATH": "", "FIX1_KM1_CANDIDATE_DSN": self.dsn}
        for expected in (24, 0):
            child = subprocess.run([sys.executable, "-c", script, str(bundle), str(path), str(MANIFEST)],
                                   cwd=self.root, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(child.returncode, 0)
            result = json.loads(child.stdout)
            self.assertEqual((result["canonical_inserted_periods"], result["legacy_inserted_periods"]), (expected, expected))
        self.assert_original()
