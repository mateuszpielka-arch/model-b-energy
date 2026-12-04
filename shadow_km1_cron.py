"""No-argument Railway-shaped KM1 rehearsal; never connects to production."""
from datetime import datetime, time, timedelta
import json
import os
from zoneinfo import ZoneInfo

from shadow_km1_collector import main as accept
from shadow_scoring import expected_periods

WARSAW = ZoneInfo("Europe/Warsaw")
CUTOFF = time(10, 35)


def _notice(status, day, **detail):
    print(json.dumps({"event": "km1_cron_rehearsal", "status": status,
                      "delivery_date": day.isoformat(), **detail}, sort_keys=True))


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
    if periods != 24:
        _notice("QUARANTINED", day, reason="UNSUPPORTED_DST_DELIVERY",
                expected_periods=periods, archive_written=False)
        return 2

    root = os.getenv("FIX1_KM1_EVIDENCE_ROOT")
    if not root:
        _notice("FAILED", day, reason="MISSING_EVIDENCE_ROOT")
        return 1
    write = os.getenv("FIX1_KM1_WRITE_ISOLATED", "0")
    append_only = os.getenv("FIX1_KM1_REQUIRE_APPEND_ONLY", "0")
    if append_only not in ("0", "1") or (append_only == "1" and write != "1"):
        _notice("FAILED", day, reason="INVALID_APPEND_ONLY_MODE")
        return 1
    if write not in ("0", "1"):
        _notice("FAILED", day, reason="INVALID_ISOLATED_WRITE_FLAG")
        return 1
    args = ["--capture", day.isoformat(), "--evidence-root", root]
    if write == "1":
        if not os.getenv("FIX1_SHADOW_TEST_DSN"):
            _notice("FAILED", day, reason="MISSING_ISOLATED_TEST_DSN")
            return 1
        args.append("--write-test")
        if append_only == "1":
            args.append("--require-append-only")
    return accept(args)


if __name__ == "__main__":
    raise SystemExit(main())
