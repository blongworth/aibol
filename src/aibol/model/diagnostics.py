"""How history varies: between cruises, stations or legs, and within them.

On the log scale, so a group effect reads as a multiplier. The intraclass
correlation (ICC) is the share of the variance that lies between groups: near 0,
knowing the group (the cruise, the station) says little about a sample; near 1,
it says almost everything. `lag1` is the correlation of consecutive residuals
within a cruise (after its own mean): positive when slow legs or long casts come
in runs, which independent draws do not reproduce.

The samples are filtered as the models filter them, so the numbers describe what
the models see.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from aibol.events.visits import CruiseLog, transit_legs
from aibol.sources.stations import StationTable


def var_components(groups: Iterable[Sequence[float]]) -> tuple[float, float, int, int]:
    """(between variance, within variance, groups, samples), one-way ANOVA estimator.

    Groups with fewer than 2 samples are left out. Unequal group sizes use the
    usual n0 adjustment. The between variance is floored at 0.
    """
    gs = [list(g) for g in groups if len(g) >= 2]
    k = len(gs)
    n = sum(len(g) for g in gs)
    if k < 2 or n <= k:
        return 0.0, 0.0, k, n
    grand = sum(sum(g) for g in gs) / n
    means = [sum(g) / len(g) for g in gs]
    ssb = sum(len(g) * (m - grand) ** 2 for g, m in zip(gs, means, strict=True))
    ssw = sum(sum((x - m) ** 2 for x in g) for g, m in zip(gs, means, strict=True))
    msb, msw = ssb / (k - 1), ssw / (n - k)
    n0 = (n - sum(len(g) ** 2 for g in gs) / n) / (k - 1)
    return max(0.0, (msb - msw) / n0), msw, k, n


def icc(between: float, within: float) -> float:
    total = between + within
    return between / total if total > 0 else 0.0


def lag1(sequences: Iterable[Sequence[float]]) -> float | None:
    """Correlation of consecutive deviations from each sequence's own mean, pooled."""
    xs: list[float] = []
    ys: list[float] = []
    for seq in sequences:
        if len(seq) < 3:
            continue
        m = sum(seq) / len(seq)
        d = [x - m for x in seq]
        xs += d[:-1]
        ys += d[1:]
    if len(xs) < 3:
        return None
    try:
        return statistics.correlation(xs, ys)
    except statistics.StatisticsError:
        return None


@dataclass
class Row:
    quantity: str
    grouped_by: str
    groups: int
    n: int
    sd_between: float
    sd_within: float
    icc: float
    lag1: float | None  # within-cruise, in time order (same for every grouping)


def _rows(quantity: str, samples: list[tuple[str, str, float]], lag: float | None) -> list[Row]:
    """samples: (cruise, place, log value), in time order within each cruise."""
    out = []
    for by, idx in (("cruise", 0), ("station" if "duration" in quantity else "leg", 1)):
        groups: dict[str, list[float]] = {}
        for s in samples:
            groups.setdefault(s[idx], []).append(s[2])
        vb, vw, k, n = var_components(groups.values())
        out.append(Row(quantity, by, k, n, math.sqrt(vb), math.sqrt(vw), icc(vb, vw), lag))
    return out


def diagnose(
    history: dict[str, CruiseLog],
    stations: StationTable,
    radius_nm: float = 1.0,
    max_speed_kn: float = 20.0,
    max_duration_min: float = 600.0,
    min_n: int = 20,
) -> list[Row]:
    """Rows for log transit speed, then log duration of each activity with `min_n` samples."""
    legs = []
    for cruise, log in sorted(history.items()):
        for lg in transit_legs(log.visits, stations, radius_nm, activities=log.activities):
            if not lg.during_tow and 0.5 <= lg.speed_kn <= max_speed_kn:
                key = f"{lg.from_station}->{lg.to_station}"
                legs.append((cruise, key, math.log(lg.speed_kn)))
    by_cruise: dict[str, list[float]] = {}
    for c, _, x in legs:
        by_cruise.setdefault(c, []).append(x)
    out = _rows("transit log speed", legs, lag1(by_cruise.values()))

    acts: dict[str, list[tuple[str, str, float, object]]] = {}
    for cruise, log in sorted(history.items()):
        for a in log.activities:
            m = a.duration_min
            if a.tow or not a.blocking or a.status != "complete" or not m:
                continue
            if 0 < m <= max_duration_min:
                acts.setdefault(a.activity, []).append(
                    (cruise, a.station or "?", math.log(m), a.start)
                )
    for name, rows in sorted(acts.items(), key=lambda kv: -len(kv[1])):
        if len(rows) < min_n:
            continue
        rows.sort(key=lambda r: (r[0], r[3]))
        seqs: dict[str, list[float]] = {}
        for c, _, x, _ in rows:
            seqs.setdefault(c, []).append(x)
        samples = [(c, s, x) for c, s, x, _ in rows]
        out += _rows(f"{name} log duration", samples, lag1(seqs.values()))
    return out


def format_rows(rows: list[Row]) -> str:
    w = max([len(r.quantity) for r in rows] + [10])
    head = f"{'':{w}} {'by':>8} {'groups':>6} {'n':>5} {'sd betw':>8} {'sd within':>9}"
    head += f" {'ICC':>5} {'lag-1':>6}"
    lines = [head]
    for r in rows:
        lag = "-" if r.lag1 is None else f"{r.lag1:+.2f}"
        lines.append(
            f"{r.quantity:{w}} {r.grouped_by:>8} {r.groups:>6} {r.n:>5}"
            f" {r.sd_between:>8.3f} {r.sd_within:>9.3f} {r.icc:>5.2f} {lag:>6}"
        )
    lines += [
        "",
        "Log scale: an sd of 0.2 is about a 20% spread. ICC: share of variance between groups.",
        "lag-1: correlation of consecutive within-cruise residuals (in time order).",
    ]
    return "\n".join(lines)
