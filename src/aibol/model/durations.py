"""Empirical duration distributions for activities and station overhead.

Durations are minutes. Samples from the current cruise are weighted more
heavily than past cruises (current_weight). When an activity has fewer than
min_samples usable samples, the planned duration from the events list is used
(basis "plan-based"); with neither, the activity has no estimate.
"""

from __future__ import annotations

import bisect
import itertools
import random
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from aibol.events.activities import Activity
from aibol.events.visits import Visit

Basis = Literal["history", "manual", "plan-based", "no-estimate"]
OVERHEAD = "station overhead"  # time on station between and after activities
APPROACH = "station approach"  # arrival on station to the first activity


def weighted_quantile(values: list[float], weights: list[float], q: float) -> float:
    """Weighted quantile; when q falls exactly between two values, their midpoint."""
    pairs = sorted(zip(values, weights, strict=True))
    total = sum(w for _, w in pairs)
    target = q * total
    acc = 0.0
    for i, (v, w) in enumerate(pairs):
        acc += w
        if abs(acc - target) <= 1e-9 * total and i + 1 < len(pairs):
            return (v + pairs[i + 1][0]) / 2
        if acc > target:
            return v
    return pairs[-1][0]


@dataclass
class Sample:
    minutes: float
    current: bool
    end_kind: str  # logged | inferred
    cruise: str | None = None
    station: str | None = None


@dataclass
class Excluded:
    activity: str
    cruise: str | None
    start: datetime | None
    end: datetime | None
    minutes: float | None
    reason: str


@dataclass
class Estimate:
    activity: str
    basis: Basis
    samples: list[float] = field(default_factory=list)
    weights: list[float] = field(default_factory=list)
    n: int = 0
    n_current: int = 0
    n_logged: int = 0
    n_inferred: int = 0
    planned_min: float | None = None
    median_history_only: float | None = None
    _cum: list[float] = field(default_factory=list, repr=False)

    def __post_init__(self):
        self._cum = list(itertools.accumulate(self.weights))

    def quantile(self, q: float) -> float | None:
        if self.basis == "history":
            return weighted_quantile(self.samples, self.weights, q)
        if self.basis == "plan-based":
            return self.planned_min
        return None

    @property
    def median(self) -> float | None:
        return self.quantile(0.5)

    def draw(self, rng: random.Random) -> float:
        if self.basis == "history":
            i = bisect.bisect_left(self._cum, rng.random() * self._cum[-1])
            return self.samples[min(i, len(self.samples) - 1)]
        if self.basis == "plan-based":
            return self.planned_min
        return 0.0

    def draw_remaining(self, rng: random.Random, elapsed_min: float) -> float:
        """Minutes left for an activity already running elapsed_min.

        Draws only from samples longer than the time already elapsed, so the
        end is never before now. When the activity has outlasted every sample
        it is expected to end now.
        """
        if self.basis == "history":
            longer = [(s, w) for s, w in zip(self.samples, self.weights, strict=True)]
            longer = [(s, w) for s, w in longer if s > elapsed_min]
            if not longer:
                return 0.0
            total = sum(w for _, w in longer)
            x = rng.random() * total
            for s, w in longer:
                x -= w
                if x <= 0:
                    return s - elapsed_min
            return longer[-1][0] - elapsed_min
        return max(0.0, self.draw(rng) - elapsed_min)

    def summary(self) -> dict:
        return {
            "activity": self.activity,
            "basis": self.basis,
            "n": self.n,
            "n_current": self.n_current,
            "n_logged_end": self.n_logged,
            "n_inferred_end": self.n_inferred,
            "median_min": self.median,
            "p10_min": self.quantile(0.1),
            "p90_min": self.quantile(0.9),
            "median_past_cruises_only_min": self.median_history_only,
            "planned_min": self.planned_min,
        }


class _Run:
    """Per-run sampler for DurationModel: every duration drawn independently."""

    __slots__ = ()

    def draw(self, est: Estimate, rng: random.Random) -> float:
        return est.draw(rng)

    def draw_remaining(self, est: Estimate, rng: random.Random, elapsed_min: float) -> float:
        return est.draw_remaining(rng, elapsed_min)


_RUN = _Run()


class DurationModel:
    def __init__(
        self,
        history: list[Activity],
        current: list[Activity],
        min_samples: int = 5,
        current_weight: float = 3.0,
        max_duration_min: float = 600.0,
        history_visits: list[Visit] | None = None,
        current_visits: list[Visit] | None = None,
        station_weight: float = 1.0,
    ):
        self.min_samples = min_samples
        self.station_weight = station_weight
        self.current_weight = current_weight
        self.max_duration_min = max_duration_min
        self.samples: dict[str, list[Sample]] = {}
        self.excluded: list[Excluded] = []
        for acts, is_current in ((history, False), (current, True)):
            for a in acts:
                self._add_activity(a, is_current)
        for visits, is_current in ((history_visits or [], False), (current_visits or [], True)):
            for v in visits:
                o, a = v.overhead_min(), v.approach_min()
                if o is None or a is None or o > max_duration_min:
                    continue
                cruise = v.activities[0].cruise
                approach = min(a, o)
                self.samples.setdefault(APPROACH, []).append(
                    Sample(approach, is_current, "inferred", cruise, v.station)
                )
                self.samples.setdefault(OVERHEAD, []).append(
                    Sample(o - approach, is_current, "inferred", cruise, v.station)
                )

    def _add_activity(self, a: Activity, current: bool) -> None:
        if a.tow or not a.blocking or a.status != "complete":
            return  # tows have their own model (model/tows.py)
        m = a.duration_min
        reason = None
        if m is None or m <= 0:
            reason = "zero or negative duration (end not after start)"
        elif m > self.max_duration_min:
            reason = f"longer than the {self.max_duration_min:g} min maximum"
        if reason:
            self.excluded.append(Excluded(a.activity, a.cruise, a.start, a.end, m, reason))
            return
        self.samples.setdefault(a.activity, []).append(
            Sample(m, current, a.end_kind or "logged", a.cruise, a.station)
        )

    def estimate(
        self, activity: str, planned_min: float | None = None, station: str | None = None
    ) -> Estimate:
        ss = self.samples.get(activity, [])
        hist_only = [s.minutes for s in ss if not s.current]
        common = dict(
            n=len(ss),
            n_current=sum(s.current for s in ss),
            n_logged=sum(s.end_kind == "logged" for s in ss),
            n_inferred=sum(s.end_kind == "inferred" for s in ss),
            planned_min=planned_min,
            median_history_only=(
                weighted_quantile(hist_only, [1.0] * len(hist_only), 0.5) if hist_only else None
            ),
        )
        if len(ss) >= self.min_samples:
            weights = [self.current_weight if s.current else 1.0 for s in ss]
            if station is not None and self.station_weight != 1.0:
                k = self.station_weight
                pairs = zip(weights, ss, strict=True)
                weights = [w * k if s.station == station else w for w, s in pairs]
            return Estimate(activity, "history", [s.minutes for s in ss], weights, **common)
        if planned_min:
            return Estimate(activity, "plan-based", **common)
        return Estimate(activity, "no-estimate", **common)

    def start_run(self, rng: random.Random) -> _Run:
        """The sampler for one run. No per-run state: the same one every run, no draws."""
        return _RUN

    def overhead(self) -> Estimate:
        """Time on station between and after activities; 0 minutes when unknown."""
        return self._station_time(OVERHEAD)

    def approach(self) -> Estimate:
        """Arrival on station to the first activity; 0 minutes when unknown."""
        return self._station_time(APPROACH)

    def _station_time(self, name: str) -> Estimate:
        e = self.estimate(name, None)
        if e.basis == "no-estimate":
            return Estimate(name, "plan-based", planned_min=0.0, n=e.n)
        return e
