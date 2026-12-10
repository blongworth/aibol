import json
import os
from datetime import UTC, datetime, timedelta

from aibol.config import Config
from aibol.events.track import Fix, Track
from aibol.predict.runner import Runner
from aibol.sources.elog import CsvEventSource
from aibol.sources.ship import ShipState
from aibol.sources.stations import StationTable

ST = StationTable.packaged()
L4 = ST.lookup("L4")
T0 = datetime(2025, 1, 26, 12, 0, tzinfo=UTC)


class FakeShip:
    """Stands in for ShipMonitor: the ship sits at L4."""

    def __init__(self):
        self.state = ShipState("unavailable")
        self.polls = 0

    def poll(self, now):
        self.polls += 1
        fixes = [Fix(now - timedelta(minutes=m), L4.lat, L4.lon, 0.2) for m in range(30, -1, -1)]
        self.state = ShipState("fresh", now, L4.lat, L4.lon, 0.0, 0.2, 0.2, 0.0, track=Track(fixes))
        return self.state


def bump(p):
    st = p.stat()
    os.utime(p, (st.st_atime, st.st_mtime + 2))


def setup(tmp_path):
    plan = tmp_path / "events.csv"
    plan.write_text("station,event\nL4,CTD\nL4,Bongo\nL5,CTD\n")
    elog = tmp_path / "elog.csv"
    elog.write_text(
        "time,instrument,action,station\n"
        f"{(T0 - timedelta(minutes=80)).isoformat()},CTD911,deploy,L4\n"
        f"{(T0 - timedelta(minutes=20)).isoformat()},Bongo Net,deploy,L4\n"
    )
    cfg = Config.model_validate(
        {
            "cruise": "test1",
            "paths": {
                "plan": str(plan),
                "out": str(tmp_path / "out"),
                "history": str(tmp_path / "h"),
            },
            "run": {"predict_every_s": 300},
            "model": {"n_runs": 200},
        }
    )
    runner = Runner(
        cfg, ship=FakeShip(), events=CsvEventSource(path=elog), history={}, log=lambda *a: None
    )
    return runner, elog


def test_new_recover_event_triggers_new_schedule(tmp_path):
    runner, elog = setup(tmp_path)
    assert runner.step(T0)  # first cycle always predicts
    out = tmp_path / "out" / "schedule.json"
    first = json.loads(out.read_text())
    states = {e["id"]: e["state"] for e in first["events"]}
    assert states["r1"] == "done" and states["r2"] == "in_progress"
    assert first["current"]["station"] == "L4"
    assert first["current"]["activity"] == "Bongo Net"

    assert not runner.step(T0 + timedelta(seconds=60))  # nothing new, not due yet

    with elog.open("a") as f:
        f.write(f"{(T0 + timedelta(minutes=2)).isoformat()},Bongo Net,recover,L4\n")
    bump(elog)
    assert runner.step(T0 + timedelta(seconds=120))  # within one poll interval
    second = json.loads(out.read_text())
    states = {e["id"]: e["state"] for e in second["events"]}
    assert states["r2"] == "done"
    assert second["generated_at"] == "2025-01-26T12:02:00Z"
    assert second["sources"]["elog"]["status"] == "fresh"
    assert second["sources"]["history"]["status"] == "unavailable"


def test_predicts_on_timer_without_new_data(tmp_path):
    runner, _ = setup(tmp_path)
    runner.step(T0)
    assert runner.step(T0 + timedelta(seconds=301))


def test_invalid_plan_edit_is_reported_and_old_list_kept(tmp_path):
    runner, _ = setup(tmp_path)
    runner.step(T0)
    p = tmp_path / "events.csv"
    p.write_text("station,event,duration_min\nL4,CTD,-5\n")
    bump(p)
    runner.step(T0 + timedelta(seconds=60))
    data = json.loads((tmp_path / "out" / "schedule.json").read_text())
    assert data["plan"]["errors"] == [
        "row 1 (line 2): duration_min must be greater than 0 (got -5)"
    ]
    assert data["sources"]["plan"]["status"] == "invalid"
    assert any(e["station"] == "L5" for e in data["events"])  # previous list still used


def test_plan_edit_repredicts_without_polling_sources(tmp_path):
    runner, _ = setup(tmp_path)
    runner.step(T0)
    polls = runner.ship.polls
    assert not runner.check_plan(T0 + timedelta(seconds=2))  # unchanged
    p = tmp_path / "events.csv"
    p.write_text("id,station,event\na,L4,CTD\nb,L4,Bongo\nc,L6,CTD\nd,L5,CTD\n")
    bump(p)
    assert runner.check_plan(T0 + timedelta(seconds=4))
    assert runner.ship.polls == polls
    data = json.loads((tmp_path / "out" / "schedule.json").read_text())
    assert data["generated_at"] == "2025-01-26T12:00:04Z"
    acts = [e["id"] for e in data["events"] if e["kind"] == "activity"]
    assert acts == ["a", "b", "c", "d"]

    # reordered: predictions follow the ids, not the row numbers
    p.write_text("id,station,event\na,L4,CTD\nb,L4,Bongo\nd,L5,CTD\nc,L6,CTD\n")
    bump(p)
    assert runner.check_plan(T0 + timedelta(seconds=6))
    data = json.loads((tmp_path / "out" / "schedule.json").read_text())
    ev = {e["id"]: e for e in data["events"] if e["kind"] == "activity"}
    assert ev["d"]["station"] == "L5" and ev["d"]["row"] == 3
    assert ev["c"]["station"] == "L6" and ev["c"]["start"] > ev["d"]["start"]


def test_draft_predicted_from_same_snapshot_and_not_written(tmp_path):
    runner, _ = setup(tmp_path)
    runner.step(T0)
    out = tmp_path / "out"
    before = (out / "schedule.json").read_text(), (out / "predictions.parquet").stat().st_size
    rows = [
        {"id": "a", "station": "L4", "event": "CTD"},
        {"id": "b", "station": "L4", "event": "Bongo"},
        {"id": "c", "station": "L6", "event": "CTD"},  # L5 dropped, L6 added
    ]
    plan, errors = runner.store.check(rows)
    assert not errors
    draft = runner.predict_draft(plan)
    assert draft["generated_at"] == "2025-01-26T12:00:00Z"  # the published snapshot's time
    acts = {e["id"]: e for e in draft["events"] if e["kind"] == "activity"}
    assert acts["a"]["state"] == "done" and acts["b"]["state"] == "in_progress"  # same event log
    assert acts["c"]["station"] == "L6"
    after = (out / "schedule.json").read_text(), (out / "predictions.parquet").stat().st_size
    assert after == before


def test_schedule_has_last_edit(tmp_path):
    runner, _ = setup(tmp_path)
    runner.step(T0)
    plan = json.loads((tmp_path / "out" / "schedule.json").read_text())["plan"]
    assert plan["edited_at"] and plan["edited_by"] is None  # written by hand (the test)
