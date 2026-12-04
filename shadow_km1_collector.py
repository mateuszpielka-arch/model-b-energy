"""One-shot KM1 acceptance entry point. Production and FROZEN are never touched."""
import argparse
from datetime import date
import json
import os
from pathlib import Path
import sys
from tempfile import mkdtemp

from shadow_ingest_manifest import ingest_manifest
from tools.capture_tge_validation import capture, write_manifest


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    source = cli.add_mutually_exclusive_group(required=True)
    source.add_argument("--capture", type=date.fromisoformat, metavar="DELIVERY_DATE")
    source.add_argument("--manifest", type=Path, help="Reuse an immutable capture without a network request")
    cli.add_argument("--evidence-root", type=Path, help="Parent for a unique capture directory")
    cli.add_argument("--write-test", action="store_true", help="Write only to explicit loopback fix1_shadow_test")
    cli.add_argument("--require-append-only", action="store_true", help="Require pre-provisioned SELECT/INSERT identity before writing")
    args = cli.parse_args(argv)
    if args.require_append_only and not args.write_test:
        cli.error("--require-append-only requires --write-test")
    if (args.capture is None) != (args.evidence_root is None):
        cli.error("--evidence-root is required with --capture and forbidden with --manifest")
    dsn = os.getenv("FIX1_SHADOW_TEST_DSN") if args.write_test else None
    if args.write_test and not dsn:
        cli.error("--write-test requires FIX1_SHADOW_TEST_DSN; DATABASE_URL is never used")
    manifest = args.manifest
    retry_delays = []
    phase = "capture"
    try:
        if args.capture is not None:
            evidence = Path(mkdtemp(prefix=f"fix1-{args.capture}-", dir=args.evidence_root))
            entry = capture(args.capture, evidence)
            write_manifest(evidence, {"entries": [entry], "errors": []})
            manifest = evidence / "manifest.json"
        phase = "validate"
        verified = ingest_manifest(manifest)
        result = verified
        if dsn:
            phase = "isolated_write"
            from shadow_postgres_archive import connect_test_database
            with connect_test_database(dsn) as conn:
                if args.require_append_only:
                    phase = "writer_permissions"
                    from shadow_postgres_archive import require_append_only_writer
                    require_append_only_writer(conn)
                    phase = "isolated_write"
                result = ingest_manifest(manifest, conn=conn, retry_lock=True,
                                         retry_observer=retry_delays.append)
        blocked = any(row["scoring_blocked_by_quarantine"] for row in result["results"])
        print(json.dumps({"event": "km1_collector_acceptance",
                          "status": "BLOCKED_BY_QUARANTINE" if blocked else "OK",
                          "lock_retries": len(retry_delays),
                          "lock_retry_delays_seconds": retry_delays,
                          "manifest": str(manifest), **result}, sort_keys=True))
        return 2 if blocked else 0
    except Exception as exc:
        # Never publish a DSN, local traceback or exception text from a database driver.
        print(json.dumps({"event": "km1_collector_acceptance", "status": "FAILED",
                          "phase": phase, "error_type": type(exc).__name__,
                          "manifest": str(manifest) if manifest is not None else None,
                          "lock_retries": len(retry_delays),
                          "lock_retry_delays_seconds": retry_delays}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
