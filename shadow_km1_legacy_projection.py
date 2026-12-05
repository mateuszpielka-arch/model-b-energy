"""Append-only actual-column projection for guarded tests or verified candidates."""
from datetime import date, timezone
from decimal import Context, Decimal

from shadow_archive_batch import ArchiveBatch, revalidate_batch
from shadow_postgres_archive import (
    _archive_schema, _guard, _has_delivery_quarantine, _lock_delivery_day, archive_batch,
    require_append_only_writer, _CandidateArchiveConnection,
)
from shadow_scoring import expected_periods

RELATION = 'km1_legacy_test.tge_fix1'
CONTRACT_RELATION = 'actual.tge_fix1'
DDL = '''
CREATE SCHEMA IF NOT EXISTS km1_legacy_test;
CREATE TABLE IF NOT EXISTS km1_legacy_test.tge_fix1(
 delivery_date DATE NOT NULL,
 hour SMALLINT NOT NULL CHECK(hour BETWEEN 1 AND 24),
 price_pln_mwh NUMERIC(12,4) NOT NULL,
 source_url TEXT NOT NULL,
 first_seen_at_utc TIMESTAMPTZ NOT NULL,
 retrieved_at_utc TIMESTAMPTZ NOT NULL,
 raw_hash TEXT,
 PRIMARY KEY(delivery_date,hour)
);
'''


def _relation(conn, contract_test):
    # Raw/test targets stay loopback-only; candidates must use the exact actual contract.
    _guard(conn)
    if type(contract_test) is not bool:
        raise ValueError('Contract mode requires an explicit boolean')
    if type(conn) is _CandidateArchiveConnection and not contract_test:
        raise ValueError('Candidate sessions require the explicit actual contract')
    return CONTRACT_RELATION if contract_test else RELATION


def _validate_target_schema(conn, *, contract_test=False):
    """Recognize the provisioned legacy clone; never normalize an unknown table."""
    target = _relation(conn, contract_test)
    relation = conn.execute('''
        SELECT relkind::text,relrowsecurity,relforcerowsecurity,relhasrules
        FROM pg_class WHERE oid=%s::regclass
    ''', (target,)).fetchone()
    if relation != ('r', False, False, False):
        raise ValueError('Legacy target must be an ordinary table without RLS or rules')
    columns = conn.execute('''
        SELECT attname,format_type(atttypid,atttypmod),attnotnull,attgenerated::text,attidentity::text
        FROM pg_attribute WHERE attrelid=%s::regclass AND attnum>0 AND NOT attisdropped ORDER BY attnum
    ''', (target,)).fetchall()
    expected = [
        ('delivery_date', 'date', True, '', ''),
        ('hour', 'smallint', True, '', ''),
        ('price_pln_mwh', 'numeric(12,4)', True, '', ''),
        ('source_url', 'text', True, '', ''),
        ('first_seen_at_utc', 'timestamp with time zone', True, '', ''),
        ('retrieved_at_utc', 'timestamp with time zone', True, '', ''),
        ('raw_hash', 'text', False, '', ''),
    ]
    if columns != expected:
        raise ValueError('Legacy target column schema differs from the reviewed definition')
    primary = conn.execute('''
        SELECT EXISTS(SELECT 1 FROM pg_constraint WHERE conrelid=%s::regclass
                      AND contype='p' AND conkey=ARRAY[1,2]::smallint[]
                      AND convalidated AND NOT condeferrable)
    ''', (target,)).fetchone()[0]
    if not primary:
        raise ValueError('Legacy target requires immediate delivery_date/hour primary key')
    triggers = conn.execute('''
        SELECT EXISTS(SELECT 1 FROM pg_trigger WHERE tgrelid=%s::regclass
                      AND NOT tgisinternal AND tgenabled <> 'D')
    ''', (target,)).fetchone()[0]
    if triggers:
        raise ValueError('Legacy target must not have enabled user triggers')


def initialize_legacy_test(conn, *, contract_test=False):
    """Administrator-only provisioning inside the guarded disposable database."""
    if type(conn) is _CandidateArchiveConnection:
        raise ValueError('Candidate targets must be provisioned separately')
    _relation(conn, contract_test)
    options = dict(contract_test=True) if contract_test else {}
    with conn.transaction():
        conn.execute(DDL.replace('km1_legacy_test', 'actual') if contract_test else DDL)
        _validate_target_schema(conn, **options)


def require_legacy_test_writer(conn, *, contract_test=False):
    target = _relation(conn, contract_test)
    options = dict(contract_test=True) if contract_test else {}
    require_append_only_writer(conn)
    if conn.execute('SELECT to_regclass(%s)', (target,)).fetchone()[0] is None:
        raise ValueError('Provision the legacy test table separately')
    _validate_target_schema(conn, **options)
    allowed, forbidden = conn.execute('''
        SELECT has_table_privilege(current_user, %s, 'SELECT')
               AND has_table_privilege(current_user, %s, 'INSERT'),
               has_table_privilege(current_user, %s, 'UPDATE,DELETE,TRUNCATE,TRIGGER')
               OR has_any_column_privilege(current_user, %s, 'UPDATE')
               OR pg_has_role(current_user,
                   (SELECT relowner FROM pg_class WHERE oid = %s::regclass), 'MEMBER')
    ''', (target,) * 5).fetchone()
    if not allowed or forbidden:
        raise ValueError('Legacy test writer requires append-only non-owner privileges')
    if conn.execute("SELECT has_schema_privilege(current_user, %s, 'CREATE')", (target.split('.')[0],)).fetchone()[0]:
        raise ValueError('Legacy test writer must not create objects')


def project_accepted_day(conn, day, *, contract_test=False):
    """Copy one validated accepted day to the isolated legacy-shaped table.

    The canonical raw batch remains the authority. Matching projection rows are
    replayed; a differing/partial projection is retained and marks the source
    day quarantined. No existing price or metadata row is updated or deleted.
    """
    if type(day) is not date or len(expected_periods(day)) != 24:
        raise ValueError('Legacy compatibility requires a standard 24h date')
    target = _relation(conn, contract_test)
    schema = _archive_schema(conn)
    options = dict(contract_test=True) if contract_test else {}
    require_legacy_test_writer(conn, **options)
    with conn.transaction():
        _lock_delivery_day(conn, day)
        if _has_delivery_quarantine(conn, day):
            return dict(status='QUARANTINE', inserted_periods=0)
        # INSERT privileges permit ROW EXCLUSIVE; retain schema stability through commit.
        conn.execute(f'LOCK TABLE {target} IN ROW EXCLUSIVE MODE')
        _validate_target_schema(conn, **options)
        rows = conn.execute(f'''
            SELECT period_start_utc AT TIME ZONE 'UTC', price, batch_id
            FROM {schema}.prices WHERE delivery_date=%s ORDER BY period_start_utc
        ''', (day,)).fetchall()
        if len(rows) != 24 or len({row[2] for row in rows}) != 1:
            raise ValueError('Complete single-batch accepted source required')
        batch_id = rows[0][2]
        source = conn.execute(f'''
            SELECT delivery_date,raw_sha256,reference_sha256,retrieved_at AT TIME ZONE 'UTC',
                   source_url,parser_version,raw_html
            FROM {schema}.batches WHERE id=%s
        ''', (batch_id,)).fetchone()
        if source is None or source[0] != day:
            raise ValueError('Accepted source date mismatch')
        source_day, raw_hash, reference_hash, retrieved, url, version, raw = source
        batch = ArchiveBatch(
            source_day, raw_hash, reference_hash, retrieved.replace(tzinfo=timezone.utc),
            tuple((period.replace(tzinfo=timezone.utc), price) for period, price, _ in rows),
            source_url=url, parser_version=version,
        )
        batch = revalidate_batch(batch, bytes(raw))
        for _, price in batch.rows:
            if (price.copy_abs() > Decimal('99999999.9999') or
                    price.quantize(Decimal('0.0001'), context=Context(prec=32)) != price):
                raise ValueError('Accepted price cannot be represented exactly as NUMERIC(12,4)')
        status = archive_batch(conn, batch, bytes(raw))
        if status == 'QUARANTINE':
            return dict(status=status, inserted_periods=0)
        if status != 'REPLAY':
            raise ValueError('Projection requires an already accepted source')
        expected = [
            (day, hour, price, batch.source_url, batch.retrieved_at, batch.retrieved_at, batch.raw_sha256)
            for hour, (_, price) in enumerate(batch.rows, 1)
        ]
        existing = conn.execute(f'''
            SELECT delivery_date,hour,price_pln_mwh,source_url,first_seen_at_utc,retrieved_at_utc,raw_hash
            FROM {target} WHERE delivery_date=%s ORDER BY hour
        ''', (day,)).fetchall()
        if not existing:
            with conn.cursor() as cursor:
                # At most 24 rows, one enclosing transaction. Synchronous execute
                # avoids implicit pipeline cleanup warnings before sanitized JSON.
                for row in expected:
                    cursor.execute(f'INSERT INTO {target} VALUES(%s,%s,%s,%s,%s,%s,%s)', row)
            return dict(status='INSERT', inserted_periods=24)
        if existing == expected:
            return dict(status='REPLAY', inserted_periods=0)
        conn.execute(f'''
            INSERT INTO {schema}.quarantine(batch_id,reason)
            VALUES(%s,'LEGACY_COMPATIBILITY_CONFLICT') ON CONFLICT DO NOTHING
        ''', (batch_id,))
        return dict(status='QUARANTINE', inserted_periods=0)

