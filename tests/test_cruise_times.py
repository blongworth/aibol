"""Cruise start and end: the departure floor, the return to port, lateness, schedule.json."""

from datetime import UTC, datetime, timedelta

import pytest

from aibol.events.activities import Activity
from aibol.events.normalize import Normalizer
from aibol.events.visits import Leg
from aibol.geo import along, distance_nm
from aibol.model.durations import APPROACH, OVERHEAD, DurationModel, Sample
from aibol.model.tows import TowSample, TowSpeedModel
from aibol.model.transit import TransitModel
from aibol.plan.load import load_plan
from aibol.predict.schedule import ScheduleInputs, SourceInfo, build_schedule
from aibol.predict.simulate import StartState, simulate
from aibol.sources.stations import StationTable

ST = StationTable.packaged()
NORM = Normalizer.from_yaml()
NOW = datetime(2025, 1, 26, 12, 0, tzinfo=UTC)
WHOI = (41.5236, -70.6711)
TOWS = TowSpeedModel([TowSample(4.4, 0, 0, False)] * 5)


def models():
    acts = [
        Activity("CTD", "L4", NOW, NOW + timedelta(minutes=m), "logged", "complete", True)
        for m in (30, 35, 40, 45, 50, 55, 60)
    ]
    d = DurationModel(acts, [], 5)
    d.samples[OVERHEAD] = [Sample(10, False, "inferred")] * 5
    d.samples[APPROACH] = [Sample(20, False, "inferred")] * 5
    return d, TransitModel([Leg("x", "A", "B", 20, 120)] * 5, [], 5)  # 10 kn


def iso(minutes):
    return (NOW + timedelta(minutes=minutes)).isoformat()


def plan_from(tmp_path, rows, dep=None, arr=None, dep_status=""):
    text = "station,event,latitude,longitude,expected_start,status,end_station,end_time\n"
    if dep is not False:
        text += (
            f"WHOI,Depart,{WHOI[0]},{WHOI[1]},{'' if dep is None else iso(dep)},{dep_status},,\n"
        )
    text += "".join(f"{r}\n" for r in rows)
    if arr is not False:
        text += f"WHOI,Arrive,{WHOI[0]},{WHOI[1]},{'' if arr is None else iso(arr)},,,\n"
    p = tmp_path / "events.csv"
    p.write_text(text)
    return load_plan(p, ST, NORM, 2.0)


def at(name, sog=0.0):
    s = ST.lookup(name)
    return StartState(NOW, name, s.lat, s.lon, sog)


def in_port():
    return StartState(NOW, None, *WHOI, 0.0)


def run(plan, start, n=200):
    d, tm = models()
    return simulate(plan, start, d, tm, n_runs=n, tows=TOWS)


def by_id(events):
    return {e.id: e for e in events}


def med(xs):
    return sorted(xs)[len(xs) // 2]


def to(name, frm=WHOI):
    s = ST.lookup(name)
    return distance_nm(*frm, s.lat, s.lon)


def schedule(plan, events, round_min=5):
    return build_schedule(
        ScheduleInputs(
            NOW,
            "test",
            3,
            "America/New_York",
            plan,
            [],
            events,
            {"ship": SourceInfo("fresh", 30), "elog": SourceInfo("fresh", 30)},
            round_min=round_min,
        )
    )


# --- start from the planned departure ---------------------------------------


def test_before_sailing(tmp_path):
    plan = plan_from(tmp_path, ["L1,CTD,,,,,,"], dep=20 * 60, arr=False)
    ev = run(plan, in_port())
    assert [e.kind for e in ev][:2] == ["cruise-start", "arrive"]
    assert set(ev[0].starts) == {20 * 60}
    arrive = by_id(ev)["arrive-r2"]
    assert med(arrive.starts) == pytest.approx(20 * 60 + (to("L1") - 1) / 10 * 60, abs=0.5)
    assert arrive.start_basis == "history"


def test_departure_delayed(tmp_path):
    plan = plan_from(tmp_path, ["L1,CTD,,,,,,"], dep=-60, arr=False)
    ev = by_id(run(plan, in_port()))
    assert set(ev["cruise-start"].starts) == {0}
    assert "departure is later than planned" in ev["cruise-start"].notes
    assert med(ev["arrive-r2"].starts) == pytest.approx((to("L1") - 1) / 10 * 60, abs=0.5)


def test_departure_without_ship_position_starts_from_port(tmp_path):
    plan = plan_from(tmp_path, ["L1,CTD,,,,,,"], dep=60, arr=False)
    ev = by_id(run(plan, StartState(NOW, None, None, None, None)))
    assert ev["arrive-r2"].start_basis == "history"
    assert med(ev["arrive-r2"].starts) == pytest.approx(60 + (to("L1") - 1) / 10 * 60, abs=0.5)


# --- predicted cruise end ----------------------------------------------------


def test_return_after_the_last_station(tmp_path):
    plan = plan_from(tmp_path, ["L1,CTD,,,,,,"], dep=False)
    ev = by_id(run(plan, at("L1")))
    end = ev["cruise-end"]
    # Leaving L1's circle and stopping at the port's: both circles off the leg.
    leg = (to("L1") - 2) / 10 * 60
    assert med(end.starts) == pytest.approx(med(ev["depart-r1"].starts) + leg, abs=0.5)
    assert end.start_basis == "history" and end.station == "WHOI"


def test_last_event_is_a_tow(tmp_path):
    water = 40 / 4.4 * 60
    plan = plan_from(tmp_path, [f"L8,Stingray,,,,,L1,{iso(30 + water)}"], dep=False)
    ev = by_id(run(plan, at("L8")))
    l8, l1 = ST.lookup("L8"), ST.lookup("L1")
    stop = along(l8.lat, l8.lon, l1.lat, l1.lon, 40)
    leg = (distance_nm(*stop, *WHOI) - 1) / 10 * 60  # off the station circles
    assert med(ev["cruise-end"].starts) - med(ev["r1"].ends) == pytest.approx(leg, abs=1)


def test_nothing_left_but_the_return(tmp_path):
    plan = plan_from(tmp_path, ["L1,CTD,,,,done,,"], dep=False)
    ev = run(plan, at("L1", sog=0.0))
    assert [e.kind for e in ev] == ["cruise-end"]
    assert med(ev[0].starts) == pytest.approx((to("L1") - 1) / 10 * 60, abs=0.5)


def test_cruise_end_interval_gated(tmp_path):
    p = tmp_path / "events.csv"
    p.write_text(
        "station,event,duration_min,latitude,longitude\n"
        f"L1,Glider recovery,60,,\nWHOI,Arrive,,{WHOI[0]},{WHOI[1]}\n"
    )
    plan = load_plan(p, ST, NORM, 2.0)
    ev = run(plan, at("L1"))
    assert ev[-1].kind == "cruise-end" and ev[-1].end_basis == "plan-based"
    end = schedule(plan, ev)["cruise_times"]["end"]
    assert end["label"] == "plan-based" and end["start_p10"] is None


# --- late against the planned end ----------------------------------------------


def test_running_late(tmp_path):
    plan = plan_from(tmp_path, ["L1,CTD,,,,,,"], dep=False, arr=60)
    ev = run(plan, at("L1"))
    pred = med(ev[-1].starts)
    end = schedule(plan, ev)["cruise_times"]["end"]
    assert end["late"] is True and end["late_share"] == 1.0
    assert end["late_min"] == round(pred - 60)
    assert end["planned"] == iso(60).replace("+00:00", "Z")


def test_on_time(tmp_path):
    plan = plan_from(tmp_path, ["L1,CTD,,,,,,"], dep=False, arr=48 * 60)
    end = schedule(plan, run(plan, at("L1")))["cruise_times"]["end"]
    assert end["late"] is False and end["late_share"] == 0.0 and end["late_min"] < 0


def test_late_within_rounding_is_not_flagged(tmp_path):
    plan = plan_from(tmp_path, ["L1,CTD,,,,,,"], dep=False, arr=10)
    ev = run(plan, at("L1"))
    planned = med(ev[-1].starts) - 3
    plan.arrive.expected_start = NOW + timedelta(minutes=planned)
    end = schedule(plan, ev, round_min=5)["cruise_times"]["end"]
    assert end["late"] is False and end["late_min"] == 3


# --- schedule.json -------------------------------------------------------------


def test_cruise_block(tmp_path):
    plan = plan_from(tmp_path, ["L1,CTD,,,,,,"], dep=-600, arr=48 * 60, dep_status="done")
    plan.depart.actual_start = NOW - timedelta(hours=9)
    ev = run(plan, at("L1"))
    sched = schedule(plan, ev)
    start, end = sched["cruise_times"]["start"], sched["cruise_times"]["end"]
    assert start["station"] == "WHOI" and start["departed"] is True
    assert start["actual"] == (NOW - timedelta(hours=9)).isoformat().replace("+00:00", "Z")
    assert end["start"] and end["start_p10"] and end["start_p90"] and end["label"] is None
    kinds = [e["kind"] for e in sched["events"]]
    assert kinds[0] == "cruise-start" and kinds[-1] == "cruise-end"


def test_pending_departure_has_no_range(tmp_path):
    plan = plan_from(tmp_path, ["L1,CTD,,,,,,"], dep=60, arr=False)
    sched = schedule(plan, run(plan, in_port()))
    first = sched["events"][0]
    assert first["kind"] == "cruise-start" and first["start_p10"] is None
    assert sched["cruise_times"]["start"]["departed"] is False
    assert sched["cruise_times"]["end"] is None


def test_no_cruise_rows(tmp_path):
    plan = plan_from(tmp_path, ["L1,CTD,,,,,,"], dep=False, arr=False)
    sched = schedule(plan, run(plan, at("L1")))
    assert sched["cruise_times"] == {"start": None, "end": None}
    assert not [e for e in sched["events"] if e["kind"].startswith("cruise")]


# --- lists without cruise rows predict as before ---------------------------------


def test_cruise_rows_do_not_change_the_rest(tmp_path):
    rows = ["L1,CTD,,,,,,", "L2,CTD,,,,,,", "L3,Stingray,,,,,L4,"]
    base = {e.id: e.starts for e in run(plan_from(tmp_path, rows, dep=False, arr=False), at("L1"))}
    with_rows = run(plan_from(tmp_path, rows, dep=-600, arr=48 * 60, dep_status="done"), at("L1"))
    # Row ids shift by one with the Depart row first; compare in order.
    rest = [e.starts for e in with_rows if not e.kind.startswith("cruise")]
    assert rest == list(base.values())
