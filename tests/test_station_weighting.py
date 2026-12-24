"""Station-aware duration weighting and leg-aware transit weighting (both off by default)."""

import random
from datetime import UTC, datetime, timedelta

import pytest

from aibol.config import Config
from aibol.events.activities import Activity
from aibol.events.normalize import Normalizer
from aibol.events.visits import Leg
from aibol.model.durations import DurationModel
from aibol.model.transit import TransitModel
from aibol.plan.load import load_plan
from aibol.predict.simulate import StartState, simulate
from aibol.sources.stations import StationTable

ST = StationTable.packaged()
NORM = Normalizer.from_yaml()
WHOI = (41.5236, -70.6711)

NOW = datetime(2025, 1, 26, 12, 0, tzinfo=UTC)


def act(station, minutes):
    return Activity(
        "CTD", station, NOW, NOW + timedelta(minutes=minutes), "logged", "complete", True
    )


HIST = [act("L11", 60)] * 10 + [act(f"L{i % 10}", 30) for i in range(100)]


def share(est, station_minutes=60):
    total = sum(est.weights)
    return (
        sum(w for w, s in zip(est.weights, est.samples, strict=True) if s == station_minutes)
        / total
    )


def test_same_station_samples_count_more():
    d = DurationModel(HIST, [], 5, station_weight=20)
    assert share(d.estimate("CTD", station="L11")) == pytest.approx(200 / 300)
    unknown = d.estimate("CTD", station="MVCO")  # no samples there: all 110 equally
    assert set(unknown.weights) == {1.0} and len(unknown.weights) == 110
    assert d.estimate("CTD", station="L11").n == 110  # counts and basis unchanged
    assert d.estimate("CTD", station="L11").basis == "history"


def test_weight_one_or_no_station_is_unchanged():
    plain = DurationModel(HIST, [], 5).estimate("CTD")
    off = DurationModel(HIST, [], 5, station_weight=1).estimate("CTD", station="L11")
    nowhere = DurationModel(HIST, [], 5, station_weight=20).estimate("CTD")
    assert plain.weights == off.weights == nowhere.weights
    assert plain.samples == off.samples


def test_settings_default_off_and_at_least_one():
    m = Config.model_validate({}).model
    assert m.station_weight == 1 and m.leg_weight == 1
    with pytest.raises(ValueError, match="station_weight"):
        Config.model_validate({"model": {"station_weight": 0.5}})


# --- legs ---------------------------------------------------------------------


def legs():
    same = [Leg("en1", "L4", "L5", 8, 60)] * 4  # 8 kn
    other = [Leg("en1", "L1", "L2", 10, 60)] * 396
    return same + other


def test_same_leg_counts_more():
    tm = TransitModel(legs(), [], 5, leg_weight=20)
    w, median = tm.leg_weights("L4", "L5")
    pairs = zip(w, tm.keys, strict=True)
    assert sum(x for x, k in pairs if k == ("L4", "L5")) / sum(w) == pytest.approx(80 / 476)
    assert median == 10.0  # still mostly the other legs
    assert tm.leg_weights("L5", "L4") is None  # direction matters: no such legs


def test_leg_weight_one_or_unknown_start_is_unchanged():
    def draws(tm, **kw):
        rng = random.Random(4)
        return [tm.leg(rng, 12.0, 9.0, True, **kw).minutes for _ in range(50)]

    plain = draws(TransitModel(legs(), [], 5))
    assert (
        draws(TransitModel(legs(), [], 5, leg_weight=1), from_station="L4", to_station="L5")
        == plain
    )
    assert draws(TransitModel(legs(), [], 5, leg_weight=20), to_station="L5") == plain


class Recorder:
    """A transit model that records the stations it is asked about."""

    def __init__(self, base):
        self.base, self.has_history, self.median_kn = base, base.has_history, base.median_kn
        self.seen = []

    def summary(self):
        return {}

    def start_run(self, rng):
        outer = self

        class Run:
            def leg(self, rng, distance_nm, current_sog_kn=None, active=False, **st):
                outer.seen.append((st.get("from_station"), st.get("to_station")))
                return outer.base.leg(rng, distance_nm, current_sog_kn, active, **st)

        return Run()


def test_simulator_passes_leg_stations(tmp_path):
    text = (
        "station,event,latitude,longitude,expected_start,status,end_station,end_time\n"
        "L4,CTD,,,,,,\nL6,Stingray,,,,,L7,\nL8,CTD,,,,,,\n"
        f"WHOI,Arrive,{WHOI[0]},{WHOI[1]},,,,\n"
    )
    p = tmp_path / "events.csv"
    p.write_text(text)
    plan = load_plan(p, ST, NORM, 2.0)
    l3 = ST.lookup("L3")
    d = DurationModel(HIST, [], 5)
    rec = Recorder(TransitModel(legs(), [], 5))
    simulate(plan, StartState(NOW, "L3", l3.lat, l3.lon, 0.0), d, rec, n_runs=3)
    assert set(rec.seen) == {("L3", "L4"), ("L4", "L6"), ("L7", "L8"), ("L8", "WHOI")}
    rec.seen.clear()
    simulate(plan, StartState(NOW, None, l3.lat, l3.lon + 0.1, 9.0), d, rec, n_runs=3)
    assert (None, "L4") in rec.seen  # mid-transit: the first leg's start is unknown


# --- reporting ------------------------------------------------------------------


def test_weights_shown_only_when_on(tmp_path):
    import json

    from test_runner import T0, setup

    from aibol.cli import model_lines

    runner, _ = setup(tmp_path)
    runner.step(T0)
    model = json.loads((tmp_path / "out" / "schedule.json").read_text())["model"]
    assert "station_weight" not in model and "leg_weight" not in model

    runner.cfg.model.station_weight = 20
    runner.predict(T0)
    model = json.loads((tmp_path / "out" / "schedule.json").read_text())["model"]
    assert model["station_weight"] == 20 and model["leg_weight"] == 1
    assert "  same station x20 (durations), same leg x1 (transit)" in model_lines(model)
