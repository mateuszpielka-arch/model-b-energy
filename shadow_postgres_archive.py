"""Append-only archive adapters. Never reads DATABASE_URL.

Raw/test connections remain restricted to dedicated loopback test databases.
An explicit candidate session requires verified transport and exact binding;
it is not selected by the scheduler's default/test modes.
"""
from datetime import timezone
from hashlib import sha256
import re

from shadow_archive_batch import classify_existing, revalidate_batch, validate_source_url
from shadow_asof import cutoff_for_day
from tge_parser_safe import parse_complete_standard_day

LOOPBACK_ADDRESSES = ('127.0.0.1', '::1')
LOCAL_HOSTS = (*LOOPBACK_ADDRESSES, 'localhost')
# Delivery-day ordinals start at one.
_SCHEMA_INIT_LOCK_KEY = 0
_CANDIDATE_HANDOFF = object()

DDL = '''
CREATE SCHEMA IF NOT EXISTS fix1_shadow_test;
CREATE TABLE IF NOT EXISTS fix1_shadow_test.batches (
 id BIGSERIAL PRIMARY KEY, delivery_date DATE NOT NULL,
 raw_sha256 TEXT NOT NULL, reference_sha256 TEXT NOT NULL,
 parser_version TEXT NOT NULL, source_url TEXT NOT NULL,
 retrieved_at TIMESTAMPTZ NOT NULL, raw_html BYTEA NOT NULL,
 UNIQUE(delivery_date, raw_sha256, reference_sha256, parser_version)
);
CREATE TABLE IF NOT EXISTS fix1_shadow_test.prices (
 delivery_date DATE NOT NULL, period_start_utc TIMESTAMPTZ NOT NULL,
 price NUMERIC NOT NULL, batch_id BIGINT NOT NULL REFERENCES fix1_shadow_test.batches(id),
 PRIMARY KEY(delivery_date, period_start_utc)
);
CREATE TABLE IF NOT EXISTS fix1_shadow_test.quarantine (
 batch_id BIGINT PRIMARY KEY REFERENCES fix1_shadow_test.batches(id),
 reason TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
'''


def connect_test_database(dsn):
    """Connect only to a loopback address in the dedicated test database."""
    import psycopg
    from psycopg.conninfo import conninfo_to_dict
    info = conninfo_to_dict(dsn)
    host = info.get('host')
    address = info.get('hostaddr') or ('127.0.0.1' if host == 'localhost' else host)
    if (not info.get('dbname','').startswith('fix1_shadow_test') or
            host not in LOCAL_HOSTS or address not in LOOPBACK_ADDRESSES):
        raise ValueError('Explicit local fix1_shadow_test database required')
    # An explicit address prevents PGHOSTADDR or name resolution rerouting the connection.
    return psycopg.connect(dsn, hostaddr=address, autocommit=True)


def _guard(conn):
    if type(conn) is _CandidateArchiveConnection:
        conn._assert_bound_session()
        return
    if (not conn.info.dbname.startswith('fix1_shadow_test') or
            conn.info.host not in LOCAL_HOSTS or conn.info.hostaddr not in LOOPBACK_ADDRESSES):
        raise ValueError('Only isolated local test database allowed')
    if not conn.autocommit:
        raise ValueError('Dedicated autocommit connection required for transaction ownership')


class _CandidateArchiveConnection:
    """Factory handoff, not an arbitrary-connection or namespace escape hatch."""
    __slots__ = ("_connection", "_identity")

    def __init__(self, connection, contract, handoff):
        if handoff is not _CANDIDATE_HANDOFF:
            raise ValueError("Verified transport factory handoff required")
        self._connection = connection
        self._identity = (contract.database, contract.user, contract.host, contract.hostaddr, contract.port)
        self._assert_bound_session()
        if connection.info.transaction_status != 0:
            raise ValueError("Candidate archive binding requires an idle connection")
        connection.execute("SET SESSION search_path=pg_catalog,pg_temp")

    def _assert_bound_session(self):
        raw = self._connection
        if (raw.closed or not raw.autocommit or not raw.pgconn.ssl_in_use
                or (raw.info.dbname, raw.info.user, raw.info.host, raw.info.hostaddr, raw.info.port) != self._identity):
            raise ValueError("Candidate archive session no longer matches verified transport identity")

    def __getattr__(self, name):
        return getattr(self._connection, name)

    def __enter__(self):
        try:
            self._assert_bound_session()
            self._connection.__enter__()
            return self
        except Exception:
            self._connection.close()
            raise

    def __exit__(self, *args):
        return self._connection.__exit__(*args)


class _EvidenceContractTestConnection:
    """Fixed namespace binding; all SQL execution/transactions use the same raw session."""
    __slots__ = ("_connection",)

    def __init__(self, connection):
        _guard(connection)
        # PQTRANS_IDLE is zero. Bind before any transaction so rollback/retry
        # cannot restore a login/DSN-controlled path underneath this wrapper.
        if connection.info.transaction_status != 0:
            raise ValueError("Evidence session binding requires an idle connection")
        # Catalog privilege functions and the shared DO fragment must resolve
        # in pg_catalog even if a login or connection option sets another path.
        # Explicit pg_temp last also prevents temporary relations/types from
        # implicitly preceding catalog relations during the checks.
        connection.execute("SET SESSION search_path=pg_catalog,pg_temp")
        self._connection = connection

    def __getattr__(self, name):
        return getattr(self._connection, name)


def bind_evidence_contract_test(conn):
    if type(conn) is _CandidateArchiveConnection:
        raise ValueError("Candidate sessions must not be rebound as isolated test sessions")
    _guard(conn)
    return conn if isinstance(conn, _EvidenceContractTestConnection) else _EvidenceContractTestConnection(conn)


def _archive_schema(conn):
    _guard(conn)
    return "fix1_evidence" if (isinstance(conn, _EvidenceContractTestConnection)
                              or type(conn) is _CandidateArchiveConnection) else "fix1_shadow_test"


def _validate_prepared_evidence(conn):
    """Read-only contract checks; never run bootstrap role/DDL/grant statements."""
    from shadow_km1_bootstrap_plan import schema_preflight_sql
    row = conn.execute("""SELECT current_user, owner.rolname FROM pg_namespace AS ns
        JOIN pg_roles AS owner ON owner.oid=ns.nspowner WHERE ns.nspname='fix1_evidence'""").fetchone()
    if row is None:
        raise ValueError("Provision the evidence namespace separately")
    writer, owner = row
    if writer == owner:
        raise ValueError("Evidence writer must not own the namespace")
    roles = conn.execute("""SELECT rolname,rolcanlogin,rolsuper,rolcreatedb,rolcreaterole,
        rolreplication,rolbypassrls,rolinherit FROM pg_roles WHERE rolname=ANY(%s)""", ([writer, owner],)).fetchall()
    if len(roles) != 2 or any(any(r[2:]) or r[1] != (r[0] == writer) for r in roles):
        raise ValueError("Evidence identities differ from the restricted preparation contract")
    if conn.execute("""SELECT EXISTS(SELECT 1 FROM pg_auth_members WHERE member IN
        (SELECT oid FROM pg_roles WHERE rolname=ANY(%s)))""", ([writer, owner],)).fetchone()[0]:
        raise ValueError("Evidence identities must not inherit or assume other roles")
    conn.execute(schema_preflight_sql(owner))
    if conn.execute("""SELECT has_database_privilege(current_user,current_database(),'CREATE')
        OR has_sequence_privilege(current_user,'fix1_evidence.batches_id_seq','UPDATE')""").fetchone()[0]:
        raise ValueError("Evidence database/sequence privileges are excessive")


def require_append_only_writer(conn):
    """Fail closed before ingest if the effective identity can rewrite evidence.

    Provision the schema separately with an administrator. This verifies effective
    privileges (including PUBLIC, inherited roles and column grants), not a role name.
    The transaction and runtime adapter remain restricted to the isolated database.
    """
    _guard(conn)
    schema = _archive_schema(conn)
    if conn.execute('SELECT rolsuper OR rolcreaterole FROM pg_roles WHERE rolname = current_user').fetchone()[0]:
        raise ValueError('Append-only writer must not administer roles')
    for table in ('batches', 'prices', 'quarantine'):
        relation = schema + '.' + table
        ready = conn.execute('SELECT to_regclass(%s)', (relation,)).fetchone()[0]
        if ready is None:
            raise ValueError('Administrator must provision the isolated archive first')
        allowed, forbidden = conn.execute('''
            SELECT has_table_privilege(current_user, %s, 'SELECT')
                   AND has_table_privilege(current_user, %s, 'INSERT'),
                   has_table_privilege(current_user, %s, 'UPDATE,DELETE,TRUNCATE,TRIGGER')
                   OR has_any_column_privilege(current_user, %s, 'UPDATE')
                   OR pg_has_role(current_user, (SELECT relowner FROM pg_class WHERE oid = %s::regclass), 'MEMBER')
        ''', (relation,) * 5).fetchone()
        if not allowed or forbidden:
            raise ValueError('Archive writer requires SELECT/INSERT without mutation or ownership privileges')
    if conn.execute("SELECT has_schema_privilege(current_user, %s, 'CREATE')", (schema,)).fetchone()[0]:
        raise ValueError('Archive writer must not create archive objects')
    if schema == 'fix1_evidence':
        _validate_prepared_evidence(conn)


def _lock_delivery_day(conn, day):
    # Reads after the lock must see writes committed while waiting for it.
    isolation = conn.execute('SHOW transaction_isolation').fetchone()[0]
    if isolation != 'read committed':
        raise ValueError('Fix1 day lock requires READ COMMITTED transaction isolation')
    _lock_archive_key(conn, day.toordinal())


def _lock_archive_key(conn, key):
    # Bound waits within the test transaction, preserving a stricter caller timeout.
    conn.execute("""
        SELECT set_config('lock_timeout', '5000', true)
        FROM (SELECT setting FROM pg_settings WHERE name = 'lock_timeout' LIMIT 1) AS timeout
        WHERE setting::int = 0 OR setting::int > 5000
    """)
    conn.execute('SELECT pg_advisory_xact_lock(716101, %s)', (key,))


def _has_delivery_quarantine(conn, day):
    schema = _archive_schema(conn)
    return conn.execute(
        f"""SELECT EXISTS (
               SELECT 1
               FROM {schema}.quarantine AS quarantine
               JOIN {schema}.batches AS batch ON batch.id = quarantine.batch_id
               WHERE batch.delivery_date = %s
           )""",
        (day,),
    ).fetchone()[0]


def initialize(conn):
    _guard(conn)
    schema = _archive_schema(conn)
    with conn.transaction():
        ready = conn.execute(f'''
            SELECT to_regclass('{schema}.batches') IS NOT NULL
               AND to_regclass('{schema}.prices') IS NOT NULL
               AND to_regclass('{schema}.quarantine') IS NOT NULL
        ''').fetchone()[0]
        if schema == 'fix1_evidence':
            if not ready:
                raise ValueError('Apply the reviewed evidence preparation separately')
            require_append_only_writer(conn)
        elif not ready:
            _lock_archive_key(conn, _SCHEMA_INIT_LOCK_KEY)
            conn.execute(DDL)


def archive_batch(conn, batch, raw):
    """Atomically insert a full day, replay, or quarantine; never UPDATE prices.

    All adapter writers lock the delivery date in READ COMMITTED before
    reading existing prices.
    Unexpected external unique-key conflicts raise and roll back the whole batch.
    Quarantine retains raw HTML/reference hash for offline investigation.
    """
    _guard(conn)
    schema = _archive_schema(conn)
    batch = revalidate_batch(batch, raw)
    cutoff = cutoff_for_day(batch.delivery_date)
    with conn.transaction():
        _lock_delivery_day(conn, batch.delivery_date)
        if schema == 'fix1_evidence':
            conn.execute('LOCK TABLE fix1_evidence.batches,fix1_evidence.prices,'
                         'fix1_evidence.quarantine IN ROW EXCLUSIVE MODE')
            require_append_only_writer(conn)
        existing = conn.execute(f'''
            SELECT CASE WHEN price.period_start_utc BETWEEN %s AND %s
                        THEN price.period_start_utc AT TIME ZONE 'UTC' END,
                   price.price, price.batch_id, source.delivery_date
            FROM {schema}.prices AS price
            JOIN {schema}.batches AS source ON source.id = price.batch_id
            WHERE price.delivery_date = %s ORDER BY price.period_start_utc
        ''', (batch.rows[0][0], batch.rows[-1][0], batch.delivery_date)).fetchall()
        source_batches = {(batch_id, day) for _, _, batch_id, day in existing}
        if len(source_batches) > 1 or any(day != batch.delivery_date for _, day in source_batches):
            decision = 'QUARANTINE'
            reason = 'Existing prices do not point to one batch for the delivery day'
        elif any(period is None for period, _, _, _ in existing):
            decision = 'QUARANTINE'
            reason = 'Existing delivery period is outside the Fix1 day'
        elif any(not price.is_finite() for _, price, _, _ in existing):
            decision = 'QUARANTINE'
            reason = 'Existing delivery day has nonfinite Fix1 prices'
        else:
            existing_rows = [(period.replace(tzinfo=timezone.utc), price)
                             for period, price, _, _ in existing]
            decision = classify_existing(batch, existing_rows)
            reason = 'Existing prices differ or day is partial'
        if decision == 'REPLAY':
            if _has_delivery_quarantine(conn, batch.delivery_date):
                return 'QUARANTINE'
            (source_id, _), = source_batches
            (stored_hash, stored_raw, stored_url, stored_reference_hash,
             stored_parser_version, capture_valid) = conn.execute(
                f'''SELECT raw_sha256, raw_html, source_url, reference_sha256, parser_version,
                          retrieved_at > %s AND retrieved_at < TIMESTAMPTZ '10000-01-01 00:00:00+00'
                   FROM {schema}.batches WHERE id = %s''',
                (cutoff, source_id),
            ).fetchone()
            if not capture_valid:
                decision = 'QUARANTINE'
                reason = 'Existing price batch has invalid Fix1 retrieval time'
            elif sha256(stored_raw).hexdigest() != stored_hash:
                decision = 'QUARANTINE'
                reason = 'Existing price batch raw HTML hash mismatch'
            elif not re.fullmatch(r'[0-9a-f]{64}', stored_reference_hash):
                decision = 'QUARANTINE'
                reason = 'Existing price batch has invalid Fix1 reference SHA-256'
            elif stored_parser_version != batch.parser_version:
                decision = 'QUARANTINE'
                reason = 'Existing price batch has unsupported Fix1 parser version'
            else:
                try:
                    validate_source_url(stored_url, batch.delivery_date.isoformat())
                except ValueError:
                    decision = 'QUARANTINE'
                    reason = 'Existing price batch has invalid Fix1 source URL'
            if decision == 'REPLAY' and stored_hash != batch.raw_sha256:
                try:
                    archived_prices = parse_complete_standard_day(
                        bytes(stored_raw).decode('utf-8'), batch.delivery_date.isoformat(), exact=True,
                    )
                except ValueError:
                    decision = 'QUARANTINE'
                    reason = 'Existing price batch raw HTML cannot be parsed'
                else:
                    expected = tuple(archived_prices[hour] for hour in range(1, 25))
                    if expected != tuple(price for _, price in batch.rows):
                        decision = 'QUARANTINE'
                        reason = 'Existing price batch raw HTML disagrees with stored prices'
        if decision == 'INSERT':
            if _has_delivery_quarantine(conn, batch.delivery_date):
                decision = 'QUARANTINE'
                reason = 'Delivery day is already quarantined'
            elif conn.execute(
                f'SELECT EXISTS (SELECT 1 FROM {schema}.batches WHERE delivery_date = %s)',
                (batch.delivery_date,),
            ).fetchone()[0]:
                decision = 'QUARANTINE'
                reason = 'Archived batch exists but delivery day has no prices'
        conn.execute(f'''INSERT INTO {schema}.batches
            (delivery_date,raw_sha256,reference_sha256,parser_version,source_url,retrieved_at,raw_html)
            VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING''',
            (batch.delivery_date,batch.raw_sha256,batch.reference_sha256,batch.parser_version,
             batch.source_url,batch.retrieved_at,raw))
        bid, raw_matches, capture_valid, evidence_url, quarantined = conn.execute(f'''
            SELECT batch.id, batch.raw_html = %s,
                   batch.retrieved_at > %s AND batch.retrieved_at < TIMESTAMPTZ '10000-01-01 00:00:00+00',
                   batch.source_url, EXISTS (
                SELECT 1 FROM {schema}.quarantine AS q WHERE q.batch_id = batch.id
            )
            FROM {schema}.batches AS batch
            WHERE delivery_date=%s AND raw_sha256=%s AND reference_sha256=%s AND parser_version=%s
        ''', (raw, cutoff, *batch.identity)).fetchone()
        if quarantined:
            return 'QUARANTINE'
        if decision != 'QUARANTINE':
            if not raw_matches:
                decision = 'QUARANTINE'
                reason = 'Existing batch with this evidence identity has different raw HTML'
            elif not capture_valid:
                decision = 'QUARANTINE'
                reason = 'Existing batch with this evidence identity has invalid Fix1 retrieval time'
            else:
                try:
                    validate_source_url(evidence_url, batch.delivery_date.isoformat())
                except ValueError:
                    decision = 'QUARANTINE'
                    reason = 'Existing batch with this evidence identity has invalid Fix1 source URL'
        if decision == 'QUARANTINE':
            conn.execute(f'INSERT INTO {schema}.quarantine(batch_id,reason) VALUES (%s,%s) '
                         'ON CONFLICT DO NOTHING', (bid, reason))
        elif decision == 'INSERT':
            with conn.cursor() as cur:
                # The validated day has at most 25 periods. Keep synchronous
                # errors inside this transaction, without implicit pipeline logs.
                for period, value in batch.rows:
                    cur.execute(f'INSERT INTO {schema}.prices '
                        '(delivery_date,period_start_utc,price,batch_id) VALUES (%s,%s,%s,%s)',
                        (batch.delivery_date, period, value, bid))
    return decision

