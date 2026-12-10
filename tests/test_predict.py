import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest

from aibol.events.activities import Activity
from aibol.events.normalize import Normalizer
from aibol.events.visits import Leg
from aibol.geo import distance_nm
from aibol.model.durations import APPROACH, OVERHEAD, DurationModel, Sample
from aibol.model.transit import TransitModel
from aibol.plan.load import load_plan
from aibol.predict.record import accuracy, append_predictions
from aibol.predict.schedule import ScheduleInputs, SourceInfo, build_schedule, write_schedule
from aibol.predict.simulate import StartState, simulate
from aibol.sources.stations import StationTable

ST = StationTable.packaged()
NORM = Normalizer.from_yaml()
NOW = datetime(2025, 1, 26, 12, 0, tzinfo=UTC)


def t(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def hist(name, minutes):
    return [
        Activity(name, "L4", NOW, NOW + timedelta(minutes=m), "logged", "complete", True)
        for m in minutes
    ]


def models(min_samples=5):
    acts = hist("CTD", [30, 35, 40, 45, 50, 55, 60]) + hist("Bongo Net", [10, 12, 15, 18, 20])
    legs = [Leg("x", "A", "B", s * 2, 120) for s in (7, 8, 9, 10, 11, 12)]
    d = DurationModel(acts, [], min_samples)
    d.samples[OVERHEAD] = [Sample(m, False, "inferred") for m in (0, 5, 10, 15, 20)]
    d.samples[APPROACH] = [Sample(m, False, "inferred") for m in (10, 15, 18, 20, 30)]
    return d, TransitModel(legs, [], min_samples)


def plan_from(tmp_path, text):
    p = tmp_path / "events.csv"
    p.write_text(text)
    return load_plan(p, ST, NORM, 2.0)


def fresh_sources():
    return {"ship": SourceInfo("fresh", 30), "elog": SourceInfo("fresh", 30)}


def schedule(plan, events, sources=None):
    return build_schedule(
        ScheduleInputs(
            NOW, "test", 3, "America/New_York", plan, [], events, sources or fresh_sources()
        )
    )


# --- 7.1 Monte Carlo walk ---------------------------------------------------


def test_mid_transit(tmp_path):
    plan = plan_from(tmp_path, "station,event,status\nL5,CTD,done\nL6,CTD,\nL7,CTD,\nL8,CTD,\n")
    l5, l6 = ST.lookup("L5"), ST.lookup("L6")
    mid = ((l5.lat + l6.lat) / 2, l5.lon)
    d, tm = models()
    ev = simulate(plan, StartState(NOW, None, *mid, 10.0), d, tm, n_runs=500)
    assert [(e.kind, e.station) for e in ev] == [
        (k, s) for s in ("L6", "L7", "L8") for k in ("arrive", "activity", "depart")
    ]
    sched = schedule(plan, ev)
    upcoming = [e for e in sched["events"] if e["state"] == "pending"]
    starts = [t(e["start"]) for e in upcoming]
    assert starts == sorted(starts) and starts[0] > NOW
    # Arrival at L6: half the L5-L6 distance minus the 1 nm circle at ~10 kn.
    dist = distance_nm(*mid, l6.lat, l6.lon) - 1
    assert (starts[0] - NOW).total_seconds() / 60 == pytest.approx(dist / 10 * 60, rel=0.1)


def test_activity_running_long(tmp_path):
    plan = plan_from(tmp_path, "station,event\nL4,CTD\nL4,Bongo\nL5,CTD\n")
    plan.rows[0].state = "in_progress"
    plan.rows[0].actual_start = NOW - timedelta(minutes=58)  # median is 45
    d, tm = models()
    l4 = ST.lookup("L4")
    ev = simulate(plan, StartState(NOW, "L4", l4.lat, l4.lon, 0.1), d, tm, n_runs=500)
    ctd = ev[0]
    assert min(ctd.ends) >= 0  # never before now
    sched = schedule(plan, ev)
    by_id = {e["id"]: e for e in sched["events"]}
    assert t(by_id["r1"]["end"]) >= NOW
    assert t(by_id["r1"]["start"]) == NOW - timedelta(minutes=58)
    assert by_id["r1"]["label"] == "started"
    assert t(by_id["r2"]["start"]) >= t(by_id["r1"]["end"])  # later events shift


def test_every_event_has_point_estimates(tmp_path):
    plan = plan_from(tmp_path, "station,event\nL4,CTD\nL5,Glider recovery\nL6,CTD\n")
    d, tm = models()
    l4 = ST.lookup("L4")
    sched = schedule(
        plan, simulate(plan, StartState(NOW, None, l4.lat, l4.lon, 9), d, tm, 1.0, 200)
    )
    assert all(e["start"] and e["end"] for e in sched["events"])


# --- 7.2 gating ---------------------------------------------------------------


def test_interval_shown_when_all_history(tmp_path):
    plan = plan_from(tmp_path, "station,event\nL5,CTD\nL5,Bongo\nL6,CTD\n")
    d, tm = models()
    l4 = ST.lookup("L4")
    sched = schedule(plan, simulate(plan, StartState(NOW, None, l4.lat, l4.lon, 9), d, tm))
    for e in sched["events"]:
        assert e["start_p10"] and e["start_p90"], e
        assert t(e["start_p10"]) <= t(e["start"]) <= t(e["start_p90"])
        assert e["label"] is None


def test_interval_suppressed_after_plan_based_duration(tmp_path):
    plan = plan_from(
        tmp_path, "station,event,duration_min\nL5,CTD,\nL5,Ring Net,30\nL6,CTD,\nL7,CTD,\n"
    )
    d, tm = models()
    l4 = ST.lookup("L4")
    sched = schedule(plan, simulate(plan, StartState(NOW, None, l4.lat, l4.lon, 9), d, tm))
    ev = {e["id"]: e for e in sched["events"]}
    assert ev["r1"]["start_p10"] is not None  # before the plan-based activity
    assert ev["r2"]["start_p10"] is not None and ev["r2"]["end_p10"] is None  # its own end
    assert ev["r2"]["end_label"] == "plan-based"
    later = [e for e in sched["events"] if e["id"] in ("depart-r2", "arrive-r3", "r3", "r4")]
    assert later and all(e["start_p10"] is None and e["label"] == "plan-based" for e in later)


def test_no_estimate_label(tmp_path):
    plan = plan_from(tmp_path, "station,event\nL5,Glider recovery\nL6,CTD\n")
    d, tm = models()
    l5 = ST.lookup("L5")
    sched = schedule(plan, simulate(plan, StartState(NOW, "L5", l5.lat, l5.lon, 0), d, tm))
    ev = {e["id"]: e for e in sched["events"]}
    assert ev["r2"]["label"] == "no estimate"


def test_stale_inputs_suppress_intervals(tmp_path):
    plan = plan_from(tmp_path, "station,event\nL5,CTD\nL6,CTD\n")
    d, tm = models()
    l4 = ST.lookup("L4")
    ev = simulate(plan, StartState(NOW, None, l4.lat, l4.lon, 9), d, tm)
    sources = {"ship": SourceInfo("stale", 1500), "elog": SourceInfo("fresh", 30)}
    sched = schedule(plan, ev, sources)
    assert sched["stale_sources"] == ["ship"]
    assert all(e["start_p10"] is None and e["label"] == "stale data" for e in sched["events"])


# --- 7.3 outputs --------------------------------------------------------------

REQUIRED_EVENT_KEYS = {
    "id", "kind", "station", "activity", "row", "state", "start", "end",
    "start_p10", "start_p90", "end_p10", "end_p90", "label",
}  # fmt: skip


def test_schedule_json_schema(tmp_path):
    plan = plan_from(tmp_path, "station,event,status\nL4,CTD,done\nL5,CTD,\n")
    d, tm = models()
    l4 = ST.lookup("L4")
    sched = schedule(plan, simulate(plan, StartState(NOW, "L4", l4.lat, l4.lon, 0), d, tm))
    out = tmp_path / "out" / "schedule.json"
    write_schedule(out, sched)
    data = json.loads(out.read_text())
    assert {"generated_at", "display_count", "ship", "current", "sources", "events"} <= set(data)
    assert data["display_count"] == 3 and data["round_min"] == 5
    assert data["generated_at"] == "2025-01-26T12:00:00Z"
    assert all(REQUIRED_EVENT_KEYS <= set(e) for e in data["events"])
    assert data["events"][0]["state"] == "done"


def test_atomic_write_leaves_old_file_on_failure(tmp_path):
    out = tmp_path / "schedule.json"
    write_schedule(out, {"v": 1})
    with pytest.raises(TypeError):
        write_schedule(out, {"v": object()})  # not JSON serializable
    assert json.loads(out.read_text()) == {"v": 1}
    assert [p.name for p in tmp_path.iterdir()] == ["schedule.json"]  # no temp files left


def test_prediction_log_appends(tmp_path):
    plan = plan_from(tmp_path, "station,event\nL5,CTD\n")
    d, tm = models()
    l4 = ST.lookup("L4")
    sched = schedule(plan, simulate(plan, StartState(NOW, None, l4.lat, l4.lon, 9), d, tm))
    p = tmp_path / "predictions.parquet"
    append_predictions(p, sched)
    append_predictions(p, sched)
    df = pl.read_parquet(p)
    assert df.height == 6  # arrive, CTD, depart, twice
    assert set(df["id"]) == {"arrive-r1", "r1", "depart-r1"}


# --- 7.5 accuracy ----------------------------------------------------------------


def test_accuracy_report():
    g = NOW
    rows = [
        # predicted 13:00 (12:30-13:30), actually 13:10: inside, 10 min error, lead ~1.2 h
        (
            "r1",
            g,
            NOW + timedelta(hours=1),
            NOW + timedelta(minutes=30),
            NOW + timedelta(minutes=90),
        ),
        # predicted 20:00 (19:00-21:00), actually 22:00: outside, 120 min error, lead 10 h
        ("r2", g, NOW + timedelta(hours=8), NOW + timedelta(hours=7), NOW + timedelta(hours=9)),
        # no interval (plan-based): error counted, coverage not
        ("r3", g, NOW + timedelta(hours=3), None, None),
    ]
    df = pl.DataFrame(
        [
            dict(zip(["id", "generated_at", "start", "start_p10", "start_p90"], r, strict=True))
            for r in rows
        ],
        schema={
            "id": pl.String,
            "generated_at": pl.Datetime("us", "UTC"),
            "start": pl.Datetime("us", "UTC"),
            "start_p10": pl.Datetime("us", "UTC"),
            "start_p90": pl.Datetime("us", "UTC"),
        },
    )
    actual = {
        "r1": NOW + timedelta(minutes=70),
        "r2": NOW + timedelta(hours=10),
        "r3": NOW + timedelta(hours=3, minutes=30),
    }
    rep = accuracy(df, actual)
    assert rep["overall"]["n"] == 3
    assert rep["overall"]["median_abs_error_min"] == 30
    assert rep["overall"]["n_with_interval"] == 2
    assert rep["overall"]["coverage"] == 0.5
    assert rep["by_lead_time"]["0-2 h"]["coverage"] == 1.0
    assert rep["by_lead_time"]["6-12 h"]["coverage"] == 0.0


def test_fixture_dir_exists():
    assert (Path(__file__).parent / "data" / "en727_events.csv").exists()


# --- 10.2 manual expected starts ----------------------------------------------


def manual_plan(tmp_path, rows):
    return plan_from(tmp_path, "station,event,expected_start\n" + rows + "L6,CTD,\n")


def run_manual(plan):
    l5 = ST.lookup("L5")
    d, tm = models()
    ev = simulate(plan, StartState(NOW, "L5", l5.lat, l5.lon, 0.0), d, tm, n_runs=300)
    return {e["id"]: e for e in schedule(plan, ev)["events"]}


def at(hours):
    return (NOW + timedelta(hours=hours)).isoformat()


def test_manual_weight():
    from aibol.predict.simulate import manual_weight

    assert manual_weight(20 * 60, 12, 2) == 1.0
    assert manual_weight(7 * 60, 12, 2) == pytest.approx(0.5)
    assert manual_weight(60, 12, 2) == 0.0


def test_manual_far_ahead(tmp_path):
    ev = run_manual(manual_plan(tmp_path, f"L5,CTD,{at(20)}\n"))
    ctd = ev["r1"]
    assert t(ctd["start"]) == NOW + timedelta(hours=20)
    assert ctd["label"] == "manual" and ctd["start_p10"] is None
    assert ctd["manual_weight"] == 1.0 and t(ctd["expected_start"]) == NOW + timedelta(hours=20)
    later = ev["arrive-r2"]
    assert later["label"] == "manual" and t(later["start"]) > NOW + timedelta(hours=20)


def test_manual_closer(tmp_path):
    ctd = run_manual(manual_plan(tmp_path, f"L5,CTD,{at(7)}\n"))["r1"]
    # Ship is on station, so the model's start is now; weight 0.5 at 7 h ahead.
    assert t(ctd["start"]) == NOW + timedelta(hours=3.5)
    assert ctd["manual_weight"] == 0.5


def test_manual_close(tmp_path):
    ev = run_manual(manual_plan(tmp_path, f"L5,CTD,{at(1)}\n"))
    assert t(ev["r1"]["start"]) == NOW
    assert ev["r1"]["label"] is None and ev["r1"]["manual_weight"] == 0.0
    assert ev["arrive-r2"]["start_p10"] is not None


def test_manual_earlier_than_possible(tmp_path):
    ev = run_manual(manual_plan(tmp_path, f"L5,CTD,\nL5,Bongo,{at(0.1)}\n"))
    bongo = ev["r2"]
    assert t(bongo["start"]) >= NOW + timedelta(minutes=30)  # after the CTD
    assert bongo["label"] is None and "earlier than" in bongo["notes"]
