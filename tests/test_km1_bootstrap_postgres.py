"""Execute the exact review SQL only after an isolated loopback DB guard."""
import unittest
from uuid import uuid4

import test_km1_archive_reconciliation as reconciliation
from shadow_km1_bootstrap_plan import render_plan
from shadow_postgres_archive import connect_test_database


@unittest.skipUnless(reconciliation.DSN, "explicit isolated PostgreSQL required")
class BootstrapPostgresTests(unittest.TestCase):
    snapshot = reconciliation.LegacyReconciliationTests.snapshot

    def setUp(self):
        reconciliation.LegacyReconciliationTests.setUp(self)
        from psycopg import sql
        self.writer = "km1_writer_" + uuid4().hex
        self.owner = "km1_owner_" + uuid4().hex
        self.database = self.admin.info.dbname
        self.admin.execute("CREATE SCHEMA model")
        self.admin.execute("CREATE TABLE model.forecasts(id int,status text,prices jsonb)")
        self.admin.execute("""INSERT INTO model.forecasts VALUES(1,'FROZEN','[{"hour":1,"price":777}]')""")
        self.actual_before = self.snapshot()
        self.models_before = self.admin.execute("SELECT * FROM model.forecasts").fetchall()
        def cleanup(role):
            if self.admin.execute("SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=%s)", (role,)).fetchone()[0]:
                self.admin.execute(sql.SQL("DROP OWNED BY {}").format(sql.Identifier(role)))
                self.admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))
        self.addCleanup(cleanup, self.owner)
        self.addCleanup(cleanup, self.writer)

    def apply(self, *, database=None):
        # The inherited setUp already used connect_test_database before any DDL.
        text = render_plan(database or self.database, writer=self.writer, owner=self.owner)
        try:
            cursor = self.admin.execute(text, prepare=False)
            while cursor.nextset():
                pass
        except Exception:
            self.admin.rollback()  # A failed BEGIN/COMMIT script must fully roll back.
            raise

    def assert_original_data(self):
        self.assertEqual(self.snapshot(), self.actual_before)
        self.assertEqual(self.admin.execute("SELECT * FROM model.forecasts").fetchall(), self.models_before)

    def assert_not_provisioned(self):
        self.assertIsNone(self.admin.execute("SELECT to_regnamespace('fix1_evidence')").fetchone()[0])

    def test_plan_provisions_append_only_nonowner_and_reruns_without_changing_rows(self):
        from psycopg import sql
        from psycopg.conninfo import make_conninfo
        from psycopg.errors import InsufficientPrivilege
        # A working app login must not depend on PUBLIC's database CONNECT grant.
        self.admin.execute(sql.SQL("REVOKE CONNECT ON DATABASE {} FROM PUBLIC").format(sql.Identifier(self.database)))
        self.apply()
        self.assert_original_data()
        self.assertTrue(self.admin.execute("SELECT has_database_privilege(%s,current_database(),'CONNECT')",
                                           (self.writer,)).fetchone()[0])
        self.assertEqual(self.admin.execute("SELECT rolcanlogin,rolsuper,rolcreatedb,rolcreaterole,rolbypassrls FROM pg_roles WHERE rolname=%s",
                                           (self.writer,)).fetchone(), (True, False, False, False, False))
        self.assertFalse(self.admin.execute("SELECT pg_has_role(%s,%s,'MEMBER')", (self.writer,self.owner)).fetchone()[0])
        password = uuid4().hex  # Disposable test login only; the rendered plan has no password.
        self.admin.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(sql.Identifier(self.writer), sql.Literal(password)))
        dsn = make_conninfo(self.reader_dsn, user=self.writer, password=password)
        batch, raw = self.batches[0]
        with connect_test_database(dsn) as writer:
            with writer.transaction():
                bid = writer.execute("""INSERT INTO fix1_evidence.batches
                    (delivery_date,raw_sha256,reference_sha256,parser_version,source_url,retrieved_at,raw_html)
                    VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                    (batch.delivery_date,batch.raw_sha256,batch.reference_sha256,batch.parser_version,
                     batch.source_url,batch.retrieved_at,raw)).fetchone()[0]
                for period, price in batch.rows:
                    writer.execute("INSERT INTO fix1_evidence.prices VALUES(%s,%s,%s,%s)",
                                   (batch.delivery_date,period,price,bid))
                writer.execute("INSERT INTO fix1_evidence.quarantine(batch_id,reason) VALUES(%s,'test permission rehearsal')", (bid,))
            for relation in ("fix1_evidence.batches","fix1_evidence.prices","fix1_evidence.quarantine","actual.tge_fix1"):
                column = "price_pln_mwh" if relation == "actual.tge_fix1" else "delivery_date" if relation != "fix1_evidence.quarantine" else "reason"
                for statement in (f"UPDATE {relation} SET {column}={column}", f"DELETE FROM {relation}", f"TRUNCATE {relation}"):
                    with self.assertRaises(InsufficientPrivilege):
                        writer.execute(statement)
        rows_before = [self.admin.execute("SELECT * FROM "+name).fetchall() for name in
                       ("fix1_evidence.batches","fix1_evidence.prices","fix1_evidence.quarantine")]
        self.assertEqual([len(x) for x in rows_before], [1,24,1])
        self.apply()
        self.assertEqual([self.admin.execute("SELECT * FROM "+name).fetchall() for name in
                          ("fix1_evidence.batches","fix1_evidence.prices","fix1_evidence.quarantine")], rows_before)
        self.assert_original_data()

    def test_wrong_database_binding_rolls_back_before_creating_roles_or_schema(self):
        from psycopg.errors import RaiseException
        with self.assertRaises(RaiseException):
            self.apply(database="fix1_shadow_test_wrong_target")
        self.assert_not_provisioned()
        self.assertEqual(self.admin.execute("SELECT count(*) FROM pg_roles WHERE rolname IN (%s,%s)",
                                           (self.writer,self.owner)).fetchone()[0], 0)
        self.assert_original_data()

    def test_existing_unsafe_role_is_refused_without_altering_it_or_creating_objects(self):
        from psycopg import sql
        from psycopg.errors import RaiseException
        self.admin.execute(sql.SQL("CREATE ROLE {} LOGIN SUPERUSER NOINHERIT").format(sql.Identifier(self.writer)))
        with self.assertRaises(RaiseException):
            self.apply()
        self.assertTrue(self.admin.execute("SELECT rolsuper FROM pg_roles WHERE rolname=%s", (self.writer,)).fetchone()[0])
        self.assertFalse(self.admin.execute("SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=%s)", (self.owner,)).fetchone()[0])
        self.assert_not_provisioned()
        self.assert_original_data()

    def test_existing_namespace_owner_is_not_reassigned(self):
        from psycopg.errors import RaiseException
        self.admin.execute("CREATE SCHEMA fix1_evidence")
        owner_before = self.admin.execute("SELECT nspowner FROM pg_namespace WHERE nspname='fix1_evidence'").fetchone()[0]
        with self.assertRaises(RaiseException):
            self.apply()
        self.assertEqual(self.admin.execute("SELECT nspowner FROM pg_namespace WHERE nspname='fix1_evidence'").fetchone()[0], owner_before)
        self.assertIsNone(self.admin.execute("SELECT to_regclass('fix1_evidence.batches')").fetchone()[0])
        self.assertEqual(self.admin.execute("SELECT count(*) FROM pg_roles WHERE rolname IN (%s,%s)",
                                           (self.writer,self.owner)).fetchone()[0], 0)
        self.assert_original_data()

    def test_temporary_role_catalog_cannot_hide_existing_createdb_writer(self):
        from psycopg import sql
        from psycopg.errors import RaiseException
        self.admin.execute(sql.SQL("CREATE ROLE {} LOGIN CREATEDB NOINHERIT").format(sql.Identifier(self.writer)))
        self.admin.execute("CREATE TEMP TABLE pg_roles AS SELECT * FROM pg_catalog.pg_roles")
        self.admin.execute("UPDATE pg_temp.pg_roles SET rolcreatedb=false")
        self.admin.execute("SET search_path=pg_catalog")
        self.assertFalse(self.admin.execute("SELECT rolcreatedb FROM pg_roles WHERE rolname=%s",
                                            (self.writer,)).fetchone()[0])
        with self.assertRaises(RaiseException):
            self.apply()
        self.assertTrue(self.admin.execute("SELECT rolcreatedb FROM pg_catalog.pg_roles WHERE rolname=%s",
                                           (self.writer,)).fetchone()[0])
        self.assert_not_provisioned()
        self.assert_original_data()

    def test_public_database_create_privilege_is_refused_without_rewriting_acl(self):
        from psycopg import sql
        from psycopg.errors import RaiseException
        self.admin.execute(sql.SQL("GRANT CREATE ON DATABASE {} TO PUBLIC").format(sql.Identifier(self.database)))
        before = self.admin.execute("SELECT datacl::text FROM pg_database WHERE datname=current_database()").fetchone()[0]
        with self.assertRaises(RaiseException):
            self.apply()
        self.assertEqual(self.admin.execute("SELECT datacl::text FROM pg_database WHERE datname=current_database()").fetchone()[0], before)
        self.assert_not_provisioned()
        self.assertEqual(self.admin.execute("SELECT count(*) FROM pg_roles WHERE rolname IN (%s,%s)",
                                           (self.writer,self.owner)).fetchone()[0], 0)
        self.assert_original_data()

    def test_existing_evidence_type_drift_is_not_auto_migrated(self):
        from psycopg.errors import RaiseException
        self.apply()
        self.admin.execute("ALTER TABLE fix1_evidence.prices ALTER COLUMN price TYPE numeric(12,2)")
        with self.assertRaises(RaiseException):
            self.apply()
        actual_type = self.admin.execute("""SELECT format_type(atttypid,atttypmod) FROM pg_attribute
            WHERE attrelid='fix1_evidence.prices'::regclass AND attname='price'""").fetchone()[0]
        self.assertEqual(actual_type, "numeric(12,2)")
        self.assert_original_data()

    def test_actual_trigger_rejection_rolls_back_new_roles_schema_and_grants(self):
        from psycopg.errors import RaiseException
        self.admin.execute("""CREATE FUNCTION actual.keep_row() RETURNS trigger LANGUAGE plpgsql
            AS $$ BEGIN RETURN NEW; END; $$""")
        self.admin.execute("CREATE TRIGGER keep_row BEFORE INSERT ON actual.tge_fix1 FOR EACH ROW EXECUTE FUNCTION actual.keep_row()")
        with self.assertRaises(RaiseException):
            self.apply()
        self.assert_not_provisioned()
        self.assertEqual(self.admin.execute("SELECT count(*) FROM pg_roles WHERE rolname IN (%s,%s)",
                                           (self.writer,self.owner)).fetchone()[0], 0)
        self.assert_original_data()


if __name__ == "__main__":
    unittest.main()

