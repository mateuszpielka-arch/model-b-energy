"""Offline Fix1 KM2 replay; normalized evidence, no DB or production writes.

JSON input: list of 24-period standard Warsaw days. Each row has day,
snapshots [{id, published_at, available_at, jwcd_mw, payload_hash}], actual
{available_at, fix1_pln_mwh}, and optional origin_at, frozen_prices.
Same-input mode needs the exact stored forecast/snapshot relation and
exporter-verified availability and actual-version evidence on every day.
The export must order independently verified UTC interval starts and include
only the exact FROZEN vector known at origin_at. See docs/KM2_WALK_FORWARD.md.
"""
import argparse
from datetime import date, datetime, time, timedelta, timezone
from math import ceil, fsum, isfinite, sqrt
from statistics import median
from zoneinfo import ZoneInfo

UTC = timezone.utc
WARSAW = ZoneInfo("Europe/Warsaw")
WINDOWS = (30, 60, 90)


def utc(value):
    dt = datetime.fromisoformat(value)
    if dt.utcoffset() is None:
        raise ValueError("Timezone-aware timestamp required")
    return dt.astimezone(UTC)


def finite_24(values):
    if (len(values) != 24 or
            any(isinstance(v, bool) or not isinstance(v, (int, float))
                or not isfinite(v) for v in values)):
        raise ValueError("Expected 24 finite numeric periods")
    return tuple(values)


def origin(row, day, cutoff):
    gate = datetime.combine(day - timedelta(days=1), cutoff, WARSAW).astimezone(UTC)
    return min(gate, utc(row["origin_at"])) if row.get("origin_at") else gate


def select_snapshot(snapshots, at):
    eligible = []
    for snapshot in snapshots:
        published = utc(snapshot["published_at"])
        available = utc(snapshot["available_at"])
        if published <= available <= at:
            eligible.append((published, available, str(snapshot["id"]), snapshot))
    return max(eligible, key=lambda x: x[:3])[-1] if eligible else None


def has_evidence_id(value):
    return isinstance(value, str) and bool(value.strip())


def normalize(row, cutoff, same_frozen_input=False):
    day = date.fromisoformat(row["day"])
    at = origin(row, day, cutoff)
    start = datetime.combine(day, time(), WARSAW).astimezone(UTC)
    end = datetime.combine(day + timedelta(days=1), time(), WARSAW).astimezone(UTC)
    if end - start != timedelta(days=1):
        return None, "DST_UTC_MAPPING_REQUIRED"
    snapshots = row["snapshots"]
    pinned = same_frozen_input
    if pinned:
        sid = row.get("frozen_snapshot_id")
        fingerprint = row.get("frozen_snapshot_hash")
        if (row.get("frozen_forecast_id") is None or sid is None
                or not has_evidence_id(fingerprint) or not row.get("origin_at")):
            return None, "NO_FROZEN_SNAPSHOT_IDENTITY"
        snapshots = [s for s in snapshots if s["id"] == sid]
        if len(snapshots) != 1 or snapshots[0].get("payload_hash") != fingerprint:
            return None, "FROZEN_SNAPSHOT_MISMATCH"
    snap = select_snapshot(snapshots, at)
    if snap is None:
        return None, "FROZEN_SNAPSHOT_NOT_PRE_CUTOFF" if pinned else "NO_PRE_CUTOFF_SNAPSHOT"
    if pinned and not has_evidence_id(snap.get("availability_evidence_id")):
        return None, "NO_SNAPSHOT_AVAILABILITY_EVIDENCE"
    actual = row.get("actual")
    if not actual:
        return None, "NO_VERIFIED_ACTUAL"
    if pinned and not all(has_evidence_id(actual.get(k)) for k in ("version", "version_evidence_id")):
        return None, "NO_ACTUAL_VERSION_EVIDENCE"
    actual_at = utc(actual["available_at"])
    if actual_at <= at:
        raise ValueError("Fix1 outcome available before forecast origin")
    frozen = row.get("frozen_prices")
    if frozen is not None and not row.get("origin_at"):
        raise ValueError("FROZEN comparison requires its issuance timestamp")
    if frozen is not None and utc(row["origin_at"]) > at:
        frozen = None  # It was not yet issued under this earlier cutoff.
    return (day, at, snap["id"], finite_24(snap["jwcd_mw"]), actual_at,
            finite_24(row["actual"]["fix1_pln_mwh"]),
            None if frozen is None else finite_24(frozen),
            snap.get("payload_hash"), row.get("frozen_forecast_id") if frozen is not None else None,
            {
                "forecast_id": row.get("frozen_forecast_id"),
                "snapshot_id": snap["id"],
                "snapshot_hash": snap.get("payload_hash"),
                "snapshot_published_utc": utc(snap["published_at"]).isoformat(),
                "snapshot_available_utc": utc(snap["available_at"]).isoformat(),
                "snapshot_availability_evidence_id": snap.get("availability_evidence_id"),
                "actual_version": actual.get("version"),
                "actual_version_evidence_id": actual.get("version_evidence_id"),
                "actual_available_utc": actual_at.isoformat(),
                "origin_utc": at.isoformat(),
            }), None


def ols(xs, ys, target):
    mx, my = fsum(xs) / len(xs), fsum(ys) / len(ys)
    var = fsum((x - mx)**2 for x in xs)
    if not var:
        return my
    slope = fsum((x - mx) * (y - my) for x, y in zip(xs, ys)) / var
    return my + slope * (target - mx)


def distance(x, y):
    """Fixed MW distance: both profile level and first-difference shape."""
    level = sqrt(fsum((a - b)**2 for a, b in zip(x, y)) / 24)
    shape = sqrt(fsum(((x[i] - x[i-1]) - (y[i] - y[i-1]))**2
                     for i in range(1, 24)) / 23)
    return level + shape


def summarize(groups):
    abs_err = fsum(abs(e) for e in groups)
    return {"n": len(groups), "mae": abs_err / len(groups),
            "rmse": sqrt(fsum(e * e for e in groups) / len(groups)),
            "bias": fsum(groups) / len(groups)}


def _three_hour_block(forecast, actual, *, timing_only=False):
    """Choose over 22 non-wrapping contiguous blocks; earliest exact tie."""
    fmeans = [fsum(forecast[i:i+3]) / 3 for i in range(22)]
    ameans = [fsum(actual[i:i+3]) / 3 for i in range(22)]
    best_f, best_a = max(fmeans), max(ameans)
    pf, pa = fmeans.index(best_f), ameans.index(best_a)
    return {
        "selected_start_hour": pf + 1,
        "actual_best_start_hour": pa + 1,
        "lag_hours": pf - pa,
        "actual_best_mean": best_a,
        "actual_mean_in_selected_block": ameans[pf],
        "realized_value_shortfall": best_a - ameans[pf],
        **({} if timing_only else {"forecast_error_in_actual_best_block": fmeans[pa] - best_a}),
        "forecast_tie": fmeans.count(best_f) > 1,
        "actual_tie": ameans.count(best_a) > 1,
    }


def peak_diagnostic(forecast, actual, *, timing_only=False):
    """Report one standard day's peak; ties use the earliest hour."""
    forecast, actual = finite_24(forecast), finite_24(actual)
    forecast_max, actual_max = max(forecast), max(actual)
    pf, pa = forecast.index(forecast_max), actual.index(actual_max)
    return {
        "forecast_peak_hour": pf + 1,
        "actual_peak_hour": pa + 1,
        "lag_hours": pf - pa,
        "within_one_hour": abs(pf - pa) <= 1,
        **({} if timing_only else {"error_at_actual_peak": forecast[pa] - actual[pa]}),
        "forecast_peak_tie": forecast.count(forecast_max) > 1,
        "actual_peak_tie": actual.count(actual_max) > 1,
        "block3": _three_hour_block(forecast, actual, timing_only=timing_only),
    }


def summarize_peaks(days):
    blocks = [d["block3"] for d in days]
    return {
        "block3": {
            "mean_realized_value_shortfall": fsum(b["realized_value_shortfall"] for b in blocks) / len(blocks),
            "median_lag_hours": median(b["lag_hours"] for b in blocks),
            "mae_in_actual_best_block": fsum(abs(b["forecast_error_in_actual_best_block"]) for b in blocks) / len(blocks),
        },
        "n_days": len(days),
        "median_lag_hours": median(d["lag_hours"] for d in days),
        "within_one_hour_rate": sum(d["within_one_hour"] for d in days) / len(days),
        "mae_at_actual_peak": fsum(abs(d["error_at_actual_peak"]) for d in days) / len(days),
        "bias_at_actual_peak": fsum(d["error_at_actual_peak"] for d in days) / len(days),
        "days_with_peak_tie": sum(d["forecast_peak_tie"] or d["actual_peak_tie"] for d in days),
    }


def summarize_timing(days):
    """Report timing and observed price shortfall without pricing the JWCD vector."""
    return {
        "n_days": len(days),
        "exact_peak_rate": sum(d["lag_hours"] == 0 for d in days) / len(days),
        "within_one_hour_rate": sum(d["within_one_hour"] for d in days) / len(days),
        "mean_absolute_lag_hours": fsum(abs(d["lag_hours"]) for d in days) / len(days),
        "mean_block3_shortfall_pln_mwh": fsum(d["block3"]["realized_value_shortfall"] for d in days) / len(days),
    }


def run(rows, cutoff=time(9, 50), windows=WINDOWS, min_coverage=.8,
        k=5, regression_weight=.7, require_frozen=False, same_frozen_input=False):
    if (not windows or len(set(windows)) != len(windows) or min(windows) < 2
            or not 0 < min_coverage <= 1 or k < 1 or not 0 <= regression_weight <= 1):
        raise ValueError("Invalid run settings")
    keys = [r["day"] for r in rows]
    if len(set(keys)) != len(keys):
        raise ValueError("Duplicate delivery dates")
    days, skipped, folds, errors, matched_frozen = [], {}, [], {}, {}
    peaks, matched_peaks, same_input_timing = {}, {}, {}
    for raw in sorted(rows, key=lambda r: r["day"]):
        row, reason = normalize(raw, cutoff, same_frozen_input)
        if reason:
            skipped[raw["day"]] = reason
        else:
            days.append(row)

    for target in days:
        d, at, sid, jwcd, _, actual, frozen, snapshot_hash, frozen_forecast_id, source_evidence = target
        history = [r for r in days if r[0] < d and r[4] <= at]
        by_window = {w: [r for r in history if r[0] >= d-timedelta(days=w)] for w in windows}
        if any(len(by_window[w]) < max(2, ceil(w * min_coverage)) for w in windows):
            skipped[d.isoformat()] = "INSUFFICIENT_PRE_ORIGIN_TRAINING"
            continue
        if (require_frozen or same_frozen_input) and frozen is None:
            skipped[d.isoformat()] = "NO_COMPARABLE_FROZEN"
            continue
        longest = by_window[max(windows)]
        # Weekends are kept apart where possible; use all days if fewer than k.
        bucket = [r for r in longest if (r[0].weekday() >= 5) == (d.weekday() >= 5)]
        pool = bucket if len(bucket) >= k else longest
        neighbors = sorted(pool, key=lambda r: (distance(jwcd, r[3]), r[0]))[:k]
        pred = {f"ols_{w}d": [ols([r[3][h] for r in train], [r[5][h] for r in train], jwcd[h])
                              for h in range(24)] for w, train in by_window.items()}
        pred["analogs"] = [median(r[5][h] for r in neighbors) for h in range(24)]
        pred["ensemble"] = [regression_weight*p + (1-regression_weight)*q
                            for p, q in zip(pred[f"ols_{max(windows)}d"], pred["analogs"])]
        if frozen is not None:
            pred["frozen"] = frozen
        peak_by_model = {name: peak_diagnostic(vec, actual) for name, vec in pred.items()}
        for name, vec in pred.items():
            errs = [p - a for p, a in zip(vec, actual)]
            errors.setdefault(name, []).append(errs)
            peaks.setdefault(name, []).append(peak_by_model[name])
            if frozen is not None:
                matched_frozen.setdefault(name, []).append(errs)
                matched_peaks.setdefault(name, []).append(peak_by_model[name])
        timing = {}
        if same_frozen_input:
            timing = {**peak_by_model, "jwcd": peak_diagnostic(jwcd, actual, timing_only=True)}
            for name, result in timing.items():
                same_input_timing.setdefault(name, []).append(result)
        folds.append({"day": d.isoformat(), "origin_utc": at.isoformat(), "snapshot_id": sid,
                      "snapshot_hash": snapshot_hash, "frozen_forecast_id": frozen_forecast_id,
                      "train_days": {w: [r[0].isoformat() for r in ts] for w, ts in by_window.items()},
                      "training_evidence": {r[0].isoformat(): r[9] for r in longest},
                      "target_evidence": source_evidence,
                      "analog_days": [r[0].isoformat() for r in neighbors], "predictions": pred,
                      "actual": actual, "peak": peak_by_model,
                      **({"jwcd_timing": timing["jwcd"]} if timing else {})})
    def aggregate(by_model, peak_by_model):
        return {name: {"pooled": summarize([e for vec in days for e in vec]),
                       "peak": summarize_peaks(peak_by_model[name]),
                       "hours": {f"H{h+1:02d}": summarize([vec[h] for vec in days])
                                 for h in range(24)}} for name, days in by_model.items()}
    return {"input_mode": "same_frozen_input" if same_frozen_input else "latest_before_origin",
            "training_evidence_gate": "same_original_snapshot" if same_frozen_input else "exploratory",
            "windows": windows, "skipped": skipped, "folds": folds, "metrics": aggregate(errors, peaks),
            "matched_frozen_metrics": aggregate(matched_frozen, matched_peaks),
             "same_input_timing_metrics": {name: summarize_timing(results)
                                           for name, results in same_input_timing.items()}}


def main():
    import json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_json")
    parser.add_argument("--cutoff", default="09:50", help="D-1 Europe/Warsaw")
    parser.add_argument("--require-frozen", action="store_true")
    parser.add_argument("--same-frozen-input", action="store_true")
    parser.add_argument("--windows", type=int, nargs="+", default=WINDOWS)
    args = parser.parse_args()
    with open(args.input_json, encoding="utf-8") as file:
        rows = json.load(file)
    print(json.dumps(run(rows, cutoff=time.fromisoformat(args.cutoff),
                         windows=args.windows, require_frozen=args.require_frozen,
                         same_frozen_input=args.same_frozen_input), allow_nan=False))


if __name__ == "__main__":
    main()
