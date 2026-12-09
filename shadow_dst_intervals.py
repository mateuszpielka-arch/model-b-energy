"""Bind source labels to a complete Warsaw delivery calendar in SHADOW only.

The caller supplies independently verified interval START timestamps for this
source and delivery date. Never generate this mapping by zipping source rows
to calendar periods; the TGE and PK5 labels are not interchangeable.
"""
from datetime import datetime, timezone

from shadow_scoring import expected_periods


def bind_verified_periods(day, source_rows, verified_starts_by_label):
    """Return UTC-sorted (period start, source label, value) tuples.

    Preserve labels and values exactly, and refuse partial or duplicate input
    even when the number of source rows happens to equal the calendar length.
    """
    starts = set(expected_periods(day))
    bound = {}
    labels = set()
    for label, value in source_rows:
        if label in labels:
            raise ValueError(f"Duplicate source label: {label!r}")
        labels.add(label)
        timestamp = verified_starts_by_label.get(label)
        if not isinstance(timestamp, datetime) or timestamp.utcoffset() is None:
            raise ValueError(f"No verified timezone-aware interval for {label!r}")
        utc = timestamp.astimezone(timezone.utc)
        if utc not in starts:
            raise ValueError(f"Unexpected UTC interval for {label!r}")
        if utc in bound:
            raise ValueError(f"Duplicate UTC interval for {label!r}")
        bound[utc] = (utc, label, value)
    if set(bound) != starts or labels != set(verified_starts_by_label):
        raise ValueError("Source rows and verified UTC delivery calendar do not match")
    return tuple(bound[utc] for utc in sorted(bound))
