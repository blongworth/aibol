"""Vessel of a cruise (summary only), and durations unweighted by age or vessel."""

from datetime import UTC, datetime, timedelta

import pytest

from aibol.config import Config
from aibol.events.activities import Activity
from aibol.model.durations import DurationModel
from aibol.model.vessel import vessel_of

T0 = datetime(2025, 1, 24, tzinfo=UTC)


def act(minutes, cruise, name="Ring Net", start=T0):
    return Activity(
        name,
        "L4",
        start,
        start + timedelta(minutes=minutes),
        "logged",
        "complete",
        True,
        cruise=cruise,
    )


@pytest.mark.parametrize(
    "cruise,vessel",
    [("ar104", "ar"), ("EN727", "en"), ("hrs2303", "hrs"), (" at46 ", "at"), ("1234", None)],
)
def test_vessel_of(cruise, vessel):
    assert vessel_of(cruise) == vessel


def test_vessel_of_nothing():
    assert vessel_of(None) is None and vessel_of("") is None


# --- current vessel from the settings


def test_vessel_from_the_settings():
    cfg = Config(cruise="ar106", vessel="ar")
    assert cfg.current_vessel == "ar"
    assert [vessel_of(c) == cfg.current_vessel for c in ("ar88", "ar104", "en727")] == [
        True,
        True,
        False,
    ]


def test_vessel_from_the_cruise_id():
    assert Config(cruise="en760").current_vessel == "en"


def test_no_vessel_known():
    assert Config().current_vessel is None


# --- durations


def test_ring_net_unchanged_by_age():
    """Durations use every ship and cruise at weight 1, current samples current_weight."""
    old = [act(30, "en608", start=datetime(2018, 2, 5, tzinfo=UTC))] * 6
    new = [act(90, "ar99", start=datetime(2025, 1, 18, tzinfo=UTC))] * 6
    cur = [act(60, "ar106")] * 2
    e = DurationModel(old + new, cur, min_samples=5, current_weight=3).estimate("Ring Net")
    assert e.n == 14 and e.weights == [1.0] * 12 + [3.0] * 2
