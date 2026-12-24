"""Recency weighting: past cruises count less the older they are."""

import json
import logging
from datetime import UTC, datetime, timedelta

import pytest

from aibol.config import Config, load_config
from aibol.events.activities import Activity
from aibol.events.visits import CruiseLog, Leg, Visit
from aibol.model.recency import cruise_start, cruise_starts, effective_n, recency_weights
from aibol.model.tows import TowSample, TowSpeedModel
from aibol.model.transit import TransitModel


def log(*starts):
    acts = [
        Activity("CTD", "L4", t, t + timedelta(hours=1), "logged", "complete", True) for t in starts
    ]
    return CruiseLog([], acts, [Visit("L4", [a], a.start, None) for a in acts])


def test_older_cruise_counts_less():
    starts = {
        "en2": datetime(2025, 12, 1, tzinfo=UTC),
        "en1": datetime(2023, 12, 1, tzinfo=UTC),
    }
    w = recency_weights(starts, datetime(2026, 12, 1, tzinfo=UTC), 1.0)
    assert w["en2"] == pytest.approx(0.5, abs=0.002)
    assert w["en1"] == pytest.approx(0.125, abs=0.001)


def test_cruise_after_now_weighted_one():
    w = recency_weights(
        {"ar9": datetime(2027, 1, 1, tzinfo=UTC)}, datetime(2026, 1, 1, tzinfo=UTC), 1
    )
    assert w == {"ar9": 1.0}


def test_cruise_start_is_earliest_time():
    t1, t2 = datetime(2024, 5, 2, tzinfo=UTC), datetime(2024, 5, 1, tzinfo=UTC)
    assert cruise_start(log(t1, t2)) == t2


def test_cruise_without_times_left_out():
    starts = cruise_starts({"en1": log(datetime(2024, 1, 1, tzinfo=UTC)), "en2": log()})
    assert list(starts) == ["en1"]


def test_effective_n():
    assert effective_n([1.0, 1.0, 1.0, 1.0]) == pytest.approx(4.0)
    assert effective_n([1.0, 0.5]) == pytest.approx(1.8)  # 1.5² / 1.25
    assert effective_n([]) == 0.0


# --- settings


def test_settings_defaults():
    m = Config().model
    assert m.recency_half_life_y == 1.0
    assert m.current_transit_weight == 10.0
    assert m.current_weight == 3.0


@pytest.mark.parametrize("key", ["recency_half_life_y", "current_transit_weight"])
def test_settings_reject_zero(tmp_path, key):
    f = tmp_path / "aibol.toml"
    f.write_text(f"[model]\n{key} = 0\n")
    with pytest.raises(ValueError):
        load_config(f)


def test_old_settings_file(tmp_path, caplog):
    f = tmp_path / "aibol.toml"
    f.write_text("[model]\nvessel_weight = 2\n")
    with caplog.at_level(logging.WARNING):
        cfg = load_config(f)
    assert "vessel_weight is no longer used" in caplog.text
    assert "vessel_weight" not in cfg.model.model_dump()


# --- the models


def legs(speeds, cruise):
    return [Leg(cruise, "A", "B", s * 2, 120) for s in speeds]  # 2 h legs at each speed


def test_all_ships_pooled():
    hist = legs([9] * 90, "ar104") + legs([6] * 270, "en727")
    t = TransitModel(hist, [], cruise_weights={"ar104": 0.8, "en727": 0.4})
    assert len(t.speeds) == 360
    assert t.weights == [0.8] * 90 + [0.4] * 270


def test_minimum_samples_counts_samples_not_weight():
    tows = [TowSample(3.0, 10, 200, False, "en608")] * 6
    m = TowSpeedModel(tows, min_samples=5, cruise_weights={"en608": 0.05})
    assert m.has_history and sum(m._weights) < 1
    t = TransitModel(legs([8] * 6, "en608"), [], min_samples=5, cruise_weights={"en608": 0.05})
    assert t.has_history


def test_current_legs_outweigh_old_ones():
    t = TransitModel(
        legs([6] * 10, "en1"), legs([9] * 4, None), current_weight=10, cruise_weights={"en1": 0.25}
    )
    assert t.weights == [0.25] * 10 + [10.0] * 4
    assert t.current_share == pytest.approx(40 / 42.5)
    assert t.n_eff_past == pytest.approx(10.0)


def test_missing_cruise_weight_is_one():
    t = TransitModel(legs([6] * 3, "en1") + legs([8] * 3, "en2"), [], cruise_weights={"en1": 0.5})
    assert t.weights == [0.5] * 3 + [1.0] * 3


# --- reporting


def test_summary_in_the_schedule_data_file(tmp_path):
    """An older cruise counts less; the summary shows half-life, eff. past n, current share."""
    from test_runner import setup

    from aibol.cli import model_lines

    now = datetime(2025, 1, 26, 12, 0, tzinfo=UTC)
    runner, _ = setup(tmp_path)
    runner.hist_legs = legs([9] * 6, "en1") + legs([6] * 6, "en0")
    runner.cruise_starts = {"en1": now, "en0": now - timedelta(days=2 * 365.25)}
    runner.step(now)
    model = json.loads((tmp_path / "out" / "schedule.json").read_text())["model"]
    tr = model["transit"]
    assert tr["legs"] == 12 and tr["half_life_y"] == 1.0
    assert tr["n_eff_past"] == pytest.approx(8.8)  # (6 + 1.5)² / (6 + 6 × 0.0625)
    assert tr["current_share"] == 0.0
    assert "history_pool" not in tr and "n_same_vessel" not in tr
    assert model["tow_speed"]["half_life_y"] == 1.0
    assert "history_pool" not in model["tow_speed"]
    lines = model_lines(model)
    assert any(
        ln.startswith("  transit ") and "half-life 1 y, eff. past 8.8, current 0%" in ln
        for ln in lines
    )


def test_run_once_prints_the_weighting():
    from aibol.cli import model_lines

    model = {
        "vessel": "ar",
        "transit": {
            "median_kn": 9.1,
            "basis": "history",
            "legs": 448,
            "half_life_y": 1.0,
            "n_eff_past": 61.3,
            "current_share": 0.21,
        },
        "tow_speed": {
            "basis": "history",
            "n": 30,
            "half_life_y": 1.0,
            "n_eff_past": 9.5,
            "current_share": 0.4,
        },
    }
    assert model_lines(model)[:3] == [
        "model: vessel ar",
        "  transit 9.1 kn (history, n 448, half-life 1 y, eff. past 61.3, current 21%)",
        "  tow speed (history, n 30, half-life 1 y, eff. past 9.5, current 40%)",
    ]


# --- backtest


def test_backtest_ages_history_from_the_replay_time(monkeypatch):
    """Replaying EN727 (Jan 2025): a Jan 2024 cruise weighs about 0.5, a later one 1."""
    from test_events import load_fixture

    from aibol.events.normalize import Normalizer
    from aibol.events.track import Track
    from aibol.model import factory
    from aibol.predict import backtest
    from aibol.sources.stations import StationTable

    seen = []

    class Recording(TransitModel):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            seen.append(a[7])

    monkeypatch.setattr(factory, "TransitModel", Recording)  # where the models are built
    history = {
        "en712": log(datetime(2024, 1, 25, tzinfo=UTC)),
        "en760": log(datetime(2026, 1, 1, tzinfo=UTC)),
    }
    cfg = Config.model_validate({"thresholds": {"min_samples": 3}})
    backtest.backtest_cruise(
        "en727",
        load_fixture(),
        Track([]),
        history,
        StationTable.packaged(),
        Normalizer.from_yaml(),
        cfg,
        every_h=12,
        n_runs=20,
    )
    assert seen
    for w in seen:
        assert w["en760"] == 1.0
        assert w["en712"] == pytest.approx(0.5, abs=0.01)  # about a year before the replay
    assert len({round(w["en712"], 6) for w in seen}) > 1  # re-aged at each replay time


def test_example_settings_load():
    from pathlib import Path

    cfg = load_config(Path(__file__).parent.parent / "aibol.example.toml")
    assert cfg.model.recency_half_life_y == 1 and cfg.model.current_transit_weight == 10
