from test_events import load_fixture

from aibol.config import Config
from aibol.events.normalize import Normalizer
from aibol.events.track import Track
from aibol.predict.backtest import backtest_cruise, report
from aibol.sources.stations import StationTable


def test_backtest_on_en727_fixture_without_history():
    cfg = Config.model_validate({"thresholds": {"min_samples": 3}})
    out = backtest_cruise(
        "en727",
        load_fixture(),
        Track([]),
        {},
        StationTable.packaged(),
        Normalizer.from_yaml(),
        cfg,
        every_h=6,
        n_runs=50,
    )
    assert out, "the replay should score some predictions"
    assert all(o.lead_h > 0 for o in out)
    rep = report(out)
    assert rep["overall"]["n"] == len(out)
    assert set(rep["by_lead_time"]) == {"0-2 h", "2-6 h", "6-12 h", "12-24 h", ">24 h"}


def test_replay_plan_includes_tows():
    from aibol.events.visits import process_cruise
    from aibol.predict.backtest import plan_from_log

    st, names = StationTable.packaged(), Normalizer.from_yaml()
    log = process_cruise(load_fixture(), names, st)
    plan = plan_from_log(log, st, names)
    tows = [r for r in plan.rows if r.tow]
    logged = [a for a in log.activities if a.tow and a.status == "complete"]
    assert tows and len(tows) == len(logged)
    assert all(r.end_station and r.end_lat is not None for r in tows)
    assert all(r.deploy_min == 30 for r in tows)
    starts = [r.row for r in plan.rows]
    assert starts == list(range(1, len(plan.rows) + 1))
