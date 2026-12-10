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
