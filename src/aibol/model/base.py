"""What the simulator needs from a model, and the per-run samplers it draws through.

The simulator never depends on a concrete model class: any object with these
members can stand in (Protocols are structural, so no inheritance is needed).

Each simulated run starts by calling `start_run(rng)` on every model, in the
order durations, transit, tows, and makes all of that run's draws through the
samplers it gets back. A model with state for one run (a cruise random effect,
say) draws it there, from the run's main stream, and its sampler applies it to
every draw in the run. The current models have no such state: their samplers are
made once, consume no random numbers in `start_run`, and delegate to the
model's own draw methods, so predictions are what they were before samplers.

Models also receive where things happen: `estimate` gets the activity's station
and each leg its from and to stations (None when unknown, e.g. a leg that starts
mid-transit). A model may use them or ignore them.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from aibol.model.durations import Estimate, Excluded
    from aibol.model.transit import LegDraw


@runtime_checkable
class DurationRun(Protocol):
    """One run's duration draws."""

    def draw(self, est: Estimate, rng: random.Random) -> float: ...

    def draw_remaining(self, est: Estimate, rng: random.Random, elapsed_min: float) -> float: ...


@runtime_checkable
class TransitRun(Protocol):
    """One run's transit legs."""

    def leg(
        self,
        rng: random.Random,
        distance_nm: float,
        current_sog_kn: float | None = None,
        active: bool = False,
        from_station: str | None = None,
        to_station: str | None = None,
    ) -> LegDraw: ...


@runtime_checkable
class TowRun(Protocol):
    """One run's tow speeds (knots)."""

    def draw(self, rng: random.Random) -> float: ...


@runtime_checkable
class DurationModelLike(Protocol):
    excluded: list[Excluded]

    def estimate(
        self, activity: str, planned_min: float | None = None, station: str | None = None
    ) -> Estimate: ...

    def approach(self) -> Estimate: ...

    def overhead(self) -> Estimate: ...

    def start_run(self, rng: random.Random) -> DurationRun: ...


@runtime_checkable
class TransitModelLike(Protocol):
    has_history: bool
    median_kn: float

    def summary(self) -> dict: ...

    def start_run(self, rng: random.Random) -> TransitRun: ...


@runtime_checkable
class TowModelLike(Protocol):
    excluded: list[Excluded]

    @property
    def has_history(self) -> bool: ...

    def summary(self) -> dict: ...

    def start_run(self, rng: random.Random) -> TowRun: ...


@dataclass(frozen=True)
class RunModels:
    """The samplers for one simulated run."""

    durations: DurationRun
    transit: TransitRun
    tows: TowRun | None


def start_run(
    rng: random.Random,
    durations: DurationModelLike,
    transit: TransitModelLike,
    tows: TowModelLike | None,
) -> RunModels:
    """Start one run: durations, transit, tows, in that fixed order."""
    d = durations.start_run(rng)
    t = transit.start_run(rng)
    return RunModels(d, t, tows.start_run(rng) if tows is not None else None)
