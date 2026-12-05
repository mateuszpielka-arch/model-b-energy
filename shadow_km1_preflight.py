"""Read-only target readiness + price reconciliation; never enables a writer."""
import argparse
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

from shadow_km1_reconcile import load_reference, _compare
from shadow_km1_transport import load_contract, connect_transport, connect_archive_session


def _run_checks(contract, dsn, references, evidence):
    # Startup READ ONLY precedes the first transport/session SQL. Price audit is
    # independent of prepared-schema readiness and works before bootstrap.
    with connect_transport(contract, dsn, read_only=True) as reader:
        comparison = _compare(reader, references, evidence)
    try:
        with connect_archive_session(contract, dsn, read_only=True):
            writer = dict(status="CONTRACT_OK", metadata_read_only=True)
    except Exception as exc:
        # A SELECT-only identity or unprepared target can still yield a useful
        # price report. Never repair privileges/schema or echo a driver message.
        writer = dict(status="BLOCKED", metadata_read_only=True, error_type=type(exc).__name__)
    ready = comparison["status"] == "MATCH" and writer["status"] == "CONTRACT_OK"
    canonical = json.dumps({"version": 1, **asdict(contract)}, sort_keys=True, separators=(",", ":")).encode()
    return dict(
        event="km1_target_preflight", status="READY_FOR_REVIEW" if ready else "BLOCKED",
        generated_at_utc=datetime.now(timezone.utc).isoformat(),
        contract_sha256=sha256(canonical).hexdigest(),
        transport_verified=True, read_only_enforced=True,
        archive_written=False, model_admission_performed=False,
        production_ready=False, approval_required=True,
        writer_contract=writer, archive_comparison=comparison,
        snapshots="separate_read_only_connections; writer_revalidates_on_each_run",
    )


def preflight_target(contract, dsn, manifest):
    references, evidence = load_reference(manifest)
    return _run_checks(contract, dsn, references, evidence)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--contract", type=Path, required=True)
    cli.add_argument("--manifest", type=Path, required=True)
    args = cli.parse_args(argv)
    phase = "reference_validation"
    try:
        # Original HTML/CSV/time evidence is validated before credentials are read.
        references, evidence = load_reference(args.manifest)
        phase = "contract_validation"
        contract = load_contract(args.contract)
        phase = "credential_input"
        dsn = os.environ.get("FIX1_KM1_CANDIDATE_DSN")
        if not dsn:
            raise ValueError("Explicit candidate DSN required; no ambient fallback")
        phase = "read_only_target_audit"
        result = _run_checks(contract, dsn, references, evidence)
        print(json.dumps(result, sort_keys=True))
        return 0 if result["status"] == "READY_FOR_REVIEW" else 2
    except Exception as exc:
        print(json.dumps(dict(event="km1_target_preflight", status="FAILED",
                              phase=phase, error_type=type(exc).__name__,
                              archive_written=False, production_ready=False), sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
