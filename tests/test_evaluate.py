"""Model evaluation: the shared replay loop, scores, variants and diagnostics.

The backtest golden file pins `backtest_cruise` on the EN727 fixture. It was
recorded before the replay loop was shared with `aibol evaluate`. Re-record
(only for an intended change in predictions) with
AIBOL_REGOLDEN=1 uv run pytest tests/test_evaluate.py
"""

import json
import os
from datetime import timedelta
from pathlib import Path

import pytest
from test_events import load_fixture

from aibol.config import Config
from aibol.events.normalize import Normalizer
from aibol.events.track import Track
from aibol.model.factory import Models, build_models
from aibol.model.transit import LegDraw
from aibol.predict.backtest import backtest_cruise, replay
from aibol.predict.evaluate import (
    ReplayData,
    apply_overrides,
    compare,
    crps,
    evaluate,
    parse_variant,
    pit,
)
from aibol.sources.stations import StationTable

GOLDEN = Path(__file__).parent / "data" / "backtest_en727_golden.json"
ST = StationTable.packaged()
NAMES = Normalizer.from_yaml()


def cfg(**model):
    return Config.model_validate({"thresholds": {"min_samples": 3}, "model": model})


def en727(c=None, **kw):
    return backtest_cruise(
        "en727", load_fixture(), Track([]), {}, ST, NAMES, c or cfg(), every_h=6, n_runs=50, **kw
    )


def test_backtest_matches_golden():
    got = [[o.at.isoformat(), o.row, o.activity, o.lead_h, o.error_min, o.inside] for o in en727()]
    got = json.loads(json.dumps(got))
    if os.environ.get("AIBOL_REGOLDEN"):
        GOLDEN.write_text(json.dumps(got, separators=(",", ":")) + "\n")
    assert got == json.loads(GOLDEN.read_text())


# --- the shared replay loop ---------------------------------------------------


class InstantTransit:
    """Every leg takes no time."""

    def __init__(self, base):
        self.has_history, self.median_kn = base.has_history, base.median_kn

    def summary(self):
        return {}

    def start_run(self, rng):
        class Run:
            def leg(self, rng, distance_nm, current_sog_kn=None, active=False, **kw):
                return LegDraw(0.0, "history")

        return Run()


def test_replay_uses_injected_models():
    def build(c, inputs, now):
        m = build_models(c, inputs, now)
        return Models(m.durations, InstantTransit(m.transit), m.tows)

    def starts(**kw):
        return [
            s.starts
            for s in replay("en727", load_fixture(), Track([]), {}, ST, NAMES, cfg(), 6, 50, **kw)
        ]

    base, instant = starts(), starts(build=build)
    assert len(base) == len(instant)
    assert sum(map(sum, instant)) < sum(map(sum, base))  # no transit time: earlier starts


# --- scores -----------------------------------------------------------------------


def test_crps_of_one_sample_is_the_absolute_error():
    assert crps([30.0], 42.0) == pytest.approx(12.0)


def test_crps_matches_the_pairwise_definition():
    xs = [float(i) for i in range(100)]
    y = 50.0
    direct = sum(abs(x - y) for x in xs) / 100 - sum(abs(a - b) for a in xs for b in xs) / (
        2 * 100 * 100
    )
    assert crps(xs, y) == pytest.approx(direct)
    assert crps(list(reversed(xs)), y) == pytest.approx(direct)  # order does not matter


def test_pit_counts_ties_half():
    assert pit([1, 2, 2, 3], 2) == pytest.approx(0.5)
    assert pit([1, 2, 3, 4], 0) == 0 and pit([1, 2, 3, 4], 9) == 1


def rows(cruise, crpss):
    return [{"cruise": cruise, "at": i, "row": i, "crps_min": c} for i, c in enumerate(crpss)]


def test_bootstrap_is_reproducible_and_brackets_the_mean():
    base = rows("a", [10, 10, 10]) + rows("b", [20, 20]) + rows("c", [5] * 4)
    var = rows("a", [8, 9, 10]) + rows("b", [21, 19]) + rows("c", [4] * 4)
    one, two = compare(base, var), compare(base, var)
    assert one == two
    lo, hi = one["ci90"]
    assert lo <= one["mean_crps_diff_min"] <= hi
    assert one["mean_crps_diff_min"] == pytest.approx((-3 + 0 - 4) / 9)
    assert one["cruises_better"] == 2 and one["cruises"] == 3


def test_compare_refuses_unpaired_predictions():
    with pytest.raises(ValueError, match="different predictions"):
        compare(rows("a", [1, 2]), rows("a", [1]))


# --- variants ---------------------------------------------------------------------


def test_variant_overrides_apply_and_validate():
    name, ov = parse_variant("station=model.station_weight=20,thresholds.min_samples=8")
    assert name == "station" and ov == {"model.station_weight": 20, "thresholds.min_samples": 8}
    c = apply_overrides(cfg(), ov)
    assert c.model.station_weight == 20 and c.thresholds.min_samples == 8
    assert cfg().model.station_weight == 1  # the base is not changed


@pytest.mark.parametrize(
    ("spec", "match"),
    [
        ("x=model.station_wieght=20", "unknown setting model.station_wieght"),
        ("x=model.station_weight=0.5", "model.station_weight"),
        ("x=paths.out=elsewhere", "only model, thresholds"),
        ("model.station_weight=20", "expected NAME="),
    ],
)
def test_bad_variants_fail_naming_the_setting(spec, match):
    with pytest.raises(ValueError, match=match):
        apply_overrides(cfg(), parse_variant(spec)[1])


# --- the command ----------------------------------------------------------------


def fixture_cache(tmp_path):
    """A history cache with EN727 and a copy a year later (EN799), each the other's history."""
    import polars as pl

    from aibol.sources.nes_api import HistoryCache

    evs = load_fixture()
    rows = []
    for cruise, shift in (("en727", timedelta(0)), ("en799", timedelta(days=365))):
        for e in evs:
            rows.append(
                {
                    "cruise": cruise,
                    "time": e.time + shift,
                    "instrument": e.instrument,
                    "action": e.action,
                    "station": e.station,
                    "cast": e.cast,
                    "latitude": e.latitude,
                    "longitude": e.longitude,
                    "comment": e.comment,
                }
            )
    cache = HistoryCache(tmp_path / "history")
    cache.dir.mkdir()
    pl.DataFrame(rows).write_parquet(cache.path("events"))
    track = {"cruise": pl.String, "time": pl.Datetime("us", "UTC"), "latitude": pl.Float64}
    track |= {"longitude": pl.Float64, "speed_over_ground": pl.Float64}
    pl.DataFrame(schema=track).write_parquet(cache.path("track"))
    pl.DataFrame().write_parquet(cache.path("casts"))
    toml = tmp_path / "aibol.toml"
    toml.write_text(f'[paths]\nhistory = "{cache.dir}"\n[thresholds]\nmin_samples = 3\n')
    return toml


def test_evaluate_command(tmp_path, capsys):
    import polars as pl

    from aibol.cli import main

    toml = fixture_cache(tmp_path)
    out = tmp_path / "eval"
    args = ["--config", str(toml), "evaluate", "--jobs", "1", "--every-h", "6", "--runs", "30"]
    args += ["--variant", "station=model.station_weight=20,model.leg_weight=20"]
    args += ["--holdout-since", "2025-06-01", "--out", str(out)]
    assert main(args) == 0
    text = capsys.readouterr().out
    assert "cruises before 2025-06-01 (tuning)" in text
    assert "cruises from 2025-06-01 (held out)" in text
    assert "station:" in text and "better on" in text
    base, station = pl.read_parquet(out / "base.parquet"), pl.read_parquet(out / "station.parquet")
    assert base.height > 0 and set(base["cruise"]) == {"en727", "en799"}
    assert base.select("cruise", "at", "row").equals(station.select("cruise", "at", "row"))
    assert {"crps_min", "pit", "inside", "err_min", "lead_h", "station"} <= set(base.columns)


def test_evaluate_rejects_a_bad_variant_before_replaying(tmp_path, capsys):
    from aibol.cli import main

    toml = fixture_cache(tmp_path)
    assert main(["--config", str(toml), "evaluate", "--variant", "x=model.nope=1"]) == 2
    assert "unknown setting model.nope" in capsys.readouterr().out


def test_evaluate_base_matches_backtest():
    data = ReplayData({"en727": load_fixture()}, {}, {}, ST, NAMES)
    got = evaluate({"base": cfg()}, data, ["en727"], every_h=6, n_runs=50)["base"]
    want = en727()
    assert [(r["at"], r["row"], r["err_min"]) for r in got] == [
        (o.at, o.row, o.error_min) for o in want
    ]
