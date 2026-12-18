"""Transit time between stations: great-circle distance divided by speed."""

from __future__ import annotations

import random
from dataclasses import dataclass

from aibol.events.visits import Leg
from aibol.model.durations import Basis, weighted_quantile
from aibol.model.vessel import pool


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
        vessel: str | None = None,
        vessel_weight: float = 2.0,
    ):
        self.n_tow_legs = sum(lg.during_tow for lg in [*history, *current])
        history = [lg for lg in history if not lg.during_tow]
        current = [lg for lg in current if not lg.during_tow]
        legs = [(lg, False) for lg in history] + [(lg, True) for lg in current]
        legs = [(lg, c) for lg, c in legs if 0.5 <= lg.speed_kn <= max_speed_kn]
        p = pool(
            [lg.cruise for lg, _ in legs],
            [c for _, c in legs],
            vessel,
            min_samples,
            vessel_weight,
            current_weight,
        )
        legs = [legs[i] for i in p.keep]
        self.speeds = [lg.speed_kn for lg, _ in legs]
        self.weights = p.weights
        self.n_current = sum(c for _, c in legs)
        self.history_pool = p.label
        self.n_same_vessel = p.n_same_vessel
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

    def _draw_speed(self, rng: random.Random) -> float:
        return rng.choices(self.speeds, self.weights)[0]

    def leg(
        self,
        rng: random.Random,
        distance_nm: float,
        current_sog_kn: float | None = None,
        active: bool = False,
    ) -> LegDraw:
        """Draw the time for one leg.

        For the leg in progress (`active`), the median follows the ship's
        current smoothed speed and the spread comes from the leg-speed
        distribution. When the ship is stopped or moving slower than a typical
        transit (below the 25th percentile of leg speeds, e.g. while towing or
        recovering gear), its current speed says little about the rest of the
        leg, so the distribution is used.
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
            speed = self._draw_speed(rng)
            if active and moving:
                speed *= current_sog_kn / self.median_kn
            return LegDraw(transit_minutes(distance_nm, speed), "history", note)
        speed = current_sog_kn if (active and moving) else self.default_kn
        return LegDraw(transit_minutes(distance_nm, speed), "plan-based", note)
