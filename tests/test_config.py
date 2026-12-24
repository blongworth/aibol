from pathlib import Path

import pytest
from pydantic import ValidationError

from aibol.config import Config, load_config


def test_defaults_when_no_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cfg = load_config()
    assert cfg == Config()
    assert cfg.display.display_count == 3
    assert cfg.thresholds.min_samples == 5
    assert cfg.thresholds.ship_stale_min == 10


def test_loads_toml(tmp_path: Path):
    f = tmp_path / "aibol.toml"
    f.write_text('cruise = "en999"\n[display]\ndisplay_count = 5\n[thresholds]\nmin_samples = 8\n')
    cfg = load_config(f)
    assert cfg.cruise == "en999"
    assert cfg.display.display_count == 5
    assert cfg.thresholds.min_samples == 8
    assert cfg.thresholds.station_radius_nm == 1.0  # untouched default


def test_rejects_invalid_threshold(tmp_path: Path):
    f = tmp_path / "aibol.toml"
    f.write_text("[thresholds]\nstation_radius_nm = -1\n")
    with pytest.raises(ValidationError, match="station_radius_nm"):
        load_config(f)


def test_rejects_unknown_key(tmp_path: Path):
    f = tmp_path / "aibol.toml"
    f.write_text("[thresholds]\nstation_radius = 1\n")
    with pytest.raises(ValidationError):
        load_config(f)


def test_round_min(tmp_path: Path):
    assert Config().display.round_min == 5
    f = tmp_path / "aibol.toml"
    f.write_text("[display]\nround_min = 15\n")
    assert load_config(f).display.round_min == 15
    f.write_text("[display]\nround_min = 7\n")
    with pytest.raises(ValidationError, match="divide 60"):
        load_config(f)


def test_tow_speed_defaults():
    th = Config().thresholds
    assert (th.tow_speed_min_kn, th.tow_speed_max_kn) == (1.5, 7.0)


def test_tow_speed_range_must_be_increasing(tmp_path: Path):
    f = tmp_path / "aibol.toml"
    f.write_text("[thresholds]\ntow_speed_min_kn = 5\ntow_speed_max_kn = 5\n")
    with pytest.raises(ValidationError, match="tow_speed_min_kn"):
        load_config(f)


def test_example_elog_block_is_valid_when_uncommented(tmp_path: Path):
    example = Path(__file__).parent.parent / "aibol.example.toml"
    assert load_config(example).sources.elog is None
    lines = []
    in_block = False
    for line in example.read_text().splitlines():
        if line.startswith("elog_csv"):
            continue  # the instructions say to remove it
        if line.startswith("# [sources.elog]"):
            in_block = True
        elif in_block and not line.startswith("# "):
            in_block = False
        lines.append(line[2:] if in_block else line)
    f = tmp_path / "aibol.toml"
    f.write_text("\n".join(lines))
    e = load_config(f).sources.elog
    assert (e.kind, e.logbook, e.timezone) == ("psi", "ar105-03-SE", "UTC")
    assert e.fields == {"time": ["dateTime8601", "Date"], "instrument": "Instrument"}


def test_example_config_loads_with_location_weights_off():
    example = Path(__file__).parent.parent / "aibol.example.toml"
    m = load_config(example).model
    assert m.station_weight == 1 and m.leg_weight == 1
