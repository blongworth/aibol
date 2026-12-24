"""The one place the prediction models are built, for live runs and backtests alike.

A new model is wired in here, so the backtest always tests what runs live.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from aibol.config import Config
from aibol.events.activities import Activity
from aibol.events.visits import Leg, Visit
from aibol.model.base import DurationModelLike, TowModelLike, TransitModelLike
from aibol.model.durations import DurationModel
from aibol.model.recency import recency_weights
from aibol.model.tows import TowSpeedModel
from aibol.model.transit import TransitModel


@dataclass
class ModelInputs:
    """What the models learn from: past cruises and the cruise so far."""

    hist_activities: list[Activity]
    hist_visits: list[Visit]
    hist_legs: list[Leg]
    cruise_starts: dict[str, datetime]  # past cruise -> start, for recency weights
    activities: list[Activity]  # this cruise so far
    visits: list[Visit]
    legs: list[Leg]


@dataclass
class Models:
    durations: DurationModelLike
    transit: TransitModelLike
    tows: TowModelLike


def build_models(cfg: Config, inputs: ModelInputs, now: datetime) -> Models:
    """The models as of `now`: past cruises are weighted by their age at `now`."""
    th, m = cfg.thresholds, cfg.model
    durations = DurationModel(
        inputs.hist_activities,
        inputs.activities,
        th.min_samples,
        m.current_weight,
        m.max_duration_min,
        inputs.hist_visits,
        inputs.visits,
        m.station_weight,
    )
    weights = recency_weights(inputs.cruise_starts, now, m.recency_half_life_y)
    transit = TransitModel(
        inputs.hist_legs,
        inputs.legs,
        th.min_samples,
        m.current_transit_weight,
        m.default_transit_kn,
        th.stopped_kn,
        th.max_speed_kn,
        weights,
        m.leg_weight,
    )
    tows = TowSpeedModel.build(
        inputs.hist_activities,
        inputs.activities,
        th.min_samples,
        m.current_transit_weight,
        th.tow_speed_min_kn,
        th.tow_speed_max_kn,
        weights,
    )
    return Models(durations, transit, tows)
