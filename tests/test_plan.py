import os
from datetime import UTC, datetime, timedelta

import pytest

from aibol.events.normalize import Event, Normalizer
from aibol.events.visits import process_cruise
from aibol.plan.load import PlanWatcher, apply_status, load_plan
from aibol.plan.models import PlanError
from aibol.sources.stations import StationTable

ST = StationTable.packaged()
NORM = Normalizer.from_yaml()


def write(tmp_path, text, name="events.csv"):
    p = tmp_path / name
    p.write_text(text)
    return p


def load(p):
    return load_plan(p, ST, NORM, 2.0)


# --- list format ---------------------------------------------------------


def test_minimal_list(tmp_path):
    plan = load(write(tmp_path, "station,event\nL4,CTD\nL4,Bongo\nL5,CTD\n"))
    vs = plan.visits
    assert [v.station for v in vs] == ["L4", "L5"]
    assert [r.activity for r in vs[0].rows] == ["CTD", "Bongo Net"]
    assert [r.activity for r in vs[1].rows] == ["CTD"]


def test_station_revisited_is_two_visits(tmp_path):
    plan = load(write(tmp_path, "station,event\nL5,CTD\nL6,CTD\nL5,Bongo\n"))
    assert [v.station for v in plan.visits] == ["L5", "L6", "L5"]


# --- station and event resolution ----------------------------------------


def test_known_station_without_coordinates(tmp_path):
    plan = load(write(tmp_path, "station,event\nl5,CTD\n"))
    r = plan.rows[0]
    l5 = ST.lookup("L5")
    assert (r.station, r.lat, r.lon) == ("L5", l5.lat, l5.lon)


def test_unknown_station_without_coordinates_fails(tmp_path):
    with pytest.raises(PlanError) as e:
        load(write(tmp_path, "station,event\nL4,CTD\nGlider site,CTD\n"))
    assert e.value.errors == [
        "row 2 (line 3): station 'Glider site' is not in the station list; "
        "add latitude and longitude"
    ]


def test_unknown_station_with_coordinates(tmp_path):
    plan = load(write(tmp_path, "station,event,latitude,longitude\nX1,CTD,40.1,-70.5\n"))
    assert (plan.rows[0].station, plan.rows[0].lat) == ("X1", 40.1)


def test_conflicting_coordinates_kept_and_reported(tmp_path):
    l5 = ST.lookup("L5")
    plan = load(
        write(tmp_path, f"station,event,latitude,longitude\nL5,CTD,{l5.lat + 0.1},{l5.lon}\n")
    )
    assert plan.rows[0].lat == pytest.approx(l5.lat + 0.1)
    assert any("6.0 nm from the station list" in w for w in plan.warnings)


def test_known_event_mapped(tmp_path):
    plan = load(write(tmp_path, "station,event\nL4,ring net\n"))
    assert plan.rows[0].activity == "Ring Net" and plan.rows[0].mapped


def test_unknown_event_kept_and_reported(tmp_path):
    plan = load(write(tmp_path, "station,event,duration_min\nL4,Glider recovery,45\n"))
    r = plan.rows[0]
    assert (r.activity, r.mapped, r.duration_min) == ("Glider recovery", False, 45.0)
    assert any("'Glider recovery' is not in the mapping table" in w for w in plan.warnings)


# --- validation ----------------------------------------------------------


def test_invalid_duration(tmp_path):
    with pytest.raises(PlanError) as e:
        load(write(tmp_path, "station,event,duration_min\nL4,CTD,-30\n"))
    assert e.value.errors == ["row 1 (line 2): duration_min must be greater than 0 (got -30)"]


def test_missing_required_field(tmp_path):
    with pytest.raises(PlanError) as e:
        load(write(tmp_path, "station,event\nL4,CTD\nL5,\n"))
    assert e.value.errors == ["row 2 (line 3): event is missing"]


def test_row_ids_from_file_or_row_number(tmp_path):
    plan = load(write(tmp_path, "id,station,event\nea1,L4,CTD\n,L5,CTD\n"))
    assert [r.id for r in plan.rows] == ["ea1", "r2"]
    plan = load(write(tmp_path, "station,event\nL4,CTD\nL5,CTD\n"))
    assert [r.id for r in plan.rows] == ["r1", "r2"]


def test_duplicate_row_ids(tmp_path):
    with pytest.raises(PlanError) as e:
        load(write(tmp_path, "id,station,event\nea1,L4,CTD\nea1,L5,CTD\n"))
    assert e.value.errors == ["row 2 (line 3): id 'ea1' is also used by row 1"]


def test_missing_column(tmp_path):
    with pytest.raises(PlanError, match="missing column"):
        load(write(tmp_path, "station,activity\nL4,CTD\n"))


# --- reload ----------------------------------------------------------------


def bump(p):
    st = p.stat()
    os.utime(p, (st.st_atime, st.st_mtime + 2))


def test_station_added_on_reload(tmp_path):
    p = write(tmp_path, "station,event\nL4,CTD\nL6,CTD\n")
    w = PlanWatcher(p, ST, NORM, 2.0)
    assert w.check()
    p.write_text("station,event\nL4,CTD\nL5,CTD\nL6,CTD\n")
    bump(p)
    assert w.check()
    assert [v.station for v in w.plan.visits] == ["L4", "L5", "L6"]
    assert not w.check()  # unchanged file: no reload


def test_invalid_edit_keeps_previous_list(tmp_path):
    p = write(tmp_path, "station,event\nL4,CTD\n")
    w = PlanWatcher(p, ST, NORM, 2.0)
    w.check()
    p.write_text("station,event,duration_min\nL4,CTD,abc\n")
    bump(p)
    assert w.check()  # changed, so the errors get shown
    assert [r.station for r in w.plan.rows] == ["L4"]
    assert w.errors == ["row 1 (line 2): duration_min 'abc' is not a number"]


# --- done / skip -----------------------------------------------------------

T0 = datetime(2025, 1, 24, 10, tzinfo=UTC)


def ev(m, instrument, action, station):
    s = ST.lookup(station)
    return Event(T0 + timedelta(minutes=m), instrument, action, station, None, s.lat, s.lon)


def test_matched_from_event_log(tmp_path):
    plan = load(write(tmp_path, "station,event\nL4,CTD\nL4,Bongo\nL5,CTD\n"))
    log = process_cruise([ev(0, "CTD911", "deploy", "L4")], NORM, ST)
    apply_status(plan, log)
    assert [r.state for r in plan.rows] == ["in_progress", "pending", "pending"]
    log = process_cruise(
        [ev(0, "CTD911", "deploy", "L4"), ev(40, "Bongo Net", "deploy", "L4")], NORM, ST
    )
    apply_status(plan, log)
    assert [r.state for r in plan.rows] == ["done", "in_progress", "pending"]
    assert plan.rows[0].actual_start == T0
    assert [r.row for r in plan.pending()] == [2, 3]


def test_skipped_station(tmp_path):
    plan = load(
        write(tmp_path, "station,event,status\nL6,CTD,\nL7,CTD,skip\nL7,Bongo,skip\nL8,CTD,\n")
    )
    assert [r.station for r in plan.pending()] == ["L6", "L8"]


def test_status_done_overrides(tmp_path):
    plan = load(write(tmp_path, "station,event,status\nL4,CTD,done\nL5,CTD,\n"))
    apply_status(plan, process_cruise([], NORM, ST))
    assert [r.state for r in plan.rows] == ["done", "pending"]


def test_tow_rows_matched_from_event_log(tmp_path):
    plan = load(write(tmp_path, "station,event\nL11,CTD\nL11,Stingray\nL6,CTD\n"))
    l11, l6 = ST.lookup("L11"), ST.lookup("L6")

    def tow(m, action, s):
        return Event(T0 + timedelta(minutes=m), "Sting Ray", action, None, None, s.lat, s.lon)

    work = [ev(0, "CTD911", "deploy", "L11"), ev(60, "CTD911", "recover", "L11")]
    log = process_cruise([*work, tow(90, "deploy towed", l11)], NORM, ST)
    apply_status(plan, log)
    assert [r.state for r in plan.rows] == ["done", "in_progress", "pending"]
    assert plan.rows[1].actual_start == T0 + timedelta(minutes=90)
    log = process_cruise(
        [*work, tow(90, "deploy towed", l11), tow(570, "recover", l6)]
        + [ev(600, "CTD911", "deploy", "L6")],
        NORM,
        ST,
    )
    apply_status(plan, log)
    assert [r.state for r in plan.rows] == ["done", "done", "in_progress"]


def test_tow_from_another_station_does_not_match(tmp_path):
    plan = load(write(tmp_path, "station,event\nL8,Stingray\n"))
    l2 = ST.lookup("L2")
    log = process_cruise(
        [Event(T0, "Sting Ray", "deploy towed", None, None, l2.lat, l2.lon)], NORM, ST
    )
    apply_status(plan, log)
    assert plan.rows[0].state == "pending"


# --- 10.1 expected start ------------------------------------------------------


def test_expected_start_local_time(tmp_path):
    p = tmp_path / "events.csv"
    p.write_text(
        "station,event,expected_start\nL5,IKMT,2026-11-20 22:00\nL6,CTD,2026-11-21T04:00Z\n"
    )
    plan = load_plan(p, ST, NORM, 2.0, "America/New_York")
    assert plan.rows[0].expected_start == datetime(2026, 11, 21, 3, 0, tzinfo=UTC)
    assert plan.rows[1].expected_start == datetime(2026, 11, 21, 4, 0, tzinfo=UTC)


def test_expected_start_unreadable(tmp_path):
    p = tmp_path / "events.csv"
    p.write_text("station,event,expected_start\nL5,IKMT,tonight\n")
    with pytest.raises(PlanError) as e:
        load_plan(p, ST, NORM, 2.0, "America/New_York")
    assert "row 1" in e.value.errors[0] and "expected_start" in e.value.errors[0]


# --- tow rows -------------------------------------------------------------------


def test_tow_along_the_transect(tmp_path):
    plan = load(write(tmp_path, "station,event,end_station\nL1.5,Stingray,L4.5\n"))
    [r] = plan.rows
    l45 = ST.lookup("L4.5")
    assert r.tow and r.station == "L1.5" and r.end_station == "L4.5"
    assert (r.end_lat, r.end_lon) == (l45.lat, l45.lon)


def test_tow_ending_at_unlisted_point(tmp_path):
    plan = load(
        write(
            tmp_path,
            "station,event,end_station,end_latitude,end_longitude\nL1.5,Stingray,T1,40.5,-70.9\n",
        )
    )
    r = plan.rows[0]
    assert (r.end_station, r.end_lat, r.end_lon) == ("T1", 40.5, -70.9)


def test_adaptive_tow_stays_at_start(tmp_path):
    plan = load(write(tmp_path, "station,event,duration_min\nL8,Stingray,480\n"))
    v = plan.visits[0]
    assert v.rows[0].end_station is None
    l8 = ST.lookup("L8")
    assert v.end_position == (l8.lat, l8.lon)


def test_end_station_on_non_tow_row(tmp_path):
    with pytest.raises(PlanError) as e:
        load(write(tmp_path, "station,event,end_station\nL4,CTD,L5\n"))
    assert e.value.errors == [
        "row 1 (line 2): end_station is only for tows, and 'CTD' is not a tow"
    ]


def test_unknown_end_station_without_coordinates(tmp_path):
    with pytest.raises(PlanError) as e:
        load(write(tmp_path, "station,event,end_station\nL1.5,Stingray,T9\n"))
    assert "row 1" in e.value.errors[0] and "'T9'" in e.value.errors[0]


def test_tow_end_time_local(tmp_path):
    p = write(tmp_path, "station,event,end_station,end_time\nL8,Stingray,L1,2027-01-04 21:00\n")
    plan = load_plan(p, ST, NORM, 2.0, "America/New_York")
    assert plan.rows[0].end_time == datetime(2027, 1, 5, 2, 0, tzinfo=UTC)


def test_end_time_on_non_tow_row(tmp_path):
    with pytest.raises(PlanError) as e:
        load(write(tmp_path, "station,event,end_time\nL4,Bongo,2027-01-04 21:00\n"))
    assert "row 1" in e.value.errors[0] and "end_time" in e.value.errors[0]


def test_end_time_unreadable(tmp_path):
    with pytest.raises(PlanError) as e:
        load(write(tmp_path, "station,event,end_time\nL8,Stingray,dusk\n"))
    assert "end_time 'dusk'" in e.value.errors[0]


def test_tow_without_end_condition_warns(tmp_path):
    plan = load(write(tmp_path, "station,event\nL8,Stingray\n"))
    assert plan.rows[0].tow and not plan.rows[0].end_conditions
    assert any("has no estimate" in w for w in plan.warnings)


def test_station_work_then_tow(tmp_path):
    plan = load(
        write(
            tmp_path,
            "station,event,end_station\nL11,CTD,\nL11,Bongo,\nL11,Stingray,L6\nL6,CTD,\n",
        )
    )
    vs = plan.visits
    assert [v.station for v in vs] == ["L11", "L6"]
    assert [r.activity for r in vs[0].rows] == ["CTD", "Bongo Net", "Sting Ray"]
    l6 = ST.lookup("L6")
    assert vs[0].tow is not None and vs[0].end_position == (l6.lat, l6.lon)


def test_same_station_after_a_tow(tmp_path):
    plan = load(write(tmp_path, "station,event,duration_min\nL8,Stingray,480\nL8,CTD,\n"))
    assert [(v.station, [r.activity for r in v.rows]) for v in plan.visits] == [
        ("L8", ["Sting Ray"]),
        ("L8", ["CTD"]),
    ]


# --- cruise start and end ----------------------------------------------------

WHOI = "41.5236,-70.6711"


def cruise_list(rows, dep="2027-01-03 08:00", arr="2027-01-10 12:00"):
    return (
        "station,event,latitude,longitude,expected_start\n"
        f"WHOI,Depart,{WHOI},{dep}\n"
        + "".join(f"{r},,,\n" for r in rows)
        + f"WHOI,Arrive,{WHOI},{arr}\n"
    )


def test_cruise_rows_are_not_visits(tmp_path):
    plan = load(write(tmp_path, cruise_list(["L1,CTD", "L1,Bongo"])))
    assert [v.station for v in plan.visits] == ["L1"]
    assert plan.depart.cruise == "start" and plan.depart.row == 1
    assert plan.arrive.cruise == "end" and plan.arrive.row == 4
    assert plan.depart.expected_start == datetime(2027, 1, 3, 8, tzinfo=UTC)
    assert not plan.warnings


def test_list_without_cruise_rows(tmp_path):
    plan = load(write(tmp_path, "station,event\nL1,CTD\n"))
    assert plan.depart is None and plan.arrive is None


def test_arrive_in_the_middle(tmp_path):
    text = f"station,event,latitude,longitude\nWHOI,Arrive,{WHOI}\nL1,CTD,,\n"
    with pytest.raises(PlanError) as e:
        load(write(tmp_path, text))
    assert any("row 1" in x and "must be the last row" in x for x in e.value.errors)


def test_two_depart_rows(tmp_path):
    text = f"station,event,latitude,longitude\nWHOI,Depart,{WHOI}\nWHOI,Depart,{WHOI}\nL1,CTD,,\n"
    with pytest.raises(PlanError) as e:
        load(write(tmp_path, text))
    assert any("only one Depart row" in x for x in e.value.errors)


def test_arrival_before_departure(tmp_path):
    with pytest.raises(PlanError) as e:
        load(write(tmp_path, cruise_list(["L1,CTD"], arr="2027-01-02 12:00")))
    assert any(
        "planned arrival 2027-01-02 12:00Z is not after the planned departure 2027-01-03 08:00Z"
        in x
        for x in e.value.errors
    )


def test_arrive_without_planned_time(tmp_path):
    plan = load(write(tmp_path, cruise_list(["L1,CTD"], arr="")))
    assert plan.arrive is not None
    assert any("so the cruise has no planned end" in w for w in plan.warnings)


def test_duration_on_cruise_row(tmp_path):
    text = "station,event,latitude,longitude,duration_min\nWHOI,Depart,41.5,-70.6,30\nL1,CTD,,,\n"
    with pytest.raises(PlanError) as e:
        load(write(tmp_path, text))
    assert any("duration_min cannot be set on a 'Depart' row" in x for x in e.value.errors)


def test_unknown_port_without_coordinates(tmp_path):
    with pytest.raises(PlanError) as e:
        load(write(tmp_path, "station,event\nWHOI,Depart\nL1,CTD\n"))
    assert any("'WHOI' is not in the station list" in x for x in e.value.errors)


def _track(points):
    from aibol.events.track import Fix, Track

    return Track([Fix(T0 + timedelta(minutes=m), lat, lon) for m, lat, lon in points])


def test_ship_leaves_the_dock(tmp_path):
    plan = load(write(tmp_path, cruise_list(["L1,CTD"])))
    track = _track([(m, 41.5236, -70.6711) for m in range(0, 45, 5)] + [(45, 41.45, -70.65)])
    apply_status(plan, process_cruise([], NORM, ST), 1.0, track)
    assert plan.depart.state == "done"
    assert plan.depart.actual_start == T0 + timedelta(minutes=45)
    assert plan.arrive.state == "pending"


def test_departure_before_the_track_window(tmp_path):
    plan = load(write(tmp_path, cruise_list(["L1,CTD"])))
    track = _track([(m, 41.19, -70.88) for m in range(0, 30, 5)])
    log = process_cruise([ev(0, "CTD911", "deploy", "L1")], NORM, ST)
    apply_status(plan, log, 1.0, track)
    assert plan.depart.state == "done" and plan.depart.actual_start is None


def test_still_in_port(tmp_path):
    plan = load(write(tmp_path, cruise_list(["L1,CTD"])))
    track = _track([(m, 41.5236, -70.6711) for m in range(0, 30, 5)])
    apply_status(plan, process_cruise([], NORM, ST), 1.0, track)
    assert plan.depart.state == "pending"


def test_track_gap_at_the_port_edge_is_not_a_departure(tmp_path):
    plan = load(write(tmp_path, cruise_list(["L1,CTD"])))
    track = _track([(m, 41.5236, -70.6711) for m in range(0, 30, 5)] + [(90, 41.45, -70.65)])
    apply_status(plan, process_cruise([], NORM, ST), 1.0, track)
    assert plan.depart.state == "pending" and plan.depart.actual_start is None


def test_track_gap_falls_back_to_the_event_log(tmp_path):
    plan = load(write(tmp_path, cruise_list(["L1,CTD"])))
    track = _track([(m, 41.5236, -70.6711) for m in range(0, 30, 5)] + [(90, 41.19, -70.88)])
    log = process_cruise([ev(95, "CTD911", "deploy", "L1")], NORM, ST)
    apply_status(plan, log, 1.0, track)
    assert plan.depart.state == "done" and plan.depart.actual_start is None


def test_return_to_port_keeps_the_departure(tmp_path):
    plan = load(write(tmp_path, cruise_list(["L1,CTD"])))
    port = (41.5236, -70.6711)
    track = _track(
        [(m, *port) for m in range(0, 30, 5)]
        + [(30, 41.45, -70.65), (35, 41.40, -70.64)]
        + [(m, *port) for m in range(40, 60, 5)]
    )
    apply_status(plan, process_cruise([], NORM, ST), 1.0, track)
    assert plan.depart.state == "done"
    assert plan.depart.actual_start == T0 + timedelta(minutes=30)
