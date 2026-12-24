"""Transit time between stations: great-circle distance divided by speed."""

from __future__ import annotations

import random
from dataclasses import dataclass

from aibol.events.visits import Leg
from aibol.model.durations import Basis, weighted_quantile
from aibol.model.recency import effective_n


def transit_minutes(distance_nm: float, speed_kn: float) -> float:
    return distance_nm / speed_kn * 60


@dataclass
class LegDraw:
    minutes: float
    basis: Basis
    note: str = ""


class TransitModel:
    """Speed distribution from observed station-to-station legs.

    Legs include whatever slowed the ship between stations (underway sampling,
    weather), so the spread reflects real transits, not just cruising speed.
    Legs with a tow in them are left out (counted in `n_tow_legs`): tows are
    predicted on their own.
    """

    def __init__(
        self,
        history: list[Leg],
        current: list[Leg],
        min_samples: int = 5,
        current_weight: float = 3.0,
        default_kn: float = 9.0,
        stopped_kn: float = 1.0,
        max_speed_kn: float = 20.0,
        cruise_weights: dict[str, float] | None = None,
        leg_weight: float = 1.0,
    ):
        self.n_tow_legs = sum(lg.during_tow for lg in [*history, *current])
        history = [lg for lg in history if not lg.during_tow]
        current = [lg for lg in current if not lg.during_tow]
        legs = [(lg, False) for lg in history] + [(lg, True) for lg in current]
        legs = [(lg, c) for lg, c in legs if 0.5 <= lg.speed_kn <= max_speed_kn]
        cw = cruise_weights or {}
        self.speeds = [lg.speed_kn for lg, _ in legs]
        self.keys = [(lg.from_station, lg.to_station) for lg, _ in legs]
        self.leg_weight = leg_weight
        self._by_leg: dict[tuple[str, str], tuple[list[float], float] | None] = {}
        self.weights = [current_weight if c else cw.get(lg.cruise, 1.0) for lg, c in legs]
        self.n_current = sum(c for _, c in legs)
        past = [w for w, (_, c) in zip(self.weights, legs, strict=True) if not c]
        self.n_eff_past = effective_n(past)
        total = sum(self.weights)
        self.current_share = (total - sum(past)) / total if total > 0 else 0.0
        self.min_samples = min_samples
        self.default_kn = default_kn
        self.stopped_kn = stopped_kn
        self.has_history = len(self.speeds) >= min_samples
        self.median_kn = (
            weighted_quantile(self.speeds, self.weights, 0.5) if self.has_history else default_kn
        )
        # Below this the ship is not in steady transit (towing, recovering gear,
        # manoeuvring), so its current speed says little about the rest of the leg.
        self.transit_floor_kn = max(
            stopped_kn,
            weighted_quantile(self.speeds, self.weights, 0.25) if self.has_history else stopped_kn,
        )

        self._run = _Run(self)

    def start_run(self, rng: random.Random) -> _Run:
        """The sampler for one run. No per-run state: the same one every run, no draws."""
        return self._run

    def summary(self) -> dict:
        return {
            "legs": len(self.speeds),
            "legs_current_cruise": self.n_current,
            "median_kn": round(self.median_kn, 2),
            "basis": "history" if self.has_history else "plan-based",
            "legs_with_tow_left_out": self.n_tow_legs,
            "n_eff_past": round(self.n_eff_past, 1),
            "current_share": round(self.current_share, 2),
        }

    def _draw_speed(self, rng: random.Random) -> float:
        return rng.choices(self.speeds, self.weights)[0]

    def leg_weights(
        self, from_station: str | None, to_station: str | None
    ) -> tuple[list[float], float] | None:
        """Weights with this leg's own past legs counting `leg_weight` times, and their median.

        None when nothing changes: weighting off, a station unknown, or no such legs.
        """
        if self.leg_weight == 1.0 or from_station is None or to_station is None:
            return None
        key = (from_station, to_station)
        if key not in self._by_leg:
            k = self.leg_weight
            pairs = zip(self.weights, self.keys, strict=True)
            w = [x * k if kk == key else x for x, kk in pairs]
            hit = key in self.keys and self.has_history
            self._by_leg[key] = (w, weighted_quantile(self.speeds, w, 0.5)) if hit else None
        return self._by_leg[key]

    def leg(
        self,
        rng: random.Random,
        distance_nm: float,
        current_sog_kn: float | None = None,
        active: bool = False,
        from_station: str | None = None,
        to_station: str | None = None,
    ) -> LegDraw:
        """Draw the time for one leg.

        For the leg in progress (`active`), the median follows the ship's
        current smoothed speed and the spread comes from the leg-speed
        distribution. When the ship is stopped or moving slower than a typical
        transit (below the 25th percentile of leg speeds, e.g. while towing or
        recovering gear), its current speed says little about the rest of the
        leg, so the distribution is used.

        With `leg_weight` above 1 and both stations known, past legs between the
        same two stations count that much more, and the leg in progress scales
        relative to the median of that weighted distribution.
        """
        if distance_nm <= 0:
            return LegDraw(0.0, "history" if self.has_history else "plan-based")
        note = ""
        moving = current_sog_kn is not None and current_sog_kn >= self.transit_floor_kn
        if active and current_sog_kn is not None and not moving:
            if current_sog_kn < self.stopped_kn:
                note = "ship is stopped; using typical transit speed"
            else:
                note = "ship is slower than a typical transit; using typical transit speed"
        if self.has_history:
            by_leg = self.leg_weights(from_station, to_station)
            if by_leg is None:
                speed, median = self._draw_speed(rng), self.median_kn
            else:
                speed, median = rng.choices(self.speeds, by_leg[0])[0], by_leg[1]
            if active and moving:
                speed *= current_sog_kn / median
            return LegDraw(transit_minutes(distance_nm, speed), "history", note)
        speed = current_sog_kn if (active and moving) else self.default_kn
        return LegDraw(transit_minutes(distance_nm, speed), "plan-based", note)


class _Run:
    """Per-run sampler for TransitModel: every leg drawn independently."""

    __slots__ = ("leg",)

    def __init__(self, model: TransitModel):
        self.leg = model.leg
