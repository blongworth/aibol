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
from aibol.predict.schedule import iso as schedule_iso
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


# --- planned arrival as a deadline ------------------------------------------


def zulu(minutes):
    return schedule_iso(NOW + timedelta(minutes=minutes))


def transit_at(name, sog=10.0):
    s = ST.lookup(name)
    return StartState(NOW, None, s.lat, s.lon, sog)


def test_late_stations_skipped_nearby_one_kept(tmp_path):
    # From L4: L11 and back cannot fit in 8 h; L1, on the way to port, can.
    plan = plan_from(tmp_path, ["L11,CTD,,,,,,", "L1,CTD,,,,,,"], dep=False, arr=8 * 60)
    ev = by_id(run(plan, transit_at("L4")))
    assert ev["r1"].fits_share == 0 and ev["arrive-r1"].fits_share == 0
    assert ev["r2"].fits_share == 1 and ev["depart-r2"].fits_share == 1
    dl = ev["cruise-end"].deadline
    assert dl.done == [0, 200] and dl.n_runs == 200
    assert max(dl.arrive) <= 8 * 60
    assert med(dl.leave) == pytest.approx(med(dl.arrive) - (to("L1") - 2) / 10 * 60, abs=0.5)


def test_current_visit_kept(tmp_path):
    plan = plan_from(tmp_path, ["L2,CTD,,,,,,", "L1,CTD,,,,,,"], dep=False, arr=60)
    ev = by_id(run(plan, at("L2")))
    assert ev["r1"].fits_share == 1 and ev["r2"].fits_share == 0
    dl = ev["cruise-end"].deadline
    assert min(dl.earliest) > 60  # finishing L2 already misses the planned arrival
    assert dl.arrive == dl.earliest  # nothing after L2 is done


def test_no_planned_arrival_no_deadline(tmp_path):
    plan = plan_from(tmp_path, ["L1,CTD,,,,,,"], dep=False, arr=None)
    ev = by_id(run(plan, at("L1")))
    assert ev["cruise-end"].deadline is None and ev["r1"].fits_share is None
    plan = plan_from(tmp_path, ["L1,CTD,,,,,,"], dep=False, arr=False)
    assert all(e.fits_share is None for e in run(plan, at("L1")))


def test_deadline_leaves_the_as_written_times_alone(tmp_path):
    rows = ["L1,CTD,,,,,,", "L2,CTD,,,,,,", "L3,Stingray,,,,,L4,"]
    without = run(plan_from(tmp_path, rows, dep=False, arr=None), at("L1"))
    with_dl = run(plan_from(tmp_path, rows, dep=False, arr=3 * 60), at("L1"))
    assert [(e.id, e.starts, e.ends) for e in without] == [
        (e.id, e.starts, e.ends) for e in with_dl
    ]
    assert with_dl[-1].deadline is not None


def test_event_dropped_in_most_runs(tmp_path):
    rows = ["L1,CTD,,,,,,"]
    full = by_id(run(plan_from(tmp_path, rows, dep=False, arr=None), transit_at("L4")))
    cut = sorted(full["cruise-end"].starts)[60]  # about 30% of runs finish L1 by then
    plan = plan_from(tmp_path, rows, dep=False, arr=cut)
    ev = run(plan, transit_at("L4"))
    share = by_id(ev)["r1"].fits_share
    assert 0.1 < share < 0.5
    dl = schedule(plan, ev)["cruise_times"]["end"]["deadline"]
    assert dl["dropped"] == ["r1"] and dl["n_dropped"] == 1
    out = {e["id"]: e for e in schedule(plan, ev)["events"]}
    assert out["r1"]["fits_share"] == round(share, 3)


def test_leave_for_port_by(tmp_path):
    plan = plan_from(tmp_path, ["L11,CTD,,,,,,", "L1,CTD,,,,,,"], dep=False, arr=8 * 60)
    ev = run(plan, transit_at("L4"))
    dl = by_id(ev)["cruise-end"].deadline
    out = schedule(plan, ev)["cruise_times"]["end"]["deadline"]
    assert out["planned"] == zulu(8 * 60)
    assert out["leave_for_port"] == zulu(med(dl.leave)) and out["arrive"] == zulu(med(dl.arrive))
    assert out["on_time_share"] == 1.0 and out["can_meet"] is True
    assert out["dropped"] == ["r1"]


def test_deadline_cannot_be_met(tmp_path):
    # Straight to port from L4 takes ~5 h at 10 kn.
    plan = plan_from(tmp_path, ["L1,CTD,,,,,,"], dep=False, arr=60)
    ev = run(plan, transit_at("L4"))
    out = schedule(plan, ev)["cruise_times"]["end"]["deadline"]
    assert out["can_meet"] is False and out["on_time_share"] == 0
    assert out["dropped"] == ["r1"]


def test_deadline_data_and_none_without_a_planned_arrival(tmp_path):
    rows = ["L1,CTD,,,,,,", "L2,CTD,,,,,,"]
    plan = plan_from(tmp_path, rows, dep=False, arr=24 * 60)
    sched = schedule(plan, run(plan, at("L1")))
    assert all(e["fits_share"] is not None for e in sched["events"] if e["state"] != "done")
    assert sched["cruise_times"]["end"]["deadline"]["n_dropped"] == 0
    plan = plan_from(tmp_path, rows, dep=False, arr=None)
    sched = schedule(plan, run(plan, at("L1")))
    assert all(e["fits_share"] is None for e in sched["events"])
    assert sched["cruise_times"]["end"]["deadline"] is None
