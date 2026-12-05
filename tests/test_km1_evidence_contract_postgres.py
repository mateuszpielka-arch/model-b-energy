"""Prepared ledger + actual-shaped archive, only in a guarded disposable database."""
from datetime import date
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

import test_km1_bootstrap_postgres as bootstrap
import test_km1_package as package
from shadow_ingest_manifest import ingest_manifest, load_batches
from shadow_km1_package import build_candidate
from shadow_postgres_archive import bind_evidence_contract_test, connect_test_database, require_append_only_writer


@unittest.skipUnless(bootstrap.reconciliation.DSN, "explicit isolated PostgreSQL required")
class EvidenceContractPostgresTests(unittest.TestCase):
    snapshot = bootstrap.BootstrapPostgresTests.snapshot
    apply = bootstrap.BootstrapPostgresTests.apply

    def setUp(self):
        bootstrap.BootstrapPostgresTests.setUp(self)
        from psycopg import sql
        from psycopg.conninfo import make_conninfo
        self.apply()
        password = uuid4().hex  # Disposable credentials, never a production environment.
        self.admin.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(sql.Identifier(self.writer), sql.Literal(password)))
        self.writer_dsn = make_conninfo(self.reader_dsn, user=self.writer, password=password)
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.bundle = self.root / "candidate.pyz"
        build_candidate(package.ROOT, self.bundle, package.REVISION)
        self.evidence = self.root / "evidence"
        self.evidence.mkdir()
        self.env = {**os.environ, "PYTHONPATH": "", "FIX1_SHADOW_TEST_DSN": self.writer_dsn,
                    "FIX1_KM1_EVIDENCE_ROOT": str(self.evidence),
                    **{name: "1" for name in ("FIX1_KM1_WRITE_ISOLATED", "FIX1_KM1_REQUIRE_APPEND_ONLY",
                        "FIX1_KM1_PROJECT_LEGACY_TEST", "FIX1_KM1_LEGACY_CONTRACT_TEST",
                        "FIX1_KM1_EVIDENCE_CONTRACT_TEST")}}

    def run_candidate(self, *, manifest=None, instant="2026-12-04T11:00:00+01:00"):
        if manifest is None:
            command = [sys.executable, "-c", package.RUN_CANDIDATE, str(self.bundle), str(package.FIXTURE), instant]
        else:
            script = ("import sys; sys.path.insert(0,sys.argv[1]); "
                      "from shadow_km1_collector import main; raise SystemExit(main(sys.argv[2:]))")
            command = [sys.executable, "-c", script, str(self.bundle), "--manifest", str(manifest),
                       "--write-test", "--require-append-only", "--project-legacy-test",
                       "--legacy-contract-test", "--evidence-contract-test"]
        child = subprocess.run(command, cwd=self.root, env=self.env, capture_output=True, text=True, timeout=30)
        # Strict JSON also detects pipeline warnings; never echo environments or driver errors.
        self.assertIn(child.returncode, (0, 1, 2))
        return child.returncode, json.loads(child.stderr if child.returncode == 1 else child.stdout)

    def counts(self):
        return tuple(self.admin.execute("SELECT count(*) FROM fix1_evidence." + table).fetchone()[0]
                     for table in ("batches", "prices", "quarantine")) + (
                     self.admin.execute("SELECT count(*) FROM actual.tge_fix1 WHERE delivery_date='2026-12-05'").fetchone()[0],)

    def assert_old_data(self):
        self.assertEqual([row for row in self.snapshot() if row[0] != date(2026, 12, 5)], self.actual_before)
        self.assertEqual(self.admin.execute("SELECT * FROM model.forecasts").fetchall(), self.models_before)
        self.assertIsNone(self.admin.execute("SELECT to_regnamespace('fix1_shadow_test')").fetchone()[0])

    def test_standalone_scheduler_insert_and_replay_preserve_payload_and_first_metadata(self):
        code, first = self.run_candidate()
        self.assertEqual((code, first["canonical_schema"], first["legacy_target"]),
                         (0, "fix1_evidence", "actual.tge_fix1"))
        self.assertEqual((first["canonical_inserted_periods"], first["legacy_inserted_periods"]), (24, 24))
        accepted = self.snapshot()
        batch, raw = load_batches(first["manifest"])[0]
        stored = self.admin.execute("SELECT raw_html,source_url,retrieved_at FROM fix1_evidence.batches").fetchone()
        self.assertEqual((bytes(stored[0]), stored[1], stored[2]), (raw, batch.source_url, batch.retrieved_at))
        code, second = self.run_candidate()
        self.assertEqual((code, second["canonical_inserted_periods"], second["legacy_inserted_periods"]), (0, 0, 0))
        self.assertEqual(second["results"][0]["accepted_capture"], first["results"][0]["accepted_capture"])
        self.assertEqual(self.snapshot(), accepted)
        self.assertEqual(self.counts(), (1, 24, 0, 24))
        self.assert_old_data()

    def test_source_and_target_failure_roll_back_both_then_resume_same_manifest_offline(self):
        for relation, constraint in (
                ("fix1_evidence.prices", "price<0"),
                ("actual.tge_fix1", "delivery_date<>'2026-12-05' OR hour<>12")):
            with self.subTest(relation=relation):
                # The disposable fixtures are empty at each injected failure boundary.
                self.admin.execute("ALTER TABLE " + relation + " ADD CONSTRAINT injected_failure CHECK (" + constraint + ")")
                code, failed = self.run_candidate()
                self.assertEqual((code, failed["status"], failed["recovery_action"]), (1, "FAILED", "REPLAY_SAME_MANIFEST"))
                self.assertEqual(self.counts(), (0, 0, 0, 0))
                self.assert_old_data()
                self.admin.execute("ALTER TABLE " + relation + " DROP CONSTRAINT injected_failure")
                code, resumed = self.run_candidate(manifest=failed["manifest"])
                self.assertEqual((code, resumed["canonical_inserted_periods"], resumed["legacy_inserted_periods"]), (0, 24, 24))
                self.assert_old_data()
                # Reset only disposable test fixtures to exercise the other failure boundary.
                self.admin.execute("DELETE FROM actual.tge_fix1 WHERE delivery_date='2026-12-05'")
                self.admin.execute("TRUNCATE fix1_evidence.prices,fix1_evidence.quarantine,fix1_evidence.batches")

    def test_partial_target_is_retained_and_quarantine_is_sticky_across_replay(self):
        batch, _ = load_batches(package.FIXTURE / "manifest.json")[0]
        self.admin.execute("INSERT INTO actual.tge_fix1 VALUES(%s,12,123,%s,%s,%s,%s)",
                           (batch.delivery_date, batch.source_url, batch.retrieved_at, batch.retrieved_at, batch.raw_sha256))
        before = self.snapshot()
        code, blocked = self.run_candidate()
        self.assertEqual((code, blocked["status"]), (2, "BLOCKED_BY_QUARANTINE"))
        self.assertEqual(self.counts(), (1, 24, 1, 1))
        code, again = self.run_candidate(manifest=blocked["manifest"])
        self.assertEqual((code, again["results"][0]["scoring_blocked_by_quarantine"]), (2, True))
        self.assertEqual(self.counts(), (1, 24, 1, 1))
        self.assertEqual(self.snapshot(), before)
        self.assert_old_data()

    def test_prepared_schema_drift_refuses_before_writing_and_never_migrates(self):
        self.admin.execute("ALTER TABLE fix1_evidence.prices ALTER COLUMN price TYPE numeric(12,2)")
        code, failed = self.run_candidate()
        self.assertEqual((code, failed["phase"]), (1, "writer_permissions"))
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        self.assertEqual(self.admin.execute("""SELECT format_type(atttypid,atttypmod) FROM pg_attribute
            WHERE attrelid='fix1_evidence.prices'::regclass AND attname='price'""").fetchone()[0], "numeric(12,2)")
        self.assert_old_data()

    def test_login_search_path_cannot_mask_excessive_writer_privileges(self):
        from psycopg import sql
        # Emulate a login/DSN with public before explicitly listed pg_catalog.
        # These functions lie about effective rights without modifying catalogs.
        self.admin.execute("""CREATE FUNCTION public.has_table_privilege(name,text,text)
            RETURNS boolean LANGUAGE sql AS $$ SELECT $3 IN ('SELECT','INSERT') $$""")
        self.admin.execute("""CREATE FUNCTION public.has_any_column_privilege(name,text,text)
            RETURNS boolean LANGUAGE sql AS $$ SELECT false $$""")
        self.admin.execute(sql.SQL("ALTER ROLE {} SET search_path=public,pg_catalog").format(sql.Identifier(self.writer)))
        self.admin.execute(sql.SQL("GRANT UPDATE ON actual.tge_fix1,fix1_evidence.prices TO {}").format(sql.Identifier(self.writer)))
        with connect_test_database(self.writer_dsn) as raw:
            # Prove this fixture would hide a forbidden grant under the login path.
            self.assertFalse(raw.execute("SELECT has_table_privilege(current_user,'actual.tge_fix1','UPDATE')").fetchone()[0])
            self.assertTrue(raw.execute("SELECT pg_catalog.has_table_privilege(current_user,'actual.tge_fix1','UPDATE')").fetchone()[0])
            writer = bind_evidence_contract_test(raw)
            self.assertEqual(raw.execute("SHOW search_path").fetchone()[0], "pg_catalog, pg_temp")
            with self.assertRaises(ValueError):
                require_append_only_writer(writer)
        code, failed = self.run_candidate()
        self.assertEqual((code, failed["phase"]), (1, "writer_permissions"))
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        self.assert_old_data()

    def test_catalog_binding_survives_rollback_retry_and_does_not_change_default_adapter(self):
        with connect_test_database(self.writer_dsn) as raw:
            raw.execute("SET search_path=public,pg_catalog")
            writer = bind_evidence_contract_test(raw)
            from psycopg.errors import DivisionByZero
            with self.assertRaises(DivisionByZero):
                with writer.transaction():
                    writer.execute("SELECT 1/0")
            self.assertEqual(raw.execute("SHOW search_path").fetchone()[0], "pg_catalog, pg_temp")
            result = ingest_manifest(package.FIXTURE / "manifest.json", conn=writer,
                                     legacy_projection=True, legacy_contract_test=True)
            self.assertEqual((result["canonical_inserted_periods"], result["legacy_inserted_periods"]), (24, 24))
        # A fresh default connection remains under its original login path.
        with connect_test_database(self.writer_dsn) as untouched:
            self.assertNotEqual(untouched.execute("SHOW search_path").fetchone()[0], "pg_catalog, pg_temp")
        self.assert_old_data()

    def test_temporary_catalog_relation_cannot_hide_unsafe_role_capabilities(self):
        from psycopg import sql
        self.admin.execute(sql.SQL("ALTER ROLE {} CREATEDB").format(sql.Identifier(self.writer)))
        with connect_test_database(self.writer_dsn) as raw:
            raw.execute("CREATE TEMP TABLE pg_roles AS SELECT * FROM pg_catalog.pg_roles")
            raw.execute("UPDATE pg_temp.pg_roles SET rolcreatedb=false")
            # Omitting pg_temp from the path searches it implicitly first for relations.
            raw.execute("SET search_path=pg_catalog")
            self.assertFalse(raw.execute("SELECT rolcreatedb FROM pg_roles WHERE rolname=current_user").fetchone()[0])
            self.assertTrue(raw.execute("SELECT rolcreatedb FROM pg_catalog.pg_roles WHERE rolname=current_user").fetchone()[0])
            writer = bind_evidence_contract_test(raw)
            self.assertTrue(raw.execute("SELECT rolcreatedb FROM pg_roles WHERE rolname=current_user").fetchone()[0])
            with self.assertRaises(ValueError):
                require_append_only_writer(writer)
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        self.assert_old_data()

    def test_real_day_lock_retries_same_bound_session_after_complete_rollback(self):
        from psycopg.pq import TransactionStatus
        day = date(2026, 12, 5)
        self.admin.execute("BEGIN")
        self.admin.execute("SELECT pg_advisory_xact_lock(716101,%s)", (day.toordinal(),))
        try:
            with connect_test_database(self.writer_dsn) as raw:
                raw.execute("SET lock_timeout='100ms'")
                writer = bind_evidence_contract_test(raw)
                delays = []
                def release(delay):
                    delays.append(delay)
                    self.assertEqual(raw.info.transaction_status, TransactionStatus.IDLE)
                    self.assertEqual(self.counts(), (0, 0, 0, 0))
                    self.admin.execute("COMMIT")
                result = ingest_manifest(package.FIXTURE / "manifest.json", conn=writer, retry_lock=True,
                                         retry_observer=release, legacy_projection=True, legacy_contract_test=True)
                self.assertEqual(delays, [0.25])
                self.assertEqual((result["canonical_inserted_periods"], result["legacy_inserted_periods"]), (24, 24))
        finally:
            self.admin.execute("ROLLBACK")
        self.assert_old_data()

    def test_23_and_25h_scheduler_refusals_persist_events_without_database_rows(self):
        for instant, periods in (("2026-03-28T11:00:00+01:00", 23), ("2026-10-24T11:00:00+02:00", 25)):
            code, result = self.run_candidate(instant=instant)
            self.assertEqual((code, result["expected_periods"], result["archive_written"]), (2, periods, False))
            self.assertTrue(Path(result["event_file"]).is_file())
            self.assertEqual(self.counts(), (0, 0, 0, 0))
        self.assert_old_data()
