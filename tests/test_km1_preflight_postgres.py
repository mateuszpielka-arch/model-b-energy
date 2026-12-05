"""Read-only readiness/price audit in guarded disposable TLS fixtures only."""
from dataclasses import asdict, replace
from decimal import Decimal
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from uuid import uuid4

import test_km1_archive_session_postgres as sessions
from shadow_km1_preflight import preflight_target
from shadow_km1_transport import connect_archive_session

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sessions.reference.DSN, "explicit isolated PostgreSQL required")
class TargetPreflightPostgresTests(unittest.TestCase):
    snapshot = sessions.CandidateArchivePostgresTests.snapshot
    counts = sessions.CandidateArchivePostgresTests.counts

    def setUp(self):
        sessions.CandidateArchivePostgresTests.setUp(self)

    def catalog(self):
        return (
            self.admin.execute("SELECT rolname,rolconfig FROM pg_catalog.pg_roles WHERE rolname IN (%s,%s) ORDER BY rolname",
                               (self.owner, self.writer)).fetchall(),
            self.admin.execute("""SELECT oid::regclass::text,relacl::text FROM pg_catalog.pg_class
                WHERE oid IN ('actual.tge_fix1'::regclass,'fix1_evidence.batches'::regclass,
                              'fix1_evidence.prices'::regclass,'fix1_evidence.quarantine'::regclass)
                ORDER BY oid""").fetchall(),
            self.admin.execute("SELECT last_value,is_called FROM fix1_evidence.batches_id_seq").fetchall(),
        )

    def assert_no_audit_changes(self, rows, catalog):
        self.assertEqual(self.snapshot(), rows)
        self.assertEqual(self.catalog(), catalog)
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        self.assertEqual(self.admin.execute("SELECT * FROM model.forecasts").fetchall(), self.frozen)

    def test_ready_report_compares_all_432_prices_without_any_target_change(self):
        rows, catalog = self.snapshot(), self.catalog()
        result = preflight_target(self.contract, self.dsn, sessions.reference.MANIFEST)
        self.assertEqual((result["status"], result["writer_contract"]["status"]), ("READY_FOR_REVIEW", "CONTRACT_OK"))
        self.assertEqual((result["archive_comparison"]["status"], result["archive_comparison"]["reference_periods"]), ("MATCH", 432))
        self.assertTrue(result["read_only_enforced"])
        self.assertFalse(result["production_ready"])
        self.assertFalse(result["model_admission_performed"])
        self.assert_no_audit_changes(rows, catalog)

    def test_startup_read_only_blocks_insert_for_writer_and_does_not_change_role_defaults(self):
        from psycopg import sql
        from psycopg.errors import ReadOnlySqlTransaction
        self.admin.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only=off").format(sql.Identifier(self.writer)))
        rows, catalog = self.snapshot(), self.catalog()
        batch, _ = sessions.load_batches(sessions.MANIFEST)[0]
        with connect_archive_session(self.contract, self.dsn, read_only=True) as session:
            self.assertEqual(session.execute("SHOW default_transaction_read_only").fetchone()[0], "on")
            with self.assertRaises(ReadOnlySqlTransaction):
                session.execute("INSERT INTO actual.tge_fix1 VALUES(%s,1,123,%s,%s,%s,%s)",
                                (batch.delivery_date, batch.source_url, batch.retrieved_at, batch.retrieved_at, batch.raw_sha256))
        with connect_archive_session(self.contract, self.dsn) as session:
            self.assertEqual(session.execute("SHOW default_transaction_read_only").fetchone()[0], "off")
        self.assert_no_audit_changes(rows, catalog)

    def test_differences_missing_hour_and_missing_day_are_reported_without_repair(self):
        first, second, third = [batch.delivery_date for batch, _ in self.batches[:3]]
        self.admin.execute("UPDATE actual.tge_fix1 SET price_pln_mwh=price_pln_mwh+1 WHERE delivery_date=%s AND hour=1", (first,))
        self.admin.execute("DELETE FROM actual.tge_fix1 WHERE delivery_date=%s AND hour=12", (second,))
        self.admin.execute("DELETE FROM actual.tge_fix1 WHERE delivery_date=%s", (third,))
        rows, catalog = self.snapshot(), self.catalog()
        result = preflight_target(self.contract, self.dsn, sessions.reference.MANIFEST)
        comparison = result["archive_comparison"]["comparison"]
        self.assertEqual((result["status"], result["writer_contract"]["status"]), ("BLOCKED", "CONTRACT_OK"))
        self.assertEqual((comparison["different_periods"], comparison["matched_days"]), (1, 15))
        self.assertIn(second.isoformat(), comparison["incomplete_or_invalid_price_days"])
        self.assertIn(third.isoformat(), comparison["absent_history_days"])
        delta = next(day for day in comparison["compared_days"] if day["day"] == first.isoformat())["price_differences"][0]
        self.assertEqual(Decimal(delta["history_minus_reference_pln_mwh"]), Decimal(1))
        self.assert_no_audit_changes(rows, catalog)

    def test_price_audit_still_works_before_prepared_namespace_exists(self):
        rows, catalog = self.snapshot(), self.catalog()
        self.admin.execute("ALTER SCHEMA fix1_evidence RENAME TO unprepared_evidence")
        try:
            result = preflight_target(self.contract, self.dsn, sessions.reference.MANIFEST)
            self.assertEqual((result["status"], result["archive_comparison"]["status"]), ("BLOCKED", "MATCH"))
            self.assertEqual(result["writer_contract"]["status"], "BLOCKED")
            self.assertIsNone(self.admin.execute("SELECT to_regnamespace('fix1_evidence')").fetchone()[0])
        finally:
            self.admin.execute("ALTER SCHEMA unprepared_evidence RENAME TO fix1_evidence")
        self.assert_no_audit_changes(rows, catalog)

    def test_select_only_login_gets_price_report_but_cannot_be_admitted_as_writer(self):
        from psycopg import sql
        from psycopg.conninfo import make_conninfo
        reader, password = "km1_reader_" + uuid4().hex, uuid4().hex
        self.admin.execute(sql.SQL("CREATE ROLE {} LOGIN NOINHERIT PASSWORD {}").format(sql.Identifier(reader), sql.Literal(password)))
        def cleanup():
            self.admin.execute(sql.SQL("DROP OWNED BY {}").format(sql.Identifier(reader)))
            self.admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(reader)))
        self.addCleanup(cleanup)
        self.admin.execute(sql.SQL("GRANT USAGE ON SCHEMA actual TO {}").format(sql.Identifier(reader)))
        self.admin.execute(sql.SQL("GRANT SELECT ON actual.tge_fix1 TO {}").format(sql.Identifier(reader)))
        rows, catalog = self.snapshot(), self.catalog()
        result = preflight_target(replace(self.contract, user=reader),
                                  make_conninfo(self.dsn, user=reader, password=password), sessions.reference.MANIFEST)
        self.assertEqual((result["status"], result["archive_comparison"]["status"]), ("BLOCKED", "MATCH"))
        self.assertEqual(result["writer_contract"]["status"], "BLOCKED")
        self.assert_no_audit_changes(rows, catalog)

    def test_source_checkout_cli_runs_outside_checkout_and_sanitizes_tls_failure(self):
        from psycopg.conninfo import make_conninfo
        path = self.root / "contract.json"
        rows, catalog = self.snapshot(), self.catalog()
        bad = replace(self.contract, host="wrong-certificate-name.invalid")
        for contract, dsn, expected in ((self.contract, self.dsn, 0),
                (bad, make_conninfo(self.dsn, host=bad.host, hostaddr=bad.hostaddr), 1)):
            path.write_text(json.dumps({"version": 1, **asdict(contract)}))
            env = {**os.environ, "PYTHONPATH": "", "FIX1_KM1_CANDIDATE_DSN": dsn,
                   "FIX1_KM1_WRITE_CANDIDATE": "1", "DATABASE_URL": "_UNUSED_SECRET_"}
            child = subprocess.run([sys.executable, str(ROOT / "shadow_km1_preflight.py"), "--contract", str(path),
                                    "--manifest", str(sessions.reference.MANIFEST)],
                                   cwd=self.root, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(child.returncode, expected)
            result = json.loads(child.stderr if expected else child.stdout)
            self.assertFalse(result["archive_written"])
            self.assertFalse(result["production_ready"])
            for secret in (self.password, self.writer, self.database, bad.host, "_UNUSED_SECRET_", "Traceback"):
                self.assertNotIn(secret, child.stdout + child.stderr)
        self.assert_no_audit_changes(rows, catalog)
