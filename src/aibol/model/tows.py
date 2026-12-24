"""Tow speed: start-to-end distance over time in the water, from past and current tows.

A tow's speed made good (knots) is the steady quantity: tow lengths vary with the
plan (2-11 h on past cruises), while transect tows run at a similar speed. Tows
that cannot give a speed, or give an implausible one, are listed with a reason.
"""

from __future__ import annotations

import bisect
import itertools
import random
from dataclasses import dataclass, field

from aibol.events.activities import Activity
from aibol.geo import distance_nm
from aibol.model.durations import Excluded, weighted_quantile
from aibol.model.recency import effective_n

MIN_TOW_MIN = 60.0  # shorter tows are aborted or test deployments
MIN_TOW_NM = 2.0  # less than this is an adaptive tow or a station hold, not a transect


@dataclass
class TowSample:
    speed_kn: float
    distance_nm: float
    minutes: float
    current: bool
    cruise: str | None = None


def _add(
    a: Activity,
    current: bool,
    min_kn: float,
    max_kn: float,
    samples: list[TowSample],
    excluded: list[Excluded],
) -> None:
    minutes = a.duration_min
    reason, dist = None, None
    if a.lat is None or a.lon is None:
        reason = "missing a start position"
    elif a.end_lat is None or a.end_lon is None:
        reason = "missing an end position"
    elif minutes is None or minutes < MIN_TOW_MIN:
        reason = f"shorter than {MIN_TOW_MIN:g} min"
    else:
        dist = distance_nm(a.lat, a.lon, a.end_lat, a.end_lon)
        if dist < MIN_TOW_NM:
            reason = f"too short a distance for a transect tow ({dist:.1f} nm)"
        else:
            speed = dist / (minutes / 60)
            if not min_kn <= speed <= max_kn:
                reason = f"speed {speed:.1f} kn outside {min_kn:g}-{max_kn:g} kn"
    if reason:
        excluded.append(Excluded(a.activity, a.cruise, a.start, a.end, minutes, reason))
        return
    samples.append(TowSample(dist / (minutes / 60), dist, minutes, current, a.cruise))


@dataclass
class TowSpeedModel:
    samples: list[TowSample] = field(default_factory=list)
    excluded: list[Excluded] = field(default_factory=list)
    min_samples: int = 5
    current_weight: float = 3.0
    cruise_weights: dict[str, float] | None = None  # past cruise -> weight; missing: 1
    _used: list[TowSample] = field(default_factory=list, repr=False)
    n_eff_past: float = field(default=0.0, init=False)
    current_share: float = field(default=0.0, init=False)
    _speeds: list[float] = field(default_factory=list, repr=False)
    _weights: list[float] = field(default_factory=list, repr=False)
    _cum: list[float] = field(default_factory=list, repr=False)
    _run: _Run | None = field(default=None, init=False, repr=False)

    def __post_init__(self):
        cw = self.cruise_weights or {}
        self._used = list(self.samples)
        self._speeds = [s.speed_kn for s in self._used]
        self._weights = [
            self.current_weight if s.current else cw.get(s.cruise, 1.0) for s in self._used
        ]
        past = [w for w, s in zip(self._weights, self._used, strict=True) if not s.current]
        self.n_eff_past = effective_n(past)
        total = sum(self._weights)
        self.current_share = (total - sum(past)) / total if total > 0 else 0.0
        self._cum = list(itertools.accumulate(self._weights))
        self._run = _Run(self)

    def start_run(self, rng: random.Random) -> _Run:
        """The sampler for one run. No per-run state: the same one every run, no draws."""
        return self._run

    @classmethod
    def build(
        cls,
        history: list[Activity],
        current: list[Activity],
        min_samples: int = 5,
        current_weight: float = 3.0,
        min_kn: float = 1.5,
        max_kn: float = 7.0,
        cruise_weights: dict[str, float] | None = None,
    ) -> TowSpeedModel:
        samples: list[TowSample] = []
        excluded: list[Excluded] = []
        for acts, is_current in ((history, False), (current, True)):
            for a in acts:
                if a.tow and a.status == "complete":
                    _add(a, is_current, min_kn, max_kn, samples, excluded)
        return cls(samples, excluded, min_samples, current_weight, cruise_weights)

    @property
    def has_history(self) -> bool:
        return len(self._used) >= self.min_samples

    @property
    def median_kn(self) -> float | None:
        return self.quantile(0.5)

    def quantile(self, q: float) -> float | None:
        if not self.has_history:
            return None
        return weighted_quantile(self._speeds, self._weights, q)

    def draw(self, rng: random.Random) -> float:
        """One tow speed in knots. Only valid when has_history."""
        i = bisect.bisect_left(self._cum, rng.random() * self._cum[-1])
        return self._speeds[min(i, len(self._speeds) - 1)]

    def summary(self) -> dict:
        def r(v):
            return None if v is None else round(v, 2)

        return {
            "n": len(self._used),
            "n_current": sum(s.current for s in self._used),
            "n_eff_past": round(self.n_eff_past, 1),
            "current_share": round(self.current_share, 2),
            "basis": "history" if self.has_history else "no-estimate",
            "median_kn": r(self.median_kn),
            "p10_kn": r(self.quantile(0.1)),
            "p90_kn": r(self.quantile(0.9)),
            "excluded": [
                {
                    "cruise": x.cruise,
                    "start": x.start.isoformat() if x.start else None,
                    "reason": x.reason,
                }
                for x in self.excluded
            ],
        }


class _Run:
    """Per-run sampler for TowSpeedModel: every tow drawn independently."""

    __slots__ = ("draw",)

    def __init__(self, model: TowSpeedModel):
        self.draw = model.draw
