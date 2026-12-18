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
