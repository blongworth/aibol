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
