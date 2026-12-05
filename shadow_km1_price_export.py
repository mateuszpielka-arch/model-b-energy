"""Bounded legacy Fix1 price export reader; no network, database or credentials."""
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from pathlib import Path

FORMAT = "km1-legacy-price-export-v1"
MAX_EXPORT_BYTES = 1024 * 1024


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate export key")
        result[key] = value
    return result


def read_price_export(path, reference_dates):
    """Validate declared scope; the export's origin/read-only status is not certified."""
    expected = sorted(set(reference_dates))
    if not 1 <= len(expected) <= 31:
        raise ValueError("Expected 1..31 reference dates")
    with Path(path).open("rb") as stream:
        raw = stream.read(MAX_EXPORT_BYTES + 1)
    if len(raw) > MAX_EXPORT_BYTES:
        raise ValueError("Export exceeds one MiB")
    obj = json.loads(raw, object_pairs_hook=_unique)
    required = {"format", "table", "scope_dates", "exported_at_utc", "table_present", "rows"}
    if not isinstance(obj, dict) or set(obj) != required:
        raise ValueError("Unexpected export envelope")
    if obj["format"] != FORMAT or obj["table"] != "actual.tge_fix1":
        raise ValueError("Unsupported export format/table")
    if obj["scope_dates"] != expected:
        raise ValueError("Export must explicitly cover exactly the reference dates")
    if any(not isinstance(day, str) or date.fromisoformat(day).isoformat() != day for day in expected):
        raise ValueError("Canonical delivery dates required")
    if not isinstance(obj["exported_at_utc"], str):
        raise ValueError("Export timestamp must be text")
    stamp = datetime.fromisoformat(obj["exported_at_utc"].replace("Z", "+00:00"))
    if stamp.utcoffset() is None or stamp.utcoffset().total_seconds() != 0:
        raise ValueError("Export time requires explicit UTC")
    present = obj["table_present"]
    rows = obj["rows"]
    if type(present) is not bool or not isinstance(rows, list) or len(rows) > len(expected) * 25:
        raise ValueError("Invalid table presence or export cardinality")
    if not present and rows:
        raise ValueError("Missing table cannot contain rows")
    history = []
    counts = {}
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"delivery_date", "hour", "price_pln_mwh"}:
            raise ValueError("Unexpected legacy row schema")
        day, hour, price = row["delivery_date"], row["hour"], row["price_pln_mwh"]
        if day not in expected or type(hour) is not int or not 1 <= hour <= 24:
            raise ValueError("Row outside declared date/hour scope")
        counts[day] = counts.get(day, 0) + 1
        if counts[day] > 25:
            raise ValueError("Excessive per-day cardinality")
        # Require text to avoid silently accepting binary float round-off in an export.
        if price is not None:
            if not isinstance(price, str) or not price or len(price) > 64:
                raise ValueError("Prices require bounded decimal text or null")
            try:
                value = Decimal(price)
            except InvalidOperation as exc:
                raise ValueError("Invalid decimal price") from exc
            if value.is_finite() and (abs(value.adjusted()) > 20 or value.as_tuple().exponent < -12):
                raise ValueError("Price precision outside bounded legacy comparison")
        # Null/nonfinite prices and duplicate hours remain visible to the shared audit.
        history.append(dict(delivery_date=day, hour=hour, fix1=price))
    return history, dict(
        source_kind="OFFLINE_EXPORT", source_sha256=sha256(raw).hexdigest(),
        source_exported_at_utc=stamp.astimezone(timezone.utc).isoformat(),
        source_origin_verified=False, export_format=FORMAT, table_present=present,
    )
