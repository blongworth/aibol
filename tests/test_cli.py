import argparse

from aibol.cli import cmd_check_plan
from aibol.config import Config


def check(tmp_path, capsys, text):
    p = tmp_path / "events.csv"
    p.write_text(text)
    cfg = Config(display={"timezone": "America/New_York"})
    assert cmd_check_plan(cfg, argparse.Namespace(plan=p)) == 0
    return capsys.readouterr().out


def test_planned_tow(tmp_path, capsys):
    out = check(
        tmp_path, capsys, "station,event,end_station,duration_min\nL1.5,Stingray,L4.5,480\n"
    )
    line = next(x for x in out.splitlines() if "tow L1.5" in x)
    assert "L1.5 → L4.5" in line and " nm" in line
    assert "ends at L4.5 or after 480 min, whichever comes first" in line
    assert "planned speed 3.8 kn" in line
    assert "warning" not in out


def test_tow_until_a_set_time(tmp_path, capsys):
    out = check(
        tmp_path, capsys, "station,event,end_station,end_time\nL8,Stingray,L1,2027-01-08 20:00\n"
    )
    assert "ends at L1 or 2027-01-08 20:00, whichever comes first" in out


def test_implausible_planned_speed(tmp_path, capsys):
    out = check(
        tmp_path, capsys, "station,event,end_station,duration_min\nL1.5,Stingray,L4.5,150\n"
    )
    assert "warning: row 1: planned tow speed 12" in out and "outside the plausible" in out


def test_tow_without_end_condition(tmp_path, capsys):
    out = check(tmp_path, capsys, "station,event\nL8,Stingray\n")
    assert "no end condition: no estimate" in out
    assert "has no estimate; add an end time or a planned length" in out


def test_cruise_dir(tmp_path, monkeypatch, capsys):
    from aibol.cli import main

    monkeypatch.chdir(tmp_path)  # main() changes directory; restored after the test
    cruise = tmp_path / "cruises" / "ar106"
    cruise.mkdir(parents=True)
    (cruise / "events.csv").write_text("station,event\nL4,CTD\n")
    (cruise / "aibol.toml").write_text('cruise = "ar106"\n[paths]\nplan = "events.csv"\n')
    assert main(["-C", str(cruise), "check-plan"]) == 0
    assert capsys.readouterr().out.startswith("events.csv: 1 rows in 1 station visits")


def test_cruise_dir_needs_settings(tmp_path, monkeypatch, capsys):
    import pytest

    from aibol.cli import main

    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit):
        main(["-C", str(tmp_path), "check-plan"])
    assert "has no aibol.toml" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["-C", str(tmp_path), "--config", "custom.toml", "check-plan"])
    assert "has no aibol.toml" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["-C", str(tmp_path / "nope"), "check-plan"])
    assert "no such cruise folder" in capsys.readouterr().err


CRUISE = (
    "station,event,latitude,longitude,expected_start\n"
    "WHOI,Depart,41.5236,-70.6711,2027-01-03 08:00\n"
    "L1,CTD,,,\n"
    "WHOI,Arrive,41.5236,-70.6711,2027-01-10 12:00\n"
)


def test_cruise_start_and_end(tmp_path, capsys):
    out = check(tmp_path, capsys, CRUISE)
    assert "3 rows in 1 station visits" in out
    assert "cruise start: depart from WHOI, planned 2027-01-03 08:00 (America/New_York)" in out
    assert "cruise end: arrive at WHOI, planned 2027-01-10 12:00 (America/New_York)" in out


def test_no_cruise_lines_without_cruise_rows(tmp_path, capsys):
    assert "cruise start" not in check(tmp_path, capsys, "station,event\nL1,CTD\n")
