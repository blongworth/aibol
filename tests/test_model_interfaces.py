"""The model layer: interfaces, per-run samplers and the factory.

The golden test pins every number `simulate()` produces for two fixed plans. It
was recorded before the model layer was refactored, so a refactor that changes a
single draw fails it. Re-record (only for an intended change in predictions) with
AIBOL_REGOLDEN=1 uv run pytest tests/test_model_interfaces.py
"""

import json
import math
import os
import random
import statistics
from datetime import UTC, datetime, timedelta
from pathlib import Path

from aibol.config import Config
from aibol.events.activities import Activity
from aibol.events.normalize import Normalizer
from aibol.events.visits import Leg
from aibol.model.base import (
    DurationModelLike,
    DurationRun,
    TowModelLike,
    TowRun,
    TransitModelLike,
    TransitRun,
    start_run,
)
from aibol.model.durations import APPROACH, OVERHEAD, DurationModel, Sample
from aibol.model.factory import ModelInputs, build_models
from aibol.model.recency import recency_weights
from aibol.model.tows import TowSample, TowSpeedModel
from aibol.model.transit import LegDraw, TransitModel
from aibol.plan.load import load_plan
from aibol.predict.simulate import StartState, simulate
from aibol.sources.stations import StationTable

ST = StationTable.packaged()
NORM = Normalizer.from_yaml()
NOW = datetime(2025, 1, 26, 12, 0, tzinfo=UTC)
WHOI = (41.5236, -70.6711)
GOLDEN = Path(__file__).parent / "data" / "simulate_golden.json"
N_RUNS = 100


def iso(minutes):
    return (NOW + timedelta(minutes=minutes)).isoformat()


def hist(name, minutes):
    return [
        Activity(name, "L4", NOW, NOW + timedelta(minutes=m), "logged", "complete", True)
        for m in minutes
    ]


def models():
    acts = hist("CTD", [30, 35, 40, 45, 50, 55, 60, 75]) + hist("Bongo Net", [10, 12, 15, 18, 20])
    d = DurationModel(acts, [], 5)
    d.samples[OVERHEAD] = [Sample(m, False, "inferred") for m in (0, 5, 10, 15, 20)]
    d.samples[APPROACH] = [Sample(m, False, "inferred") for m in (10, 15, 18, 20, 30)]
    legs = [Leg("x", "A", "B", s * 2, 120) for s in (6, 7, 8, 9, 10, 11, 12)]
    tows = TowSpeedModel([TowSample(s, 0, 0, False) for s in (3.5, 4.0, 4.4, 4.8, 5.2)])
    return d, TransitModel(legs, [], 5), tows


def plan_from(tmp_path, rows, arr):
    text = "station,event,latitude,longitude,expected_start,status,end_station,end_time\n"
    text += "".join(f"{r}\n" for r in rows)
    text += f"WHOI,Arrive,{WHOI[0]},{WHOI[1]},{iso(arr)},,,\n"
    p = tmp_path / "events.csv"
    p.write_text(text)
    return load_plan(p, ST, NORM, 2.0)


ROWS = [
    "L4,CTD,,,,,,",
    "L4,Bongo Net,,,,,,",
    "L6,Stingray,,,,,L7,",
    f"L8,CTD,,,{iso(20 * 60)},,,",
    "L9,CTD,,,,,,",
]


def on_station(tmp_path):
    """At L4 with a CTD running, a deadline that some runs cannot meet."""
    plan = plan_from(tmp_path, ROWS, 32 * 60)
    plan.rows[0].state = "in_progress"
    plan.rows[0].actual_start = NOW - timedelta(minutes=50)
    s = ST.lookup("L4")
    return plan, StartState(NOW, "L4", s.lat, s.lon, 0.2)


def in_transit(tmp_path):
    """Steaming from L3 toward L4 at 9 kn: the first leg is the active one."""
    plan = plan_from(tmp_path, ROWS, 30 * 60)
    a, b = ST.lookup("L3"), ST.lookup("L4")
    return plan, StartState(NOW, None, (a.lat + b.lat) / 2, (a.lon + b.lon) / 2, 9.0)


def record(events):
    out = []
    for e in events:
        r = {
            "id": e.id,
            "kind": e.kind,
            "starts": e.starts,
            "ends": e.ends,
            "notes": e.notes,
            "start_basis": e.start_basis,
            "end_basis": e.end_basis,
            "weights": e.weights,
            "fits_share": e.fits_share,
        }
        if e.tow is not None:
            r["tow"] = {
                "water_min": e.tow.water_min,
                "ended_by": e.tow.ended_by,
                "covered_nm": e.tow.covered_nm,
                "stop_lat": e.tow.stop_lat,
                "stop_lon": e.tow.stop_lon,
                "late": e.tow.late,
            }
        if e.deadline is not None:
            dl = e.deadline
            r["deadline"] = {
                "leave": dl.leave,
                "arrive": dl.arrive,
                "earliest": dl.earliest,
                "done": dl.done,
            }
        out.append(r)
    return out


def run_all(tmp_path):
    out = {}
    for name, scenario in (("on_station", on_station), ("in_transit", in_transit)):
        (tmp_path / name).mkdir()
        plan, start = scenario(tmp_path / name)
        d, tm, tows = models()
        out[name] = record(simulate(plan, start, d, tm, n_runs=N_RUNS, seed=7, tows=tows))
    # Round-trip through JSON so the comparison sees what the file holds.
    return json.loads(json.dumps(out))


def test_simulate_matches_golden(tmp_path):
    got = run_all(tmp_path)
    if os.environ.get("AIBOL_REGOLDEN"):
        GOLDEN.write_text(json.dumps(got, separators=(",", ":")) + "\n")
    want = json.loads(GOLDEN.read_text())
    assert got.keys() == want.keys()
    for name in want:
        assert [e["id"] for e in got[name]] == [e["id"] for e in want[name]]
        for g, w in zip(got[name], want[name], strict=True):
            assert g == w, f"{name}: event {w['id']} differs"


def test_golden_covers_the_cases(tmp_path):
    """The fixture exercises what the refactor touches; a weak fixture proves nothing."""
    want = json.loads(GOLDEN.read_text())
    for name in want:
        ids = {e["id"]: e for e in want[name]}
        assert ids["r3"]["tow"]["ended_by"]  # a tow with an end station
        assert any(w > 0 for w in ids["r4"]["weights"])  # an expected start moved a run
        assert ids["cruise-end"]["deadline"]["done"]  # a deadline pass ran
        assert 0 < min(e["fits_share"] for e in want[name] if e["fits_share"] is not None) < 1
    assert any("arrive-r1" == e["id"] for e in want["in_transit"])  # an active leg
    assert not any("arrive-r1" == e["id"] for e in want["on_station"])  # a running activity


# --- interfaces and per-run samplers ------------------------------------------


def test_models_satisfy_the_protocols():
    d, tm, tows = models()
    assert isinstance(d, DurationModelLike)
    assert isinstance(tm, TransitModelLike)
    assert isinstance(tows, TowModelLike)
    rng = random.Random(1)
    assert isinstance(d.start_run(rng), DurationRun)
    assert isinstance(tm.start_run(rng), TransitRun)
    assert isinstance(tows.start_run(rng), TowRun)


def test_start_run_draws_nothing():
    rng = random.Random(3)
    before = rng.getstate()
    d, tm, tows = models()
    run = start_run(rng, d, tm, tows)
    assert rng.getstate() == before
    assert run == start_run(rng, d, tm, tows)  # the same stateless samplers every run


def test_default_samplers_match_the_model_draws():
    d, tm, tows = models()
    run = start_run(random.Random(0), d, tm, tows)
    ctd = d.estimate("CTD")
    for draw, direct in (
        (lambda r: run.durations.draw(ctd, r), lambda r: ctd.draw(r)),
        (lambda r: run.durations.draw_remaining(ctd, r, 40), lambda r: ctd.draw_remaining(r, 40)),
        (lambda r: run.transit.leg(r, 12.0, 9.0, True), lambda r: tm.leg(r, 12.0, 9.0, True)),
        (lambda r: run.tows.draw(r), lambda r: tows.draw(r)),
    ):
        a, b = random.Random(5), random.Random(5)
        assert [draw(a) for _ in range(20)] == [direct(b) for _ in range(20)]


def test_transit_summary_keys():
    _, tm, _ = models()
    assert tm.summary() == {
        "legs": 7,
        "legs_current_cruise": 0,
        "median_kn": 9.0,
        "basis": "history",
        "legs_with_tow_left_out": 0,
        "n_eff_past": 7.0,
        "current_share": 0.0,
    }


# --- a model with per-run state -----------------------------------------------


class CruiseEffectTransit:
    """A stand-in transit model: each run draws one speed factor for all its legs."""

    def __init__(self, base: TransitModel):
        self.base = base
        self.has_history = base.has_history
        self.median_kn = base.median_kn
        self.streams: list[random.Random] = []

    def summary(self) -> dict:
        return self.base.summary()

    def start_run(self, rng):
        self.streams.append(rng)
        factor = rng.choice((0.25, 4.0))
        base = self.base

        class Run:
            def leg(self, rng, distance_nm, current_sog_kn=None, active=False, **stations):
                d = base.leg(rng, distance_nm, current_sog_kn, active, **stations)
                return LegDraw(d.minutes / factor, d.basis, d.note)

        return Run()


def test_per_run_state_is_shared_by_every_leg_of_a_run(tmp_path):
    plan, start = in_transit(tmp_path)
    d, tm, tows = models()
    stub = CruiseEffectTransit(tm)
    ev = {e.id: e for e in simulate(plan, start, d, stub, n_runs=300, seed=7, tows=tows)}

    def leg(dep, arr):
        return [math.log(a - b) for a, b in zip(ev[arr].starts, ev[dep].starts, strict=True)]

    l4_l6 = leg("depart-r2", "arrive-r3")
    l8_l9 = leg("depart-r4", "arrive-r5")
    home = leg("depart-r5", "cruise-end")
    assert statistics.correlation(l4_l6, l8_l9) > 0.95
    assert statistics.correlation(l4_l6, home) > 0.95  # the leg home shares the run's state


def test_deadline_runs_start_their_own_runs(tmp_path):
    plan, start = in_transit(tmp_path)
    d, tm, tows = models()
    stub = CruiseEffectTransit(tm)
    simulate(plan, start, d, stub, n_runs=50, seed=7, tows=tows)
    main, deadline = {id(r) for r in stub.streams[:50]}, {id(r) for r in stub.streams[50:]}
    assert len(stub.streams) == 100  # once per as-written run, once per deadline run
    assert len(main) == 1 and len(deadline) == 1 and main != deadline


# --- the factory ----------------------------------------------------------------


def test_factory_builds_what_the_callers_built_by_hand():
    acts = (
        hist("CTD", [30, 35, 40, 45, 50, 55, 60])
        + [
            Activity(
                "Sting Ray",
                "L4",
                NOW,
                NOW + timedelta(hours=3),
                "logged",
                "complete",
                True,
                tow=True,
                lat=41.0,
                lon=-70.9,
                end_lat=40.8,
                end_lon=-70.9,
            )
        ]
        * 5
    )
    old = [Leg("en712", "A", "B", s * 2, 120) for s in (7, 8, 9)]
    new = [Leg("en760", "A", "B", s * 2, 120) for s in (10, 11, 12)]
    starts = {"en712": datetime(2024, 1, 26, tzinfo=UTC), "en760": NOW}
    cfg = Config.model_validate({"thresholds": {"min_samples": 3}})
    inputs = ModelInputs(acts, [], old + new, starts, [], [], [])
    m = build_models(cfg, inputs, NOW)

    weights = recency_weights(starts, NOW, cfg.model.recency_half_life_y)
    th = cfg.thresholds
    transit = TransitModel(
        old + new,
        [],
        3,
        cfg.model.current_transit_weight,
        cfg.model.default_transit_kn,
        th.stopped_kn,
        th.max_speed_kn,
        weights,
    )
    tows = TowSpeedModel.build(
        acts,
        [],
        3,
        cfg.model.current_transit_weight,
        th.tow_speed_min_kn,
        th.tow_speed_max_kn,
        weights,
    )
    assert m.transit.summary() == transit.summary()
    assert m.transit.summary()["n_eff_past"] < 6  # the 2024 legs count about half
    assert m.tows.summary() == tows.summary() and m.tows.has_history
    assert (
        m.durations.estimate("CTD").summary()
        == DurationModel(acts, [], 3).estimate("CTD").summary()
    )
