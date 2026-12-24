"""Judge a model change before it sails: replay history, score whole predicted distributions.

`aibol evaluate` replays history cruises through the same loop as `aibol backtest`
(`backtest.replay`). Each prediction of a not-yet-started activity keeps all its
simulated runs, so besides the error of the median it is scored with:

- CRPS (continuous ranked probability score, minutes): how far the predicted
  distribution is from what happened, rewarding both accuracy and honest spread;
  lower is better, and it equals the absolute error for a single-valued forecast.
- PIT (probability integral transform): the share of runs before the actual start.
  Calibrated ranges give PIT spread evenly over 0-1; too-narrow ranges pile up near
  0 and 1 (in the report: "PIT < 0.1" and "PIT > 0.9", ideally 0.10 each).
- P10-P90 coverage of history-based predictions (ideally 0.80).

Variants are setting overrides compared with the base settings on exactly the
same predictions. Their mean CRPS difference gets a 90% interval from a bootstrap
that resamples whole cruises, since predictions within a cruise are not
independent.
"""

from __future__ import annotations

import math
import multiprocessing as mp
import random
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from aibol.config import Config
from aibol.events.normalize import Event, Normalizer
from aibol.events.track import Track
from aibol.events.visits import CruiseLog
from aibol.model.recency import cruise_starts
from aibol.predict.backtest import Scored, replay
from aibol.predict.simulate import summarize
from aibol.sources.stations import StationTable

LEAD_BUCKETS = [(0, 6, "0-6 h"), (6, 12, "6-12 h"), (12, 24, "12-24 h"), (24, 48, "24-48 h")]
LEAD_BUCKETS.append((48, math.inf, ">48 h"))
OVERRIDABLE = ("model", "thresholds")
BASE = "base"


# --- scores -----------------------------------------------------------------------


def quantile(sorted_vals: Sequence[float], q: float) -> float:
    """The same index rule as the predictions' P10/P50/P90."""
    i = min(len(sorted_vals) - 1, max(0, round(q * (len(sorted_vals) - 1))))
    return sorted_vals[i]


def crps(samples: Sequence[float], y: float) -> float:
    """CRPS of the empirical distribution of `samples` against `y` (same units).

    E|X - y| - E|X - X'| / 2, with the second term from the sorted samples.
    """
    xs = sorted(samples)
    n = len(xs)
    spread = sum((2 * i - n + 1) * x for i, x in enumerate(xs)) / (n * n)
    return sum(abs(x - y) for x in xs) / n - spread


def pit(samples: Sequence[float], y: float) -> float:
    """Share of samples before `y`; ties count half."""
    below = sum(x < y for x in samples)
    ties = sum(x == y for x in samples)
    return (below + 0.5 * ties) / len(samples)


def score(cruise: str, s: Scored) -> dict:
    """One scored prediction, as a row."""
    xs = sorted(s.starts)
    y = s.actual_min
    p10, p50, p90 = quantile(xs, 0.1), quantile(xs, 0.5), quantile(xs, 0.9)
    p50_t = summarize(s.starts, s.at)[0]  # the error exactly as `aibol backtest` computes it
    return {
        "cruise": cruise,
        "at": s.at,
        "row": s.row,
        "activity": s.activity,
        "station": s.station,
        "basis": s.basis,
        "lead_h": s.lead_h,
        "actual_min": y,
        "p10_min": p10,
        "p50_min": p50,
        "p90_min": p90,
        "err_min": (p50_t - s.actual).total_seconds() / 60,
        "inside": p10 <= y <= p90,
        "pit": pit(xs, y),
        "crps_min": crps(xs, y),
    }


# --- variants ---------------------------------------------------------------------


def _value(raw: str):
    try:
        return tomllib.loads(f"v = {raw}")["v"]
    except tomllib.TOMLDecodeError:
        return raw  # a bare word: a string


def parse_variant(spec: str) -> tuple[str, dict[str, object]]:
    """'name=model.station_weight=20,model.leg_weight=20' -> (name, {key: value})."""
    name, sep, rest = spec.partition("=")
    if not sep or not name or "." in name:
        raise ValueError(f"variant {spec!r}: expected NAME=section.setting=value,...")
    overrides = {}
    for item in filter(None, rest.split(",")):
        key, sep, raw = item.partition("=")
        if not sep:
            raise ValueError(f"variant {name}: {item!r} is not section.setting=value")
        overrides[key.strip()] = _value(raw.strip())
    return name, overrides


def apply_overrides(cfg: Config, overrides: dict[str, object]) -> Config:
    """A copy of `cfg` with `[model]`/`[thresholds]` settings replaced and re-validated."""
    data = cfg.model_dump()
    for key, value in overrides.items():
        section, _, field = key.partition(".")
        if section not in OVERRIDABLE:
            raise ValueError(f"{key}: only {', '.join(OVERRIDABLE)} settings can be varied")
        if field not in type(getattr(cfg, section)).model_fields:
            raise ValueError(f"unknown setting {key}")
        data[section][field] = value
    try:
        return Config.model_validate(data)
    except ValueError as e:
        raise ValueError(f"invalid value in {', '.join(overrides)}: {e}") from None


# --- running ----------------------------------------------------------------------


@dataclass
class ReplayData:
    """What the replays read: each cruise's events and track, the history, the tables."""

    events: dict[str, list[Event]]
    tracks: dict[str, Track]
    history: dict[str, CruiseLog]
    stations: StationTable
    names: Normalizer


_DATA: ReplayData | None = None


def _init(data: ReplayData) -> None:
    global _DATA
    _DATA = data


def _run(job: tuple[str, Config, str, float, int]) -> tuple[str, str, list[dict]]:
    variant, cfg, cruise, every_h, n_runs = job
    d = _DATA
    track = d.tracks.get(cruise, Track([]))
    rows = [
        score(cruise, s)
        for s in replay(
            cruise, d.events[cruise], track, d.history, d.stations, d.names, cfg, every_h, n_runs
        )
    ]
    return variant, cruise, rows


def evaluate(
    variants: dict[str, Config],
    data: ReplayData,
    cruises: Sequence[str],
    every_h: float = 4.0,
    n_runs: int = 200,
    jobs: int = 1,
) -> dict[str, list[dict]]:
    """Scored predictions per variant, in (cruise, replay time, row) order for every variant."""
    jobs_list = [(v, cfg, c, every_h, n_runs) for v, cfg in variants.items() for c in cruises]
    if jobs <= 1:
        _init(data)
        done = [_run(j) for j in jobs_list]
    else:
        with mp.get_context("spawn").Pool(jobs, initializer=_init, initargs=(data,)) as pool:
            done = pool.map(_run, jobs_list)
    by = {(v, c): rows for v, c, rows in done}
    return {v: [r for c in sorted(cruises) for r in by[(v, c)]] for v in variants}


# --- summaries and comparisons ---------------------------------------------------------


def _median(xs: list[float]) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def _mean(xs: list[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


def summary(rows: list[dict]) -> dict:
    """Overall and by lead time: n, median |error|, median error, CRPS, coverage, PIT tails."""

    def block(rs: list[dict]) -> dict:
        hist = [r for r in rs if r["basis"] == "history"]
        return {
            "n": len(rs),
            "median_abs_err_min": _median([abs(r["err_min"]) for r in rs]),
            "median_err_min": _median([r["err_min"] for r in rs]),
            "mean_crps_min": _mean([r["crps_min"] for r in rs]),
            "coverage": _mean([float(r["inside"]) for r in hist]),
            "pit_below_0.1": _mean([float(r["pit"] < 0.1) for r in rs]),
            "pit_above_0.9": _mean([float(r["pit"] > 0.9) for r in rs]),
        }

    out = {"overall": block(rows), "by_lead_time": {}}
    for lo, hi, label in LEAD_BUCKETS:
        out["by_lead_time"][label] = block([r for r in rows if lo <= r["lead_h"] < hi])
    return out


def _key(r: dict) -> tuple:
    return r["cruise"], r["at"], r["row"]


def compare(base: list[dict], variant: list[dict], n_boot: int = 2000, seed: int = 0) -> dict:
    """Variant minus base: mean CRPS difference, its cruise-bootstrap 90% interval, cruises better.

    Both lists must hold the same predictions in the same order. Each resampled cruise
    counts by its number of predictions, so the interval is for the overall mean.
    """
    if [_key(r) for r in base] != [_key(r) for r in variant]:
        raise ValueError("the variants scored different predictions: cannot pair them")
    per: dict[str, list[float]] = {}
    for b, v in zip(base, variant, strict=True):
        per.setdefault(b["cruise"], []).append(v["crps_min"] - b["crps_min"])
    if not per:
        return {"mean_crps_diff_min": None, "ci90": (None, None), "cruises_better": 0, "cruises": 0}
    cruises = sorted(per)
    tot = {c: sum(per[c]) for c in cruises}
    n = {c: len(per[c]) for c in cruises}
    rng = random.Random(seed)
    boots = []
    for _ in range(n_boot):
        pick = [rng.choice(cruises) for _ in cruises]
        boots.append(sum(tot[c] for c in pick) / sum(n[c] for c in pick))
    boots.sort()
    return {
        "mean_crps_diff_min": sum(tot.values()) / sum(n.values()),
        "ci90": (quantile(boots, 0.05), quantile(boots, 0.95)),
        "cruises_better": sum(tot[c] < 0 for c in cruises),
        "cruises": len(cruises),
    }


def split(rows: list[dict], starts: dict[str, datetime], since: datetime) -> tuple[list, list]:
    """Rows of cruises that started before `since`, and of those starting on or after it."""
    early = [r for r in rows if r["cruise"] in starts and starts[r["cruise"]] < since]
    late = [r for r in rows if r["cruise"] in starts and starts[r["cruise"]] >= since]
    return early, late


def _f(v, fmt="{:.1f}") -> str:
    return "-" if v is None else fmt.format(v)


def report(results: dict[str, list[dict]], title: str = "") -> str:
    """A plain-text table per variant, then each variant against `base`."""
    lines = [title] if title else []
    head = f"{'':>10} {'n':>6} {'|err| P50':>10} {'err P50':>8} {'CRPS':>7} {'cover':>6}"
    head += f" {'PIT<0.1':>8} {'PIT>0.9':>8}"
    for name, rows in results.items():
        s = summary(rows)
        lines += ["", f"{name}", head]
        for label, b in [("all", s["overall"]), *s["by_lead_time"].items()]:
            lines.append(
                f"{label:>10} {b['n']:>6} {_f(b['median_abs_err_min']):>10}"
                f" {_f(b['median_err_min']):>8} {_f(b['mean_crps_min']):>7}"
                f" {_f(b['coverage'], '{:.2f}'):>6} {_f(b['pit_below_0.1'], '{:.2f}'):>8}"
                f" {_f(b['pit_above_0.9'], '{:.2f}'):>8}"
            )
    if BASE in results and len(results) > 1:
        lines += ["", f"against {BASE} (CRPS difference, minutes; negative is better)"]
        for name, rows in results.items():
            if name == BASE:
                continue
            c = compare(results[BASE], rows)
            lo, hi = c["ci90"]
            lines.append(
                f"  {name}: {_f(c['mean_crps_diff_min'], '{:+.1f}')}"
                f" (90% interval {_f(lo, '{:+.1f}')} to {_f(hi, '{:+.1f}')}),"
                f" better on {c['cruises_better']}/{c['cruises']} cruises"
            )
    return "\n".join(lines)


def full_report(
    results: dict[str, list[dict]],
    history: dict[str, CruiseLog],
    holdout_since: datetime | None = None,
) -> str:
    """The report for all cruises, or one block before and one from `holdout_since`."""
    if holdout_since is None:
        return report(results, "all cruises")
    starts = cruise_starts(history)
    early = {v: split(rows, starts, holdout_since)[0] for v, rows in results.items()}
    late = {v: split(rows, starts, holdout_since)[1] for v, rows in results.items()}
    day = f"{holdout_since:%Y-%m-%d}"
    blocks = [report(early, f"cruises before {day} (tuning)")]
    blocks.append(report(late, f"cruises from {day} (held out)"))
    return "\n\n".join(blocks)


def write(results: dict[str, list[dict]], out: Path) -> list[Path]:
    """One parquet file per variant, one row per scored prediction."""
    import polars as pl

    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, rows in results.items():
        p = out / f"{name}.parquet"
        pl.DataFrame(rows, infer_schema_length=None).write_parquet(p)
        paths.append(p)
    return paths


def load_data(cfg: Config) -> ReplayData:
    """Every cached cruise's events and track, the history built from them, and the tables."""
    import polars as pl

    from aibol.history import events_from_frame, load_history, track_from_frame
    from aibol.sources.nes_api import HistoryCache

    stations = StationTable.load(cfg.paths.history)
    names = Normalizer.from_yaml(cfg.paths.instruments)
    cache = HistoryCache(cfg.paths.history)
    history = load_history(cache, names, stations, cfg.thresholds.station_radius_nm)
    events, track = cache.load("events"), cache.load("track")
    cruises = events["cruise"].unique().sort().to_list()
    return ReplayData(
        {c: events_from_frame(events.filter(pl.col("cruise") == c)) for c in cruises},
        {c: track_from_frame(track.filter(pl.col("cruise") == c)) for c in cruises},
        history,
        stations,
        names,
    )
