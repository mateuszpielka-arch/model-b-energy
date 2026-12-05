"""Validate captured TGE sessions before explicit writes to isolated test DB.

Default is dry-run; no network, DATABASE_URL, production writes, or scheduling.
"""
from collections import Counter
from contextlib import nullcontext
from datetime import date, datetime, timedelta, timezone
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
from time import sleep
from urllib.parse import urlsplit
from zlib import error as ZlibError
from shadow_archive_batch import (
    MAX_REFERENCE_BYTES, prepare_batch, read_reference_csv, validate_source_url,
)
from shadow_asof import cutoff_for_day
from shadow_scoring import _utc, expected_periods

MAX_HTML_BYTES = 8 * 1024 * 1024
MAX_MANIFEST_BYTES = 1024 * 1024


def _unique_manifest_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'Duplicate manifest field: {key}')
        result[key] = value
    return result


def _inside(root, filename):
    path=(root/filename).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError('Evidence file must exist inside manifest directory')
    return path


def _read_raw_evidence(path, entry):
    if path.suffix != '.gz':
        with path.open('rb') as stream:
            raw = stream.read(MAX_HTML_BYTES + 1)
        if len(raw) > MAX_HTML_BYTES:
            raise ValueError('HTML evidence exceeds 8 MiB')
        if 'bytes' in entry and (type(entry['bytes']) is not int or entry['bytes'] != len(raw)):
            raise ValueError('HTML evidence byte count mismatch')
        return raw
    size = entry.get('bytes')
    if type(size) is not int or not 0 < size <= MAX_HTML_BYTES:
        raise ValueError('Compressed HTML evidence requires a byte count up to 8 MiB')
    try:
        with gzip.open(path, 'rb') as stream:
            raw = stream.read(size + 1)
    except (OSError, EOFError, ZlibError) as exc:
        raise ValueError('Invalid gzip HTML evidence') from exc
    if len(raw) != size:
        raise ValueError('Uncompressed HTML evidence byte count mismatch')
    return raw


def load_batches(manifest_path):
    path = Path(manifest_path)
    with path.open('rb') as stream:
        content = stream.read(MAX_MANIFEST_BYTES + 1)
    if len(content) > MAX_MANIFEST_BYTES:
        raise ValueError('Fix1 capture manifest exceeds 1 MiB')
    manifest = json.loads(content.decode('utf-8'), object_pairs_hook=_unique_manifest_object)
    if not isinstance(manifest, dict) or manifest.get('errors') != []:
        raise ValueError('Incomplete capture manifest: expected an explicit empty errors array')
    entries = manifest.get('entries')
    if not isinstance(entries, list) or not entries or not all(isinstance(entry, dict) for entry in entries):
        raise ValueError('Incomplete capture manifest: expected a nonempty array of evidence objects')
    root = path.parent
    batches=[];dates=set()
    for e in entries:
        day = e.get('delivery_date')
        try:
            delivery = date.fromisoformat(day)
        except (TypeError, ValueError) as exc:
            raise ValueError('Manifest delivery date must use YYYY-MM-DD') from exc
        if day != delivery.isoformat() or delivery in (date.min, date.max):
            raise ValueError('Manifest delivery date must use YYYY-MM-DD within supported day boundaries')
        period_basis = e.get('period_basis')
        if period_basis == 'TGE_LABEL_ONLY':
            raise ValueError(f'TGE label-only evidence has no verified UTC mapping for {day}')
        if 'period_basis' in e and period_basis != 'EXPLICIT_UTC':
            raise ValueError(f'Unsupported Fix1 manifest period basis for {day}')
        session = (delivery - timedelta(days=1)).isoformat()
        if e.get('session_date') != session:
            raise ValueError(f'TGE session date must be {session} for delivery {day}')
        source_url = e.get('url')
        if not isinstance(source_url, str) or not urlsplit(source_url).query:
            raise ValueError(f'Historical TGE session URL required for delivery {day}')
        validate_source_url(source_url, day)
        if day in dates: raise ValueError('Duplicate delivery date in manifest')
        dates.add(day)
        http_status = e.get('http_status')
        if type(http_status) is not int or http_status != 200:
            raise ValueError(f'Unsuccessful source HTTP status: expected integer 200 for {day}')
        try:
            stamp = e.get('retrieved_at_utc')
            # Do not let fromisoformat truncate actual availability or infer seconds.
            if (not isinstance(stamp, str) or not re.fullmatch(
                    r'\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}'
                    r'(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})', stamp)):
                raise ValueError('Full aware timestamp with at most six fractional digits required')
            retrieved_at = _utc(datetime.fromisoformat(stamp))
        except (TypeError, ValueError) as exc:
            raise ValueError(f'Manifest requires an aware Fix1 retrieval timestamp for {day}') from exc
        if 'retrieval_started_at_utc' in e:
            stamp = e['retrieval_started_at_utc']
            try:
                if (not isinstance(stamp, str) or not re.fullmatch(
                        r'\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}'
                        r'(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})', stamp)):
                    raise ValueError('Full aware timestamp with at most six fractional digits required')
                retrieval_started = _utc(datetime.fromisoformat(stamp))
            except (TypeError, ValueError) as exc:
                raise ValueError(f'Manifest requires an aware Fix1 retrieval start timestamp for {day}') from exc
            if retrieval_started > retrieved_at:
                raise ValueError(f'Fix1 retrieval started after completion for {day}')
        if retrieved_at <= cutoff_for_day(delivery):
            raise ValueError(f'Fix1 retrieval must be after D-1 09:50 Europe/Warsaw for {day}')
        period_count = len(expected_periods(delivery))
        if period_count != 24:
            raise ValueError(f'Fix1 manifest archive supports only 24-hour delivery days: {day} has {period_count}')
        hours = e.get('hours')
        if type(hours) is not int or hours != 24:
            raise ValueError(f'Manifest hour count must be integer 24 for delivery {day}')
        for field in ('raw_sha256', 'reference_sha256'):
            digest = e.get(field)
            if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
                raise ValueError(f'Manifest requires lowercase SHA-256 in {field} for {day}')
        for field in ('raw_file', 'reference_file'):
            filename = e.get(field)
            if not isinstance(filename, str) or not filename.strip() or '\0' in filename:
                raise ValueError(f'Manifest requires a valid {field} filename for {day}')
        raw_path = _inside(root, e['raw_file'])
        reference_path = _inside(root, e['reference_file'])
        raw = _read_raw_evidence(raw_path, e)
        with reference_path.open('rb') as stream:
            reference = stream.read(MAX_REFERENCE_BYTES + 1)
        if len(reference) > MAX_REFERENCE_BYTES:
            raise ValueError('Fix1 reference CSV exceeds 64 KiB')
        if sha256(raw).hexdigest()!=e['raw_sha256'] or sha256(reference).hexdigest()!=e['reference_sha256']:
            raise ValueError('Evidence hash mismatch')
        batch=prepare_batch(raw=raw,day=day,source_url=source_url,
            retrieved_at=retrieved_at,
            reference_rows=read_reference_csv(reference, day, require_utc=period_basis == 'EXPLICIT_UTC'),
            reference_sha256=e['reference_sha256'])
        batches.append((batch,raw))
    return tuple(sorted(batches,key=lambda b:b[0].delivery_date))


def ingest_manifest(manifest_path, *, conn=None, retry_lock=False, retry_observer=None, legacy_projection=False, legacy_contract_test=False):
    """Validate all evidence, then ingest; optionally observe bounded lock retries.

    The observer receives only the upcoming delay, after the failed transaction
    has rolled back. It receives no driver exception, connection or credentials.
    Exhausting the final attempt propagates the original database error.
    """
    if type(legacy_contract_test) is not bool or (legacy_contract_test and not legacy_projection):
        raise ValueError('Contract test requires explicit legacy projection')
    if conn is not None:
        from shadow_postgres_archive import _CandidateArchiveConnection
        if type(conn) is _CandidateArchiveConnection and not (legacy_projection and legacy_contract_test):
            raise ValueError('Candidate ingest requires explicit canonical plus actual projection')
    # ALL file evidence is validated before opening any write transaction/DDL.
    if legacy_projection and conn is None:
        raise ValueError('Legacy projection requires an explicit isolated database connection')
    batches = load_batches(manifest_path)
    def perform():
        if legacy_projection:
            return _ingest_batches(batches, conn, legacy_projection=True,
                                   **(dict(legacy_contract_test=True) if legacy_contract_test else {}))
        return _ingest_batches(batches, conn)
    if not retry_lock:
        return perform()

    if conn is None:
        raise ValueError('Lock retries require an explicit isolated database connection')
    from psycopg.errors import LockNotAvailable
    from psycopg.pq import TransactionStatus
    if not conn.autocommit or conn.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError('Lock retries require an idle autocommit connection')
    for delay in (0.25, 0.5):
        try:
            return perform()
        except LockNotAvailable:
            # The failed transaction has already rolled back; retry the whole manifest.
            if retry_observer is not None:
                retry_observer(delay)
            sleep(delay)
    return perform()


def _ingest_batches(batches, conn, *, legacy_projection=False, legacy_contract_test=False):
    if conn is not None:
        from shadow_postgres_archive import _archive_schema, _guard, _has_delivery_quarantine, archive_batch, initialize
        _guard(conn)
        schema = _archive_schema(conn)
    if legacy_projection:
        if conn is None:
            raise ValueError('Legacy projection requires an explicit isolated database connection')
        from shadow_km1_legacy_projection import project_accepted_day, require_legacy_test_writer
        target_options = dict(contract_test=True) if legacy_contract_test else {}
        require_legacy_test_writer(conn, **target_options)
    report=[]
    # Batches are sorted by delivery date, so overlapping imports acquire day
    # locks in the same order and retain them until the manifest commits.
    with (nullcontext() if conn is None else conn.transaction()):
        if conn is not None:
            initialize(conn)
        for batch,raw in batches:
            status = 'VALIDATED_DRY_RUN' if conn is None else archive_batch(conn, batch, raw)
            canonical_inserted = len(batch.rows) if status == 'INSERT' else 0
            projected = None
            if legacy_projection:
                projected = (dict(status='NOT_PROJECTED_QUARANTINE', inserted_periods=0)
                             if status == 'QUARANTINE' else project_accepted_day(conn, batch.delivery_date, **target_options))
                if projected['status'] == 'QUARANTINE':
                    status = 'QUARANTINE'
            blocked = None
            accepted_capture = None
            if conn is not None:
                # A replay can match accepted prices even after a different capture was quarantined.
                blocked = status == 'QUARANTINE' or (
                    status == 'REPLAY' and _has_delivery_quarantine(conn, batch.delivery_date)
                )
                if not blocked:
                    accepted_hash, accepted_at = conn.execute(f'''
                        SELECT source.raw_sha256, source.retrieved_at AT TIME ZONE 'UTC'
                        FROM {schema}.prices AS price
                        JOIN {schema}.batches AS source ON source.id = price.batch_id
                        WHERE price.delivery_date = %s AND price.period_start_utc = %s
                    ''', (batch.delivery_date, batch.rows[0][0])).fetchone()
                    accepted_capture = {
                        'raw_sha256': accepted_hash,
                        'retrieved_at_utc': accepted_at.replace(tzinfo=timezone.utc).isoformat(),
                    }
            report.append(dict(day=batch.delivery_date.isoformat(),periods=len(batch.rows),status=status,
                               raw_sha256=batch.raw_sha256,source_url=batch.source_url,
                               scoring_blocked_by_quarantine=blocked,accepted_capture=accepted_capture))
            if legacy_projection:
                report[-1].update(canonical_inserted_periods=canonical_inserted,
                                  legacy_projection_status=projected['status'],
                                  legacy_inserted_periods=projected['inserted_periods'])
    result = dict(
        dry_run=conn is None,
        days=len(report),
        periods=sum(row['periods'] for row in report),
        days_by_status=dict(sorted(Counter(row['status'] for row in report).items())),
        inserted_periods=sum(row['periods'] for row in report if row['status'] == 'INSERT'),
        results=report,
    )
    if conn is not None and schema == 'fix1_evidence':
        result['canonical_schema'] = schema
    if legacy_projection:
        result.update(legacy_projection_enabled=True,
                      legacy_target=('actual.tge_fix1' if legacy_contract_test else 'km1_legacy_test.tge_fix1'),
                      canonical_inserted_periods=sum(row['canonical_inserted_periods'] for row in report),
                      legacy_inserted_periods=sum(row['legacy_inserted_periods'] for row in report))
        result['inserted_periods'] = result['canonical_inserted_periods']
    return result


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('manifest');p.add_argument('--write',action='store_true');p.add_argument('--dsn')
    p.add_argument('--retry-lock', action='store_true', help='Retry the complete test write on PostgreSQL lock timeout')
    args=p.parse_args()
    if args.retry_lock and not args.write:
        p.error('--retry-lock requires --write')
    if args.write:
        if not args.dsn:p.error('--write requires explicit isolated-test --dsn')
        from shadow_postgres_archive import connect_test_database
        with connect_test_database(args.dsn) as conn:
            out = ingest_manifest(args.manifest, conn=conn, retry_lock=args.retry_lock)
    else:
        if args.dsn:p.error('--dsn without --write is rejected; dry-run needs no DB')
        out=ingest_manifest(args.manifest)
    print(json.dumps(out,indent=2))

