"""Tows in the simulation: ship time, end conditions, end position, tows in progress."""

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
from aibol.predict.simulate import StartState, simulate
from aibol.sources.stations import StationTable

ST = StationTable.packaged()
NORM = Normalizer.from_yaml()
NOW = datetime(2025, 1, 26, 12, 0, tzinfo=UTC)
TOWS = TowSpeedModel([TowSample(4.4, 0, 0, False)] * 5)  # every run tows at 4.4 kn


def hist(name, minutes):
    return [
        Activity(name, "L4", NOW, NOW + timedelta(minutes=m), "logged", "complete", True)
        for m in minutes
    ]


def models():
    d = DurationModel(hist("CTD", [30, 35, 40, 45, 50, 55, 60]), [], 5)
    d.samples[OVERHEAD] = [Sample(m, False, "inferred") for m in (10, 10, 10, 10, 10)]
    d.samples[APPROACH] = [Sample(m, False, "inferred") for m in (20, 20, 20, 20, 20)]
    return d, TransitModel([Leg("x", "A", "B", 20, 120)] * 5, [], 5)  # 10 kn


def plan_from(tmp_path, text):
    p = tmp_path / "events.csv"
    p.write_text(text)
    return load_plan(p, ST, NORM, 2.0)


def at(name, sog=0.0):
    s = ST.lookup(name)
    return StartState(NOW, name, s.lat, s.lon, sog)


def run(plan, start, tows=TOWS, n=200):
    d, tm = models()
    return {e.id: e for e in simulate(plan, start, d, tm, n_runs=n, tows=tows)}


def med(xs):
    return sorted(xs)[len(xs) // 2]


def iso(minutes):
    return (NOW + timedelta(minutes=minutes)).isoformat()


def nm(a, b):
    a, b = ST.lookup(a), ST.lookup(b)
    return distance_nm(a.lat, a.lon, b.lat, b.lon)


def test_tow_ends_at_its_station(tmp_path):
    plan = plan_from(tmp_path, "station,event,end_station\nL11,Stingray,L6\nL6,CTD,\n")
    ev = run(plan, at("L11"))
    tow = ev["r1"]
    water = nm("L11", "L6") / 4.4 * 60  # ~480 min
    assert water == pytest.approx(482, abs=5)
    assert med(tow.starts) == 0  # tow-only visit: deployment starts at once
    assert med(tow.ends) == pytest.approx(30 + water + 30)
    assert set(tow.tow.ended_by) == {"station"}
    assert tow.end_basis == "history"
    # Next row is at the end station: no transit before it.
    assert med(ev["arrive-r2"].starts) == pytest.approx(med(tow.ends))


def test_station_after_a_tow(tmp_path):
    plan = plan_from(
        tmp_path, "station,event,end_station,duration_min\nL1.5,Stingray,,480\nL2,CTD,,\n"
    )
    ev = run(plan, at("L1.5"))
    assert med(ev["r1"].ends) == 540  # 30 + 480 + 30: 13:00 deploy -> 22:00
    assert min(ev["arrive-r2"].starts) >= 540
    assert ev["r1"].end_basis == "plan-based"


def test_transit_after_a_transect_tow_starts_at_its_end(tmp_path):
    plan = plan_from(tmp_path, "station,event,end_station\nL1.5,Stingray,L4.5\nL2,CTD,\n")
    ev = run(plan, at("L1.5"))
    leg = med(ev["arrive-r2"].starts) - med(ev["r1"].ends)
    assert leg == pytest.approx((nm("L4.5", "L2") - 2) / 10 * 60, abs=1)


def test_time_limit_reached_first(tmp_path):
    # In the water at NOW+30; end_time 840 min later; L8 -> L1 is ~63 nm (~855 min).
    plan = plan_from(
        tmp_path, f"station,event,end_station,end_time\nL8,Stingray,L1,{iso(870)}\nL3,CTD,\n"
    )
    ev = run(plan, at("L8"))
    tow = ev["r1"].tow
    assert med(tow.water_min) == pytest.approx(840)
    assert set(tow.ended_by) == {"time"}
    assert ev["r1"].end_basis == "manual"
    # Stopped 4.4 kn * 14 h = 61.6 nm along the line, short of L1.
    l8, l1 = ST.lookup("L8"), ST.lookup("L1")
    stop = (tow.stop_lat[0], tow.stop_lon[0])
    assert distance_nm(l8.lat, l8.lon, *stop) == pytest.approx(61.6, abs=0.1)
    assert distance_nm(*stop, l1.lat, l1.lon) > 1


def test_transit_from_a_tow_stopped_short(tmp_path):
    # Stop 40 nm from L8 toward L1, then go to L3.
    water = 40 / 4.4 * 60
    plan = plan_from(
        tmp_path,
        f"station,event,end_station,end_time\nL8,Stingray,L1,{iso(30 + water)}\nL3,CTD,\n",
    )
    ev = run(plan, at("L8"))
    l8, l1, l3 = ST.lookup("L8"), ST.lookup("L1"), ST.lookup("L3")
    stop = along(l8.lat, l8.lon, l1.lat, l1.lon, 40)
    leg = med(ev["arrive-r2"].starts) - med(ev["r1"].ends)
    # Off the station circles: only L3's circle is subtracted.
    assert leg == pytest.approx((distance_nm(*stop, l3.lat, l3.lon) - 1) / 10 * 60, abs=1)


def test_station_reached_before_planned_length(tmp_path):
    plan = plan_from(tmp_path, "station,event,end_station,duration_min\nL11,Stingray,L6,600\n")
    ev = run(plan, at("L11"))
    assert med(ev["r1"].tow.water_min) == pytest.approx(nm("L11", "L6") / 4.4 * 60)
    assert set(ev["r1"].tow.ended_by) == {"station"}
    assert ev["r1"].end_basis == "plan-based"


def test_deployed_after_its_end_time(tmp_path):
    plan = plan_from(tmp_path, f"station,event,end_time\nL8,Stingray,{iso(-60)}\n")
    ev = run(plan, at("L8"))
    assert med(ev["r1"].tow.water_min) == 0
    assert med(ev["r1"].ends) == 60  # allowances only
    assert any("after the planned end time" in n for n in ev["r1"].notes)


def test_tow_with_no_end_condition(tmp_path):
    plan = plan_from(tmp_path, "station,event\nL8,Stingray\nL8,CTD\n")
    ev = run(plan, at("L8"))
    assert ev["r1"].end_basis == "no-estimate"
    assert any("no estimate" in n for n in ev["r1"].notes)
    assert med(ev["r1"].tow.water_min) == 0


def test_station_only_tow_without_speed_history(tmp_path):
    plan = plan_from(tmp_path, "station,event,end_station\nL11,Stingray,L6\n")
    ev = run(plan, at("L11"), tows=TowSpeedModel())
    assert ev["r1"].end_basis == "no-estimate"
    assert any("no tow speed history" in n for n in ev["r1"].notes)


def test_no_speed_note_only_without_speed_history(tmp_path):
    plan = plan_from(tmp_path, "station,event,end_station\nL11,Stingray,L6\n")
    ev = run(plan, StartState(NOW, None, None, None, None))  # no ship position: no-estimate
    assert ev["r1"].end_basis == "no-estimate"
    assert not any("tow speed" in n for n in ev["r1"].notes)


def test_tow_only_visit_has_no_approach(tmp_path):
    plan = plan_from(tmp_path, "station,event,duration_min\nL4,CTD,\nL5,Stingray,120\n")
    ev = run(plan, at("L4"))
    assert ev["arrive-r2"].starts == ev["r2"].starts  # deployment starts on arrival


def test_tow_replaces_station_overhead(tmp_path):
    plan = plan_from(tmp_path, "station,event,duration_min\nL11,CTD,\nL11,Stingray,120\n")
    ev = run(plan, at("L11"))
    assert ev["r2"].starts == ev["r1"].ends  # no overhead between the cast and deployment
    assert ev["depart-r2"].starts == ev["r2"].ends  # nor after the tow


def test_same_station_after_a_tow_is_a_new_visit(tmp_path):
    plan = plan_from(tmp_path, "station,event,duration_min\nL8,Stingray,480\nL8,CTD,\n")
    ev = run(plan, at("L8"))
    assert "arrive-r2" in ev
    assert med(ev["arrive-r2"].starts) == med(ev["r1"].ends)  # still at L8: no transit


def test_expected_start_still_moves_a_tow(tmp_path):
    plan = plan_from(
        tmp_path, f"station,event,duration_min,expected_start\nL8,Stingray,480,{iso(24 * 60)}\n"
    )
    ev = run(plan, at("L8"))
    assert med(ev["r1"].starts) == 24 * 60
    assert ev["r1"].start_basis == "manual"


# --- tows in progress -----------------------------------------------------------


def in_progress(plan, minutes_ago):
    r = plan.rows[0]
    r.state, r.actual_start = "in_progress", NOW - timedelta(minutes=minutes_ago)


def test_planned_tow_running(tmp_path):
    plan = plan_from(tmp_path, "station,event,duration_min\nL8,Stingray,480\nL9,CTD,\n")
    in_progress(plan, 300)
    l8 = ST.lookup("L8")
    ev = run(plan, StartState(NOW, None, l8.lat + 0.1, l8.lon, 4.0))
    assert "arrive-r1" not in ev  # under way: no transit to its start
    assert med(ev["r1"].ends) == pytest.approx(180 + 30)
    assert min(ev["arrive-r2"].starts) >= 210


def test_tow_past_its_planned_length(tmp_path):
    plan = plan_from(tmp_path, "station,event,duration_min\nL8,Stingray,480\n")
    in_progress(plan, 500)
    l8 = ST.lookup("L8")
    ev = run(plan, StartState(NOW, None, l8.lat, l8.lon, 4.0))
    assert med(ev["r1"].ends) == pytest.approx(30)  # recovery from now, never in the past


def test_end_time_comes_first_under_way(tmp_path):
    # Ship 30 nm short of L1 (~409 min at 4.4 kn); end time 180 min from now.
    l8, l1 = ST.lookup("L8"), ST.lookup("L1")
    here = along(l1.lat, l1.lon, l8.lat, l8.lon, 30)
    plan = plan_from(
        tmp_path, f"station,event,end_station,end_time\nL8,Stingray,L1,{iso(180)}\nL3,CTD,\n"
    )
    in_progress(plan, 300)
    ev = run(plan, StartState(NOW, None, *here, 4.4))
    tow = ev["r1"].tow
    assert med(tow.water_min) == pytest.approx(180)
    assert set(tow.ended_by) == {"time"}
    assert med(ev["r1"].ends) == pytest.approx(210)
    # Advanced from the live position 13.2 nm along the line toward L1.
    stop = (tow.stop_lat[0], tow.stop_lon[0])
    assert distance_nm(*here, *stop) == pytest.approx(13.2, abs=0.1)
    assert distance_nm(*stop, l1.lat, l1.lon) == pytest.approx(16.8, abs=0.1)


# --- the schedule data file ------------------------------------------------------


def schedule_of(plan, events):
    from aibol.predict.schedule import ScheduleInputs, SourceInfo, build_schedule

    fresh = {"ship": SourceInfo("fresh", 30), "elog": SourceInfo("fresh", 30)}
    sched = build_schedule(
        ScheduleInputs(NOW, "t", 3, "America/New_York", plan, [], list(events), fresh)
    )
    return {e["id"]: e for e in sched["events"]}


def test_data_file_tow_reaching_its_station(tmp_path):
    plan = plan_from(tmp_path, "station,event,end_station\nL1.5,Stingray,L4.5\nL2,CTD,\n")
    ev = run(plan, at("L1.5"))
    tow = schedule_of(plan, ev.values())["r1"]["tow"]
    l45 = ST.lookup("L4.5")
    assert tow["start_station"] == "L1.5" and tow["end_station"] == "L4.5"
    assert tow["ended_by"] == "station" and tow["reaches_end_station"]
    assert tow["ended_by_share"] == {"station": 1.0}
    assert (tow["stop_lat"], tow["stop_lon"]) == (round(l45.lat, 4), round(l45.lon, 4))
    assert tow["deploy_min"] == 30 and tow["recover_min"] == 30
    assert tow["in_water"] == "2025-01-26T12:30:00Z"
    assert tow["planned_end_time"] is None and tow["planned_length_min"] is None


def test_data_file_tow_stopping_on_time(tmp_path):
    water = 40 / 4.4 * 60
    end = (NOW + timedelta(minutes=30 + water)).replace(microsecond=0)
    plan = plan_from(
        tmp_path,
        f"station,event,end_station,end_time\nL8,Stingray,L1,{end.isoformat()}\n",
    )
    ev = run(plan, at("L8"))
    e = schedule_of(plan, ev.values())["r1"]
    tow = e["tow"]
    assert tow["ended_by"] == "time" and not tow["reaches_end_station"]
    assert tow["planned_end_time"] == end.isoformat().replace("+00:00", "Z")
    assert tow["covered_nm"] == pytest.approx(40, abs=0.1)
    l8 = ST.lookup("L8")
    stop = (tow["stop_lat"], tow["stop_lon"])
    assert distance_nm(l8.lat, l8.lon, *stop) == pytest.approx(40, abs=0.1)
    out = datetime.fromisoformat(tow["out_of_water"])
    assert datetime.fromisoformat(e["end"]) - out == timedelta(minutes=30)  # recovery follows
    assert e["end_label"] == "manual"


def test_data_file_done_tow_keeps_its_plan(tmp_path):
    plan = plan_from(tmp_path, "station,event,end_station,status\nL1.5,Stingray,L4.5,done\n")
    e = schedule_of(plan, [])["r1"]
    assert e["tow"]["end_station"] == "L4.5"
