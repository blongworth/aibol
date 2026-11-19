"""Saved predictions, and their accuracy against what actually happened."""

from __future__ import annotations

import statistics
from datetime import datetime
from pathlib import Path

import polars as pl

LEAD_BINS_H = [(0, 2), (2, 6), (6, 12), (12, 24), (24, 1e9)]
PRED_SCHEMA = {
    "generated_at": pl.Datetime("us", "UTC"),
    "id": pl.String,
    "kind": pl.String,
    "station": pl.String,
    "activity": pl.String,
    "start": pl.Datetime("us", "UTC"),
    "start_p10": pl.Datetime("us", "UTC"),
    "start_p90": pl.Datetime("us", "UTC"),
    "label": pl.String,
}


def _t(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


def schedule_rows(schedule: dict) -> pl.DataFrame:
    """Predicted (not yet started) events of one schedule, one row each."""
    gen = _t(schedule["generated_at"])
    rows = [
        {
            "generated_at": gen,
            "id": e["id"],
            "kind": e["kind"],
            "station": e["station"],
            "activity": e["activity"],
            "start": _t(e["start"]),
            "start_p10": _t(e["start_p10"]),
            "start_p90": _t(e["start_p90"]),
            "label": e["label"],
        }
        for e in schedule["events"]
        if e["state"] == "pending"
    ]
    return pl.DataFrame(rows, schema=PRED_SCHEMA)


def append_predictions(path: Path, schedule: dict) -> None:
    path = Path(path)
    new = schedule_rows(schedule)
    if path.exists():
        new = pl.concat([pl.read_parquet(path), new], how="vertical_relaxed")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    new.write_parquet(tmp)
    tmp.replace(path)


def accuracy(predictions: pl.DataFrame, actual_starts: dict[str, datetime]) -> dict:
    """Error of predicted start times against actual starts, by lead time.

    Lead time is how long before the actual start the prediction was made.
    Coverage is the share of actual starts inside P10-P90, among predictions
    that had an interval.
    """
    rows = []
    for r in predictions.iter_rows(named=True):
        actual = actual_starts.get(r["id"])
        if actual is None or r["start"] is None or r["generated_at"] > actual:
            continue
        err = (r["start"] - actual).total_seconds() / 60
        lead_h = (actual - r["generated_at"]).total_seconds() / 3600
        inside = None
        if r["start_p10"] is not None and r["start_p90"] is not None:
            inside = r["start_p10"] <= actual <= r["start_p90"]
        rows.append((lead_h, err, inside))
    return _summarize(rows)


def _summarize(rows: list[tuple[float, float, bool | None]]) -> dict:
    def stats(sel):
        errs = [abs(e) for _, e, _ in sel]
        with_iv = [i for _, _, i in sel if i is not None]
        return {
            "n": len(sel),
            "median_abs_error_min": round(statistics.median(errs), 1) if errs else None,
            "median_error_min": round(statistics.median(e for _, e, _ in sel), 1) if sel else None,
            "n_with_interval": len(with_iv),
            "coverage": round(sum(with_iv) / len(with_iv), 3) if with_iv else None,
        }

    by_lead = {}
    for lo, hi in LEAD_BINS_H:
        label = f"{lo}-{hi} h" if hi < 1e8 else f">{lo} h"
        by_lead[label] = stats([r for r in rows if lo <= r[0] < hi])
    return {"overall": stats(rows), "by_lead_time": by_lead}


def format_report(report: dict, title: str) -> str:
    lines = [
        title,
        f"{'lead time':<10} {'n':>6} {'median |err|':>13} {'bias':>8} {'P10-P90 coverage':>17}",
    ]
    for name, s in [("all", report["overall"]), *report["by_lead_time"].items()]:
        cov = "-" if s["coverage"] is None else f"{s['coverage']:.0%} of {s['n_with_interval']}"
        mae = "-" if s["median_abs_error_min"] is None else f"{s['median_abs_error_min']:g} min"
        bias = "-" if s["median_error_min"] is None else f"{s['median_error_min']:+g}"
        lines.append(f"{name:<10} {s['n']:>6} {mae:>13} {bias:>8} {cov:>17}")
    return "\n".join(lines)
