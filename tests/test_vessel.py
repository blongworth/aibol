"""Same-vessel history: which samples each distribution uses, and their weights."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from aibol.cli import model_lines
from aibol.config import Config, load_config
from aibol.events.activities import Activity
from aibol.events.visits import Leg
from aibol.model.durations import DurationModel
from aibol.model.tows import TowSample, TowSpeedModel
from aibol.model.transit import TransitModel
from aibol.model.vessel import ALL_SHIPS, SAME_VESSEL, pool, vessel_of

T0 = datetime(2025, 1, 24, tzinfo=UTC)


def act(minutes, cruise, name="Ring Net"):
    return Activity(
        name, "L4", T0, T0 + timedelta(minutes=minutes), "logged", "complete", True, cruise=cruise
    )


def legs(speeds, cruise):
    return [Leg(cruise, "A", "B", s * 2, 120) for s in speeds]  # 2 h legs at each speed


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


def test_vessel_weight_default_and_validation(tmp_path):
    assert Config().model.vessel_weight == 2.0
    f = tmp_path / "aibol.toml"
    f.write_text("[model]\nvessel_weight = 0\n")
    with pytest.raises(ValueError):
        load_config(f)


# --- the pool helper


def test_pool_enough_same_vessel():
    cruises = ["ar1"] * 5 + ["en1"] * 4 + ["ar106"]
    current = [False] * 9 + [True]
    p = pool(cruises, current, "ar", 5)
    assert p.label == SAME_VESSEL and p.n_same_vessel == 5
    assert p.keep == [0, 1, 2, 3, 4, 9]
    assert p.weights == [1.0] * 5 + [3.0]


def test_pool_current_cruise_counts_toward_the_minimum():
    cruises = ["ar1"] * 3 + ["en1"] * 6 + ["ar106"] * 2
    current = [False] * 9 + [True] * 2
    p = pool(cruises, current, "ar", 5)
    assert p.label == SAME_VESSEL
    assert p.keep == [0, 1, 2, 9, 10]


def test_pool_few_same_vessel_weights_all_ships():
    p = pool(["ar1"] * 2 + ["en1"] * 7, [False] * 9, "ar", 5)
    assert p.label == ALL_SHIPS and p.n_same_vessel == 2
    assert p.keep == list(range(9))
    assert p.weights == [2.0, 2.0] + [1.0] * 7


def test_pool_without_vessel_is_unchanged():
    p = pool(["ar1", "en1", "x"], [False, False, True], None, 2)
    assert p.label is None and p.n_same_vessel == 0
    assert p.weights == [1.0, 1.0, 3.0]


# --- the models


def test_duration_same_vessel():
    hist = [act(30, "ar1")] * 3 + [act(90, "en1")] * 7
    cur = [act(40, "ar106")] * 2
    e = DurationModel(hist, cur, min_samples=5, vessel="ar").estimate("Ring Net")
    assert e.basis == "history" and e.history_pool == SAME_VESSEL
    assert sorted(e.samples) == [30, 30, 30, 40, 40] and e.n == 5
    assert e.median < 90
    s = e.summary()
    assert s["history_pool"] == SAME_VESSEL and s["n_same_vessel"] == 3


def test_duration_all_ships_weighted():
    hist = [act(30, "ar1")] * 2 + [act(90, "en1")] * 7
    e = DurationModel(hist, [], min_samples=5, vessel="ar").estimate("Ring Net")
    assert e.basis == "history" and e.history_pool == ALL_SHIPS and e.n == 9
    assert e.weights == [2.0, 2.0] + [1.0] * 7
    assert e.summary()["n_same_vessel"] == 2


def test_duration_without_vessel_matches_before():
    hist = [act(30, "ar1")] * 2 + [act(90, "en1")] * 7
    e = DurationModel(hist, [], min_samples=5).estimate("Ring Net")
    assert e.history_pool is None and e.weights == [1.0] * 9


def test_transit_same_vessel():
    t = TransitModel(legs([9] * 6, "ar1") + legs([6] * 20, "en1"), [], vessel="ar")
    assert t.history_pool == SAME_VESSEL and t.n_same_vessel == 6
    assert t.speeds == [9] * 6 and t.median_kn == 9


def test_transit_all_ships_weighted():
    t = TransitModel(legs([9] * 2, "ar1") + legs([6] * 5, "en1"), [], vessel="ar")
    assert t.history_pool == ALL_SHIPS and len(t.speeds) == 7
    assert t.weights == [2.0, 2.0] + [1.0] * 5


def test_tow_speed_same_vessel_and_all_ships():
    ar = [TowSample(4.0, 10, 150, False, "ar1")] * 5
    en = [TowSample(2.0, 10, 300, False, "en1")] * 5
    m = TowSpeedModel([*ar, *en], vessel="ar")
    assert m.history_pool == SAME_VESSEL and m.median_kn == 4.0
    assert m.summary()["n"] == 5 and m.summary()["n_same_vessel"] == 5
    m = TowSpeedModel([*ar[:2], *en], vessel="ar")
    assert m.history_pool == ALL_SHIPS and m._weights == [2.0, 2.0] + [1.0] * 5


# --- reporting


def test_summary_in_the_schedule_data_file(tmp_path):
    """Transit from Armstrong legs only, Ring Net from all ships."""
    from test_runner import setup

    runner, _ = setup(tmp_path)
    runner.cfg = runner.cfg.model_copy(update={"vessel": "ar"})
    runner.hist_legs = legs([9] * 6, "ar1") + legs([6] * 20, "en1")
    runner.hist_acts = [act(30, "ar1")] * 2 + [act(90, "en1")] * 7
    runner.plan.path.write_text("station,event\nL4,CTD\nL4,Ring Net\nL5,CTD\n")
    runner.step(datetime(2025, 1, 26, 12, 0, tzinfo=UTC))
    model = json.loads((tmp_path / "out" / "schedule.json").read_text())["model"]
    assert model["vessel"] == "ar"
    assert model["transit"]["history_pool"] == SAME_VESSEL
    assert model["transit"]["n_same_vessel"] == 6
    ring = next(a for a in model["activities"] if a["activity"] == "Ring Net")
    assert ring["history_pool"] == ALL_SHIPS and ring["n_same_vessel"] == 2
    lines = model_lines(model)
    assert lines[0] == "model: vessel ar"
    assert any("transit 9" in ln and "same vessel" in ln for ln in lines)


# --- backtest


def test_backtest_uses_the_replayed_cruise_vessel(monkeypatch):
    """Replaying an Endeavor cruise from an Armstrong folder prefers Endeavor history."""
    from test_events import load_fixture

    from aibol.events.normalize import Normalizer
    from aibol.events.track import Track
    from aibol.predict import backtest
    from aibol.sources.stations import StationTable

    seen = []

    class Recording(TransitModel):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            seen.append(self.history_pool and a[7])

    monkeypatch.setattr(backtest, "TransitModel", Recording)
    cfg = Config.model_validate({"vessel": "ar", "thresholds": {"min_samples": 3}})
    backtest.backtest_cruise(
        "en727",
        load_fixture(),
        Track([]),
        {},
        StationTable.packaged(),
        Normalizer.from_yaml(),
        cfg,
        every_h=12,
        n_runs=20,
    )
    assert seen and set(seen) == {"en"}
