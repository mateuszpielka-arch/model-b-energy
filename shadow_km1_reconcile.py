"""KM1 price-only reconciliation against verified TGE evidence; never writes DB."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

from shadow_history_audit import audit_rows
from shadow_history_bundle import compare_fix1_reference
from shadow_ingest_manifest import load_batches
from shadow_readonly_audit import connect_readonly, table_columns

MAX_REFERENCE_DAYS = 31


def load_reference(manifest):
    batches = load_batches(manifest)
    if not 1 <= len(batches) <= MAX_REFERENCE_DAYS:
        raise ValueError('Reconciliation requires 1..31 verified delivery days')
    rows = []
    evidence = []
    for batch, _ in batches:
        if len(batch.rows) != 24:
            raise ValueError('Legacy hour reconciliation requires standard 24h reference days')
        for hour, (period, price) in enumerate(batch.rows, 1):
            rows.append(dict(delivery_date=batch.delivery_date.isoformat(), hour=hour,
                             period_start_utc=period.isoformat(), fix1=str(price)))
        evidence.append(dict(
            delivery_date=batch.delivery_date.isoformat(), raw_sha256=batch.raw_sha256,
            reference_sha256=batch.reference_sha256, source_url=batch.source_url,
            reference_retrieved_at_utc=batch.retrieved_at.astimezone(timezone.utc).isoformat(),
        ))
    return rows, evidence


def _compare(conn, references, evidence):
    from psycopg.pq import TransactionStatus
    if not conn.autocommit or conn.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError('Dedicated idle autocommit read-only connection required')
    days = sorted({row['delivery_date'] for row in references})
    from datetime import date
    parameters = [date.fromisoformat(day) for day in days]
    history = []
    with conn.transaction():
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        conn.execute("SET LOCAL TIME ZONE 'UTC'")
        conn.execute("SET LOCAL statement_timeout = '30000ms'")
        if conn.execute('SHOW transaction_read_only').fetchone()[0] != 'on':
            raise ValueError('Database did not enforce READ ONLY')
        present = conn.execute("SELECT to_regclass('actual.tge_fix1') IS NOT NULL").fetchone()[0]
        if present:
            columns = table_columns(conn, 'actual.tge_fix1')
            if not {'delivery_date', 'hour', 'price_pln_mwh'} <= columns.keys():
                raise ValueError('Expected legacy actual.tge_fix1 date/hour/price columns')
            if {'period_start_utc', 'delivery_start_utc'} & columns.keys():
                raise ValueError('UTC archive schema requires the broader UTC-aware audit')
            # Reject excessive/corrupt cardinality rather than silently truncating it.
            maximum_rows = len(days) * 25
            rows = conn.execute(
                'SELECT delivery_date,hour,price_pln_mwh FROM actual.tge_fix1 '
                'WHERE delivery_date = ANY(%s::date[]) ORDER BY delivery_date,hour LIMIT %s',
                (parameters, maximum_rows + 1),
            ).fetchall()
            if len(rows) > maximum_rows:
                raise ValueError('Archive cardinality exceeds bounded legacy reconciliation')
            history = [dict(delivery_date=day.isoformat(), hour=hour, fix1=price)
                       for day, hour, price in rows]
        return _compare_history(history, references, evidence, present=present, transaction_read_only=True)


def _compare_history(history, references, evidence, *, present, transaction_read_only):
    days = sorted({row['delivery_date'] for row in references})
    inventory = audit_rows(history)
    comparison = compare_fix1_reference(
        history, inventory, references, history_range=(days[0], days[-1]),
    )
    # This command reads exactly the reference dates, not the full archive range.
    comparison.pop('missing_or_invalid_within_history_range_days')
    comparison.pop('outside_history_range_days')
    matches = (present and comparison['matched_days'] == len(days)
               and comparison['different_periods'] == 0
               and not comparison['missing_or_invalid_history_days'])
    return dict(
        event='km1_archive_reconciliation', status='MATCH' if matches else 'DIFFERENCES_FOUND',
        generated_at_utc=datetime.now(timezone.utc).isoformat(),
        transaction_read_only=transaction_read_only, archive_written=False, model_admission_performed=False,
        scope='verified_reference_dates_only', table='actual.tge_fix1', table_present=present,
        reference_days=len(days), reference_periods=len(references),
        reference_evidence=evidence, archive_rows=len(history),
        archive_days=inventory['days'], comparison=comparison,
    )


def reconcile_manifest(conn, manifest):
    references, evidence = load_reference(manifest)
    return _compare(conn, references, evidence)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--manifest', required=True, type=Path)
    source = cli.add_mutually_exclusive_group(required=True)
    source.add_argument('--archive-export', type=Path, help='Bounded explicit legacy price export; no DB access')
    source.add_argument('--dsn-file', type=Path,
                     help='Private file with explicitly authorized read-only DSN; no ambient fallback')
    args = cli.parse_args(argv)
    phase = 'reference_validation'
    try:
        # Validate all original HTML/CSV hashes and prices before even reading credentials.
        references, evidence = load_reference(args.manifest)
        if args.archive_export is not None:
            phase = 'export_validation'
            from shadow_km1_price_export import read_price_export
            history, provenance = read_price_export(args.archive_export,
                                                     [e['delivery_date'] for e in evidence])
            phase = 'export_compare'
            result = _compare_history(history, references, evidence,
                                      present=provenance['table_present'], transaction_read_only=None)
            result.update(provenance)
        else:
            phase = 'read_only_connect'
            with args.dsn_file.open('r') as stream:
                content = stream.read(16385)
            if not content.strip() or len(content) > 16384:
                raise ValueError('Explicit read-only DSN file must be nonempty and bounded')
            dsn = content.strip()
            with connect_readonly(dsn) as conn:
                phase = 'read_only_compare'
                result = _compare(conn, references, evidence)
        print(json.dumps(result, sort_keys=True))
        return 0 if result['status'] == 'MATCH' else 3
    except Exception as exc:
        print(json.dumps(dict(event='km1_archive_reconciliation', status='FAILED',
                              phase=phase, error_type=type(exc).__name__)), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
