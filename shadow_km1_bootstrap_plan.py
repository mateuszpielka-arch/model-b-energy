"""Render an atomic KM1 bootstrap plan; never connects to or deploys a database."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

ROLE = re.compile(r"km1_[a-z0-9_]{1,59}\Z")
DATABASE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,62}\Z")

TEMPLATE = r"""
-- REVIEW/APPLY ONLY WITH SEPARATE AUTHORIZATION AND PROVISIONING IDENTITY.
-- No prices, source timestamps, passwords or existing role settings are changed.
BEGIN;
SET LOCAL search_path=pg_catalog,pg_temp;
DO $km1_database$
BEGIN
 IF current_database() <> '{database}' OR current_user <> session_user THEN
  RAISE EXCEPTION 'KM1 bootstrap requires its bound database and original provisioning identity';
 END IF;
END;
$km1_database$;
SELECT pg_advisory_xact_lock(716102,0);
DO $km1_roles$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='{owner}') THEN
  CREATE ROLE {owner} NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
 END IF;
 IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='{writer}') THEN
  CREATE ROLE {writer} LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname IN ('{owner}','{writer}')
           AND (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls OR rolinherit))
    OR (SELECT rolcanlogin FROM pg_roles WHERE rolname='{owner}')
    OR NOT (SELECT rolcanlogin FROM pg_roles WHERE rolname='{writer}')
    OR EXISTS(SELECT 1 FROM pg_auth_members WHERE member IN
              (SELECT oid FROM pg_roles WHERE rolname IN ('{owner}','{writer}'))) THEN
  RAISE EXCEPTION 'KM1 existing roles require review; no role is altered';
 END IF;
END;
$km1_roles$;
CREATE SCHEMA IF NOT EXISTS fix1_evidence AUTHORIZATION {owner};
DO $km1_owner$
BEGIN
 IF (SELECT nspowner FROM pg_namespace WHERE nspname='fix1_evidence') <>
    (SELECT oid FROM pg_roles WHERE rolname='{owner}')
    OR has_schema_privilege('{writer}','fix1_evidence','CREATE') THEN
  RAISE EXCEPTION 'KM1 evidence namespace ownership/permissions differ';
 END IF;
END;
$km1_owner$;
SET LOCAL ROLE {owner};
CREATE TABLE IF NOT EXISTS fix1_evidence.batches(
 id BIGSERIAL PRIMARY KEY, delivery_date DATE NOT NULL,
 raw_sha256 TEXT NOT NULL, reference_sha256 TEXT NOT NULL,
 parser_version TEXT NOT NULL, source_url TEXT NOT NULL,
 retrieved_at TIMESTAMPTZ NOT NULL, raw_html BYTEA NOT NULL,
 UNIQUE(delivery_date,raw_sha256,reference_sha256,parser_version)
);
CREATE TABLE IF NOT EXISTS fix1_evidence.prices(
 delivery_date DATE NOT NULL, period_start_utc TIMESTAMPTZ NOT NULL,
 price NUMERIC NOT NULL, batch_id BIGINT NOT NULL REFERENCES fix1_evidence.batches(id),
 PRIMARY KEY(delivery_date,period_start_utc)
);
CREATE TABLE IF NOT EXISTS fix1_evidence.quarantine(
 batch_id BIGINT PRIMARY KEY REFERENCES fix1_evidence.batches(id),
 reason TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
RESET ROLE;
DO $km1_schema$
DECLARE object_name text; object_oid regclass; observed text[]; wanted text[]; wanted_key smallint[];
BEGIN
 FOREACH object_name IN ARRAY ARRAY['fix1_evidence.batches','fix1_evidence.prices',
                                    'fix1_evidence.quarantine','actual.tge_fix1'] LOOP
  object_oid := to_regclass(object_name);
  IF object_oid IS NULL THEN RAISE EXCEPTION 'KM1 required relation is absent'; END IF;
  IF EXISTS(SELECT 1 FROM pg_class WHERE oid=object_oid
            AND (relkind<>'r' OR relrowsecurity OR relforcerowsecurity OR relhasrules))
     OR EXISTS(SELECT 1 FROM pg_trigger WHERE tgrelid=object_oid AND NOT tgisinternal AND tgenabled<>'D')
     OR EXISTS(SELECT 1 FROM pg_attribute WHERE attrelid=object_oid AND attnum>0 AND NOT attisdropped
               AND (attgenerated<>'' OR attidentity<>'')) THEN
   RAISE EXCEPTION 'KM1 relation behaviour requires review';
  END IF;
  SELECT array_agg(attname::text||':'||format_type(atttypid,atttypmod)||':'||attnotnull::text ORDER BY attnum)
   INTO observed FROM pg_attribute WHERE attrelid=object_oid AND attnum>0 AND NOT attisdropped;
  CASE object_name
   WHEN 'fix1_evidence.batches' THEN
    wanted := ARRAY['id:bigint:true','delivery_date:date:true','raw_sha256:text:true',
     'reference_sha256:text:true','parser_version:text:true','source_url:text:true',
     'retrieved_at:timestamp with time zone:true','raw_html:bytea:true'];
    wanted_key := ARRAY[1]::smallint[];
   WHEN 'fix1_evidence.prices' THEN
    wanted := ARRAY['delivery_date:date:true','period_start_utc:timestamp with time zone:true',
                    'price:numeric:true','batch_id:bigint:true'];
    wanted_key := ARRAY[1,2]::smallint[];
   WHEN 'fix1_evidence.quarantine' THEN
    wanted := ARRAY['batch_id:bigint:true','reason:text:true','created_at:timestamp with time zone:true'];
    wanted_key := ARRAY[1]::smallint[];
   ELSE
    wanted := ARRAY['delivery_date:date:true','hour:smallint:true','price_pln_mwh:numeric(12,4):true',
     'source_url:text:true','first_seen_at_utc:timestamp with time zone:true',
     'retrieved_at_utc:timestamp with time zone:true','raw_hash:text:false'];
    wanted_key := ARRAY[1,2]::smallint[];
  END CASE;
  IF observed IS DISTINCT FROM wanted OR NOT EXISTS(
   SELECT 1 FROM pg_constraint WHERE conrelid=object_oid AND contype='p'
    AND conkey=wanted_key AND convalidated AND NOT condeferrable) THEN
   RAISE EXCEPTION 'KM1 column/primary-key contract differs; no migration is attempted';
  END IF;
  IF object_name<>'actual.tge_fix1' AND
     (SELECT relowner FROM pg_class WHERE oid=object_oid) <>
     (SELECT oid FROM pg_roles WHERE rolname='{owner}') THEN
   RAISE EXCEPTION 'KM1 evidence table ownership differs';
  END IF;
 END LOOP;
 IF NOT EXISTS(SELECT 1 FROM pg_constraint WHERE conrelid='fix1_evidence.batches'::regclass
                AND contype='u' AND conkey=ARRAY[2,3,4,5]::smallint[] AND convalidated AND NOT condeferrable)
 OR NOT EXISTS(SELECT 1 FROM pg_constraint WHERE conrelid='fix1_evidence.prices'::regclass
                AND contype='f' AND conkey=ARRAY[4]::smallint[]
                AND confrelid='fix1_evidence.batches'::regclass AND confkey=ARRAY[1]::smallint[]
                AND confdeltype='a' AND confupdtype='a' AND convalidated AND NOT condeferrable)
 OR NOT EXISTS(SELECT 1 FROM pg_constraint WHERE conrelid='fix1_evidence.quarantine'::regclass
                AND contype='f' AND conkey=ARRAY[1]::smallint[]
                AND confrelid='fix1_evidence.batches'::regclass AND confkey=ARRAY[1]::smallint[]
                AND confdeltype='a' AND confupdtype='a' AND convalidated AND NOT condeferrable) THEN
  RAISE EXCEPTION 'KM1 evidence identity/foreign-key contract differs';
 END IF;
 IF pg_get_serial_sequence('fix1_evidence.batches','id') IS DISTINCT FROM 'fix1_evidence.batches_id_seq'
 OR (SELECT relowner FROM pg_class WHERE oid='fix1_evidence.batches_id_seq'::regclass) <>
    (SELECT oid FROM pg_roles WHERE rolname='{owner}')
 OR (SELECT pg_get_expr(adbin,adrelid) FROM pg_attrdef
     WHERE adrelid='fix1_evidence.batches'::regclass AND adnum=1)
    IS DISTINCT FROM 'nextval(''fix1_evidence.batches_id_seq''::regclass)'
 OR (SELECT pg_get_expr(adbin,adrelid) FROM pg_attrdef
     WHERE adrelid='fix1_evidence.quarantine'::regclass AND adnum=3)
    IS DISTINCT FROM 'now()' THEN
  RAISE EXCEPTION 'KM1 sequence/default contract differs';
 END IF;
END;
$km1_schema$;
GRANT CONNECT ON DATABASE "{database}" TO {writer};
GRANT USAGE ON SCHEMA fix1_evidence,actual TO {writer};
GRANT SELECT,INSERT ON fix1_evidence.batches,fix1_evidence.prices,
                       fix1_evidence.quarantine,actual.tge_fix1 TO {writer};
GRANT USAGE,SELECT ON SEQUENCE fix1_evidence.batches_id_seq TO {writer};
DO $km1_permissions$
DECLARE object_name text;
BEGIN
 FOREACH object_name IN ARRAY ARRAY['fix1_evidence.batches','fix1_evidence.prices',
                                    'fix1_evidence.quarantine','actual.tge_fix1'] LOOP
  IF NOT has_table_privilege('{writer}',object_name,'SELECT')
     OR NOT has_table_privilege('{writer}',object_name,'INSERT')
     OR has_table_privilege('{writer}',object_name,'UPDATE,DELETE,TRUNCATE,TRIGGER')
     OR has_any_column_privilege('{writer}',object_name,'UPDATE')
     OR pg_has_role('{writer}',(SELECT relowner FROM pg_class WHERE oid=object_name::regclass),'MEMBER') THEN
   RAISE EXCEPTION 'KM1 effective privileges are not append-only';
  END IF;
 END LOOP;
 IF has_database_privilege('{writer}',current_database(),'CREATE')
    OR has_schema_privilege('{writer}','actual','CREATE')
    OR has_schema_privilege('{writer}','fix1_evidence','CREATE')
    OR has_sequence_privilege('{writer}','fix1_evidence.batches_id_seq','UPDATE') THEN
  RAISE EXCEPTION 'KM1 database/schema/sequence privileges are excessive';
 END IF;
END;
$km1_permissions$;
COMMIT;
"""


def schema_preflight_sql(owner):
    """Catalog-only fragment shared by preparation and isolated runtime checks."""
    if not isinstance(owner, str) or ROLE.fullmatch(owner) is None:
        raise ValueError("Safe km1_ owner role required")
    start = TEMPLATE.index("DO $km1_schema$")
    end = TEMPLATE.index("$km1_schema$;", start) + len("$km1_schema$;")
    return TEMPLATE[start:end].format(owner=owner)


def render_plan(database, *, writer="km1_collector_writer", owner="km1_archive_owner"):
    if not isinstance(database, str) or DATABASE.fullmatch(database) is None:
        raise ValueError("Explicit safe database name required")
    if (not isinstance(writer, str) or not isinstance(owner, str)
            or ROLE.fullmatch(writer) is None or ROLE.fullmatch(owner) is None or writer == owner):
        raise ValueError("Distinct km1_ role names required")
    return TEMPLATE.format(database=database, writer=writer, owner=owner).lstrip()


def write_plan(output, text):
    output = Path(output)
    temporary = None
    try:
        with NamedTemporaryFile(prefix=".km1-plan-", dir=output.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(text.encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, output)  # Exclusive publication, including existing symlink refusal.
        temporary.unlink()
        temporary = None
        descriptor = os.open(output.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return sha256(text.encode("utf-8")).hexdigest()


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--database", required=True, help="Exact intended database, not a DSN")
    cli.add_argument("--writer-role", default="km1_collector_writer")
    cli.add_argument("--owner-role", default="km1_archive_owner")
    cli.add_argument("--output", required=True, type=Path)
    args = cli.parse_args(argv)
    try:
        text = render_plan(args.database, writer=args.writer_role, owner=args.owner_role)
        digest = write_plan(args.output, text)
    except Exception as exc:
        print(json.dumps(dict(event="km1_bootstrap_plan", status="FAILED", error_type=type(exc).__name__)))
        return 1
    print(json.dumps(dict(event="km1_bootstrap_plan", status="REVIEW_ONLY", output=str(args.output),
                          sha256=digest, database_executed=False, production_ready=False), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

