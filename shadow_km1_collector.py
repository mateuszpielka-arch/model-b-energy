"""One-shot KM1 acceptance entry point. Production and FROZEN are never touched."""
import argparse
from contextlib import contextmanager, ExitStack
from datetime import date
import fcntl
import json
import os
from pathlib import Path
import sys
import stat
from tempfile import mkdtemp

from shadow_ingest_manifest import ingest_manifest
from shadow_km1_durability import sync_manifest_evidence
from tools.capture_tge_validation import capture, write_manifest


@contextmanager
def _capture_lease(root):
    """One active capture per shared local evidence root; never unlink the inode."""
    path = Path(root) / '.km1-capture.lock'
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR | os.O_CLOEXEC |
                         os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mode & 0o077:
            raise ValueError('Capture lease requires a private regular file without hard links')
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True
    finally:
        os.close(descriptor)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    source = cli.add_mutually_exclusive_group(required=True)
    source.add_argument("--capture", type=date.fromisoformat, metavar="DELIVERY_DATE")
    source.add_argument("--manifest", type=Path, help="Reuse an immutable capture without a network request")
    cli.add_argument("--evidence-root", type=Path, help="Parent for a unique capture directory")
    write_mode = cli.add_mutually_exclusive_group()
    write_mode.add_argument("--write-test", action="store_true", help="Write only to explicit loopback fix1_shadow_test")
    write_mode.add_argument("--write-candidate", action="store_true", help="Write through the exact-bound verified candidate session")
    cli.add_argument("--candidate-contract", type=Path, help="Absolute reviewed transport contract for explicit candidate mode")
    cli.add_argument("--require-append-only", action="store_true", help="Require pre-provisioned SELECT/INSERT identity before writing")
    cli.add_argument("--project-legacy-test", action="store_true", help="Atomically project into the isolated legacy-shaped table")
    cli.add_argument('--legacy-contract-test', action='store_true', help='Use actual.tge_fix1 only inside the guarded disposable test database')
    cli.add_argument('--evidence-contract-test', action='store_true', help='Use pre-provisioned fix1_evidence only inside the guarded disposable test database')
    cli.add_argument('--tls-contract-test', type=Path, help='Absolute TLS contract file; guarded isolated evidence/actual mode only')
    args = cli.parse_args(argv)
    if args.write_candidate != (args.candidate_contract is not None):
        cli.error('--write-candidate and --candidate-contract are required together')
    if args.write_candidate:
        if (args.require_append_only or args.project_legacy_test or args.legacy_contract_test
                or args.evidence_contract_test or args.tls_contract_test is not None):
            cli.error('Candidate mode cannot be combined with isolated/test flags')
        if (not args.candidate_contract.is_absolute() or '..' in args.candidate_contract.parts
                or args.candidate_contract == Path('/')):
            cli.error('--candidate-contract requires an absolute contract file path without traversal')
    if args.tls_contract_test is not None:
        if not args.evidence_contract_test:
            cli.error('--tls-contract-test requires --evidence-contract-test')
        if not args.tls_contract_test.is_absolute() or '..' in args.tls_contract_test.parts:
            cli.error('--tls-contract-test requires an absolute contract path without traversal')
    if args.evidence_contract_test and not args.legacy_contract_test:
        cli.error('--evidence-contract-test requires --legacy-contract-test')
    if args.legacy_contract_test and not args.project_legacy_test:
        cli.error('--legacy-contract-test requires --project-legacy-test')
    if args.project_legacy_test and not (args.write_test and args.require_append_only):
        cli.error("--project-legacy-test requires --write-test and --require-append-only")
    if args.require_append_only and not args.write_test:
        cli.error("--require-append-only requires --write-test")
    if (args.capture is None) != (args.evidence_root is None):
        cli.error("--evidence-root is required with --capture and forbidden with --manifest")
    write_requested = args.write_test or args.write_candidate
    dsn_name = "FIX1_KM1_CANDIDATE_DSN" if (args.write_candidate or args.tls_contract_test is not None) else "FIX1_SHADOW_TEST_DSN"
    dsn = os.getenv(dsn_name) if write_requested else None
    if write_requested and not dsn:
        cli.error(("--write-candidate" if args.write_candidate else "--write-test") + " requires " + dsn_name + "; DATABASE_URL is never used")
    manifest = args.manifest
    retry_delays = []
    archive_outcome = "NOT_ATTEMPTED" if write_requested else "NOT_REQUESTED"
    lease = ExitStack()
    phase = "capture"
    try:
        if args.capture is not None:
            phase = "capture_lease"
            if not lease.enter_context(_capture_lease(args.evidence_root)):
                print(json.dumps({"event": "km1_collector_acceptance", "status": "SKIPPED",
                                  "reason": "COLLECTOR_ALREADY_RUNNING", "manifest": None,
                                  "archive_outcome": archive_outcome,
                                  "inserted_periods": 0, "lock_retries": 0,
                                  "lock_retry_delays_seconds": []}, sort_keys=True))
                return 0
            phase = "capture"
            evidence = Path(mkdtemp(prefix=f"fix1-{args.capture}-", dir=args.evidence_root))
            entry = capture(args.capture, evidence)
            write_manifest(evidence, {"entries": [entry], "errors": []})
            manifest = evidence / "manifest.json"
        phase = "validate"
        verified = ingest_manifest(manifest)
        result = verified
        if args.capture is not None or dsn:
            phase = "evidence_durability"
            sync_manifest_evidence(manifest)
        if dsn:
            write_phase = "candidate_write" if args.write_candidate else "isolated_write"
            phase = write_phase
            if args.write_candidate:
                phase = "candidate_session"
                from shadow_km1_transport import connect_archive_session, load_contract
                context = connect_archive_session(load_contract(args.candidate_contract), dsn)
            elif args.tls_contract_test is not None:
                phase = "tls_transport"
                from shadow_km1_transport import connect_isolated_transport, load_contract
                context = connect_isolated_transport(load_contract(args.tls_contract_test), dsn)
            else:
                from shadow_postgres_archive import connect_test_database
                context = connect_test_database(dsn)
            with context as conn:
                phase = write_phase
                if args.evidence_contract_test:
                    from shadow_postgres_archive import bind_evidence_contract_test
                    conn = bind_evidence_contract_test(conn)
                if args.require_append_only:
                    phase = "writer_permissions"
                    from shadow_postgres_archive import require_append_only_writer
                    require_append_only_writer(conn)
                    if args.project_legacy_test:
                        from shadow_km1_legacy_projection import require_legacy_test_writer
                        require_legacy_test_writer(conn, **(dict(contract_test=True) if args.legacy_contract_test else {}))
                    phase = "isolated_write"
                options = dict(conn=conn, retry_lock=True, retry_observer=retry_delays.append)
                if args.write_candidate:
                    options.update(legacy_projection=True, legacy_contract_test=True)
                elif args.project_legacy_test:
                    options['legacy_projection'] = True
                    if args.legacy_contract_test:
                        options['legacy_contract_test'] = True
                archive_outcome = "UNCONFIRMED"
                result = ingest_manifest(manifest, **options)
                archive_outcome = "COMMIT_ACKNOWLEDGED"
                if args.write_candidate:
                    result["transport"] = "VERIFIED_CANDIDATE_ARCHIVE"
                elif args.tls_contract_test is not None:
                    result["transport"] = "VERIFIED_TLS_CONTRACT_TEST"
        blocked = any(row["scoring_blocked_by_quarantine"] for row in result["results"])
        print(json.dumps({"event": "km1_collector_acceptance",
                          "status": "BLOCKED_BY_QUARANTINE" if blocked else "OK",
                          "archive_outcome": archive_outcome,
                          "lock_retries": len(retry_delays),
                          "lock_retry_delays_seconds": retry_delays,
                          "manifest": str(manifest), **result}, sort_keys=True))
        return 2 if blocked else 0
    except Exception as exc:
        # Never publish a DSN, local traceback or exception text from a database driver.
        print(json.dumps({"event": "km1_collector_acceptance", "status": "FAILED",
                          "phase": phase, "error_type": type(exc).__name__,
                          "archive_outcome": archive_outcome,
                          "recovery_action": ("REPLAY_SAME_MANIFEST" if archive_outcome == "UNCONFIRMED" else None),
                          "manifest": str(manifest) if manifest is not None else None,
                          "lock_retries": len(retry_delays),
                          "lock_retry_delays_seconds": retry_delays}), file=sys.stderr)
        return 1
    finally:
        lease.close()


if __name__ == "__main__":
    raise SystemExit(main())

