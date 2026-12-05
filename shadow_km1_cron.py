"""No-argument Railway-shaped KM1 rehearsal; never connects to production."""
from datetime import datetime, time, timedelta, timezone
import json
import os
from pathlib import Path
from tempfile import mkdtemp
from zoneinfo import ZoneInfo

from shadow_km1_collector import main as accept
from shadow_scoring import expected_periods
from shadow_km1_durability import _sync_directory
from tools.capture_tge_validation import _write_new_evidence

WARSAW = ZoneInfo("Europe/Warsaw")
CUTOFF = time(10, 35)


def _notice(status, day, **detail):
    print(json.dumps({"event": "km1_cron_rehearsal", "status": status,
                      "delivery_date": day.isoformat(), **detail}, sort_keys=True))


def _persist_dst_notice(root, day, periods, scheduler_at):
    """Retain an unsupported-calendar event, never a price/PK5 observation."""
    directory = Path(mkdtemp(prefix=f"km1-blocked-{day}-", dir=root))
    path = directory / "event.json"
    payload = {
        "event": "km1_cron_rehearsal", "status": "QUARANTINED",
        "delivery_date": day.isoformat(), "reason": "UNSUPPORTED_DST_DELIVERY",
        "expected_periods": periods, "archive_written": False,
        "scheduler_at_utc": scheduler_at.astimezone(timezone.utc).isoformat(),
        "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    _write_new_evidence(path, (json.dumps(payload, sort_keys=True) + "\n").encode('utf-8'))
    _sync_directory(directory)
    _sync_directory(directory.parent)
    return path, payload


def main(*, now=None):
    now = datetime.now(WARSAW) if now is None else now
    if now.utcoffset() is None:
        raise ValueError("A timezone-aware scheduler instant is required")
    local = now.astimezone(WARSAW)
    day = local.date() + timedelta(days=1)
    if local.time() < CUTOFF:
        _notice("SKIPPED", day, reason="BEFORE_WARSAW_1035")
        return 0
    periods = len(expected_periods(day))
    root = os.getenv("FIX1_KM1_EVIDENCE_ROOT")
    if periods != 24:
        if not root:
            _notice("FAILED", day, reason="DST_EVENT_NOT_PERSISTED",
                    error_type="MissingEvidenceRoot", expected_periods=periods,
                    archive_written=False, event_persisted=False)
            return 1
        try:
            path, payload = _persist_dst_notice(root, day, periods, now)
        except OSError as exc:
            _notice("FAILED", day, reason="DST_EVENT_NOT_PERSISTED",
                    error_type=type(exc).__name__, expected_periods=periods,
                    archive_written=False, event_persisted=False)
            return 1
        print(json.dumps({**payload, "event_file": str(path), "event_persisted": True}, sort_keys=True))
        return 2

    if not root:
        _notice("FAILED", day, reason="MISSING_EVIDENCE_ROOT")
        return 1
    candidate_write = os.getenv("FIX1_KM1_WRITE_CANDIDATE", "0")
    candidate_contract = os.getenv("FIX1_KM1_CANDIDATE_CONTRACT_FILE")
    if candidate_write != "0" or candidate_contract is not None:
        test_flags = ("FIX1_KM1_WRITE_ISOLATED", "FIX1_KM1_REQUIRE_APPEND_ONLY",
                      "FIX1_KM1_PROJECT_LEGACY_TEST", "FIX1_KM1_LEGACY_CONTRACT_TEST",
                      "FIX1_KM1_EVIDENCE_CONTRACT_TEST")
        if (candidate_write != "1" or candidate_contract is None
                or not Path(candidate_contract).is_absolute() or ".." in Path(candidate_contract).parts
                or Path(candidate_contract) == Path("/")
                or any(os.getenv(name, "0") != "0" for name in test_flags)
                or os.getenv("FIX1_KM1_TLS_CONTRACT_TEST_FILE") is not None):
            _notice("FAILED", day, reason="INVALID_CANDIDATE_MODE")
            return 1
        if not os.getenv("FIX1_KM1_CANDIDATE_DSN"):
            _notice("FAILED", day, reason="MISSING_CANDIDATE_DSN")
            return 1
        return accept(["--capture", day.isoformat(), "--evidence-root", root,
                       "--write-candidate", "--candidate-contract", candidate_contract])
    write = os.getenv("FIX1_KM1_WRITE_ISOLATED", "0")
    append_only = os.getenv("FIX1_KM1_REQUIRE_APPEND_ONLY", "0")
    legacy = os.getenv("FIX1_KM1_PROJECT_LEGACY_TEST", "0")
    contract = os.getenv("FIX1_KM1_LEGACY_CONTRACT_TEST", "0")
    evidence_contract = os.getenv("FIX1_KM1_EVIDENCE_CONTRACT_TEST", "0")
    tls_contract = os.getenv("FIX1_KM1_TLS_CONTRACT_TEST_FILE")
    if tls_contract is not None and (not Path(tls_contract).is_absolute()
            or ".." in Path(tls_contract).parts or evidence_contract != "1"):
        _notice("FAILED", day, reason="INVALID_TLS_CONTRACT_TEST_MODE")
        return 1
    if evidence_contract not in ("0", "1") or (evidence_contract == "1" and contract != "1"):
        _notice("FAILED", day, reason="INVALID_EVIDENCE_CONTRACT_TEST_MODE")
        return 1
    if contract not in ("0", "1") or (contract == "1" and legacy != "1"):
        _notice("FAILED", day, reason="INVALID_LEGACY_CONTRACT_TEST_MODE")
        return 1
    if legacy not in ("0", "1") or (legacy == "1" and (write != "1" or append_only != "1")):
        _notice("FAILED", day, reason="INVALID_LEGACY_PROJECTION_MODE")
        return 1
    if append_only not in ("0", "1") or (append_only == "1" and write != "1"):
        _notice("FAILED", day, reason="INVALID_APPEND_ONLY_MODE")
        return 1
    if write not in ("0", "1"):
        _notice("FAILED", day, reason="INVALID_ISOLATED_WRITE_FLAG")
        return 1
    args = ["--capture", day.isoformat(), "--evidence-root", root]
    if write == "1":
        dsn_name = "FIX1_KM1_CANDIDATE_DSN" if tls_contract is not None else "FIX1_SHADOW_TEST_DSN"
        if not os.getenv(dsn_name):
            _notice("FAILED", day, reason=("MISSING_TLS_CANDIDATE_DSN" if tls_contract is not None else "MISSING_ISOLATED_TEST_DSN"))
            return 1
        args.append("--write-test")
        if append_only == "1":
            args.append("--require-append-only")
        if legacy == "1":
            args.append("--project-legacy-test")
            if contract == "1":
                args.append("--legacy-contract-test")
                if evidence_contract == "1":
                    args.append("--evidence-contract-test")
                    if tls_contract is not None:
                        args.extend(("--tls-contract-test", tls_contract))
    return accept(args)


if __name__ == "__main__":
    raise SystemExit(main())

