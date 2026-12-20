"""Score normalized archived records offline, never using forecast log events.

The exporter must independently check the source evidence, UTC interval mapping
and the identity of each actual-price version. This adapter does not certify
the origin of evidence, connect to a database or write a score to production.
"""
from datetime import date

from shadow_scoring import _evidence_timestamp, score_day


def _positive_id(value):
    if type(value) is not int or value < 1:
        raise ValueError("Positive persisted record ID required")
    return value


def _evidence_id(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Nonempty provenance reference required")
    return value


def _price_pairs(record):
    return [(_evidence_timestamp(row["start_utc"]), row["price_pln_mwh"])
            for row in record["prices"]]


def score_archived_batch(*, forecast, snapshot, actual):
    """Return one versioned score or None while Fixing I is incomplete.

    Inputs are persisted/exported records, not forecast_saved log payloads.
    Retries with identical inputs produce the same score and identity.
    """
    day = date.fromisoformat(forecast["delivery_date"])
    if (date.fromisoformat(actual["delivery_date"]) != day
            or date.fromisoformat(snapshot["delivery_date"]) != day):
        raise ValueError("Mismatched delivery dates")
    if _positive_id(forecast["snapshot_id"]) != _positive_id(snapshot["id"]):
        raise ValueError("Persisted forecast and PK5 snapshot IDs do not match")
    fingerprint = snapshot.get("payload_hash")
    if (not isinstance(fingerprint, str) or len(fingerprint) != 64
            or any(c not in "0123456789abcdef" for c in fingerprint)):
        raise ValueError("Verified SHA-256 snapshot fingerprint required")
    _evidence_id(snapshot.get("availability_evidence_id"))
    if forecast["status"] != "FROZEN":
        raise ValueError("Archive adapter only accepts a persisted FROZEN forecast")
    fid = _positive_id(forecast["id"])
    if actual["fetch_status"] in ("WAITING", "REJECTED"):
        return None
    if actual["fetch_status"] != "COMPLETE":
        raise ValueError("Unknown TGE collection status")
    _evidence_id(actual.get("version_evidence_id"))
    return score_day(
        day=day, forecast=_price_pairs(forecast), actual=_price_pairs(actual),
        forecast_id=str(fid), model_version=forecast["model_version"],
        actual_version=actual["version"], forecast_status=forecast["status"],
        actual_verified=actual["verified"],
        issued_at=_evidence_timestamp(forecast["issued_at"]),
        publication_ts=_evidence_timestamp(snapshot["published_at"]),
        # The complete availability time, never download start.
        retrieved_at=_evidence_timestamp(snapshot["available_at"]),
    )
