"""The PSI ELOG source, against pages saved from a real elogd (tests/data/elog)."""

import json
import logging
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from aibol.cli import main
from aibol.config import Config, ElogSettings, Sources
from aibol.sources.elog import (
    CsvEventSource,
    HttpElogSource,
    PsiElogSource,
    make_event_source,
)
from aibol.sources.elog.psi import elog_time, parse, parse_csv, parse_html, parse_xml, sniff

DATA = Path(__file__).parent / "data" / "elog"
PAGES = {
    "CSV1": (DATA / "ar105-03-SE.csv1.csv").read_bytes(),
    "CSV3": (DATA / "ar105-03-SE.csv3.csv").read_bytes(),
    "XML": (DATA / "ar105-03-SE.xml").read_bytes(),
    "html": (DATA / "ar105-03-SE.list.html").read_bytes(),
}
LOGIN = (DATA / "login.html").read_bytes()
# The saved logbook's last entry is 2026-12-09 18:52 UTC; read it a day later.
NOW = datetime(2026, 12, 10, 18, 0, tzinfo=UTC)

HEADER = (
    '"Message ID","Date","Instrument","Action","Station","Cast",'
    '"Latitude","Longitude","Comment","dateTime8601"'
)


def csv1(*rows: tuple) -> bytes:
    """A small CSV1 export: rows of (id, time, instrument, action, station)."""
    lines = [HEADER]
    for mid, t, inst, action, station in rows:
        date = t.strftime("%a  %d %b %Y %H:%M:%S +0000")  # as elogd writes it
        lines.append(
            f'{mid},{date},"{inst}","{action}","{station}","NaN","41.0","-70.9",,"{t.isoformat()}"'
        )
    return ("\n".join(lines) + "\n").encode()


class FakePsiElog:
    """A local stand-in for elogd: list pages by `mode`, and an optional login."""

    def __init__(self, logbook="ar105-03-SE", html_only=False, password=None):
        self.pages = dict(PAGES)
        self.html_only = html_only
        self.password = password
        self.requests: list[tuple[str, dict]] = []
        self.posts: list[dict] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                u = urlparse(self.path)
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                outer.requests.append((u.path, q))
                if outer.password and "session=ok" not in (self.headers.get("Cookie") or ""):
                    return self._send(LOGIN, "text/html")
                mode = "html" if outer.html_only else q.get("mode", "html")
                ctype = "text/html" if mode == "html" else "text/plain"
                self._send(outer.pages[mode], ctype)

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                form = {k: v[0] for k, v in parse_qs(self.rfile.read(n).decode()).items()}
                outer.posts.append(form)
                self.send_response(302 if form.get("upwd") == outer.password else 200)
                if form.get("upwd") == outer.password:
                    self.send_header("Set-Cookie", "session=ok; path=/")
                    self.send_header("Location", self.path)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def _send(self, body, ctype):
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.logbook = logbook
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def elogd():
    servers = []

    def start(**kw):
        servers.append(FakePsiElog(**kw))
        return servers[-1]

    yield start
    for s in servers:
        s.close()


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


def source(server, clock=None, **kw) -> PsiElogSource:
    kw.setdefault("window_days", 30)
    return PsiElogSource(
        url=server.url, logbook=server.logbook, clock=clock or Clock(), timeout_s=5, **kw
    )


# -- parsers ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "fmt,parser,page",
    [("csv", parse_csv, "CSV1"), ("csv", parse_csv, "CSV3"), ("xml", parse_xml, "XML")],
)
def test_exports_parse_to_message_ids(fmt, parser, page):
    assert sniff(PAGES[page]) == fmt
    rows = parser(PAGES[page])
    assert [mid for mid, _ in rows] == [str(i) for i in range(1, 21)]
    first = rows[0][1]
    assert first["Instrument"] == "Ship"
    assert first["dateTime8601"] == "2026-11-28T14:53:35+00:00"
    assert first["Comment"] == ""  # an empty attribute stays, empty
    assert rows[15][1]["Comment"] == "shut off due to weather"


def test_html_list_parses_unclosed_rows():
    assert sniff(PAGES["html"]) == "html"
    rows = parse_html(PAGES["html"])
    assert [mid for mid, _ in rows] == [str(i) for i in range(1, 21)]
    assert rows[0][1]["GPS_Time"] == "2026/11/28 14:53:32"
    assert rows[0][1]["Instrument"] == "Ship"
    assert "dateTime8601" not in rows[0][1]  # the list shows only its list columns


def test_login_page_is_recognised():
    assert sniff(LOGIN) == "login"


def test_rss_is_not_an_entry_list():
    with pytest.raises(ValueError):
        parse((DATA / "ar105-03-SE.rss.xml").read_bytes())


# -- times -------------------------------------------------------------------------


def test_local_entry_date():
    t = elog_time("Thu Jan 23 10:01:00 2025", "America/New_York", "%a %b %d %H:%M:%S %Y")
    assert t == datetime(2025, 1, 23, 15, 1, tzinfo=UTC)


def test_elog_date_with_double_space():
    assert elog_time("Sat  28 Nov 2026 14:53:38 +0000", None) == datetime(
        2026, 11, 28, 14, 53, 38, tzinfo=UTC
    )


def test_naive_time_without_a_time_zone_setting(elogd):
    s = elogd()
    s.pages["CSV1"] = (
        b'"Message ID","Instrument","Action","dateTime8601"\n'
        b'1,"CTD911","deploy","2026-12-10T10:00:00"\n'
    )
    src = source(s)
    assert src.poll() == 0
    assert src.events == []
    assert "set [sources.elog] timezone" in src.error
    assert src.status(NOW, 30) == "unavailable"


# -- reading ---------------------------------------------------------------------------


def test_export_available(elogd):
    s = elogd()
    src = source(s)
    assert src.poll() == 20
    assert len(s.requests) == 1
    assert s.requests[0][1] == {"last": "30", "mode": "CSV1"}
    assert src.detected_format == "csv"
    assert src.events[0].instrument == "Ship" and src.events[0].action == "startCruise"
    assert src.events[0].station is None  # NaN in the ELOG
    assert src.events[-1].time == datetime(2026, 12, 9, 18, 52, 34, tzinfo=UTC)
    assert src.problems == []
    assert src.status(NOW, 30) == "fresh"


def test_xml_export(elogd):
    src = source(elogd(), format="xml")
    assert src.poll() == 20
    assert src.detected_format == "xml"


def test_only_the_html_list(elogd):
    s = elogd(html_only=True)
    clock = Clock()
    src = source(
        s,
        clock,
        fields={**PsiElogSource().fields, "time": ["GPS_Time"]},
        time_format="%Y/%m/%d %H:%M:%S",
        timezone="UTC",
    )
    assert src.poll() == 20
    assert src.detected_format == "html"
    assert src.events[0].time == datetime(2026, 11, 28, 14, 53, 32, tzinfo=UTC)
    clock.t += timedelta(minutes=2)
    src.poll()
    assert "mode" not in s.requests[-1][1]  # remembered: asks for the list, not an export
    assert s.requests[-1][1]["npp"] == "1000"


def test_paged_html_list_is_reported(elogd):
    s = elogd(html_only=True)
    s.pages["html"] = PAGES["html"].replace(b"<b>20 Entries</b>", b"<b>45 Entries</b>")
    src = source(
        s,
        fields={**PsiElogSource().fields, "time": ["GPS_Time"]},
        timezone="UTC",
        time_format="%Y/%m/%d %H:%M:%S",
    )
    src.poll()
    assert any("paged (20 of 45" in p for p in src.problems)


def test_polling_no_faster_than_allowed(elogd):
    s = elogd()
    clock = Clock()
    src = source(s, clock, poll_min_s=60)
    for _ in range(6):  # a minute of polls 10 s apart
        src.poll()
        clock.t += timedelta(seconds=10)
    assert len(s.requests) == 1
    src.poll()
    assert len(s.requests) == 2


def test_ship_uses_different_attribute_names(elogd):
    s = elogd()
    s.pages["CSV1"] = PAGES["CSV1"].replace(b'"Instrument"', b'"Gear"', 1)
    src = source(s, fields={**PsiElogSource().fields, "instrument": ["Gear"]})
    assert src.poll() == 20
    assert src.events[1].instrument == "UHDAS"


def test_entry_with_no_instrument(elogd):
    s = elogd()
    t = NOW - timedelta(hours=1)
    s.pages["CSV1"] = csv1((411, t, "CTD911", "deploy", "L4"), (412, t, "", "deploy", "L4"))
    src = source(s)
    assert src.poll() == 1
    assert "message 412: missing time or instrument" in src.problems


# -- edits and deletions -------------------------------------------------------------


def test_station_corrected_after_logging(elogd):
    s = elogd()
    t = NOW - timedelta(hours=3)
    s.pages["CSV1"] = csv1((380, t, "CTD911", "deploy", "L4"))
    clock = Clock()
    src = source(s, clock, window_days=2)
    assert src.poll() == 1
    s.pages["CSV1"] = csv1((380, t, "CTD911", "deploy", "L5"))
    clock.t += timedelta(minutes=5)
    assert src.poll() == 1
    assert [(e.instrument, e.station) for e in src.events] == [("CTD911", "L5")]
    clock.t += timedelta(minutes=5)
    assert src.poll() == 0  # nothing changed


def test_entry_deleted(elogd):
    s = elogd()
    t = NOW - timedelta(hours=3)
    s.pages["CSV1"] = csv1(
        (380, t, "CTD911", "deploy", "L4"), (381, t, "Bongo Net", "deploy", "L4")
    )
    clock = Clock()
    src = source(s, clock, window_days=2)
    src.poll()
    s.pages["CSV1"] = csv1((380, t, "CTD911", "deploy", "L4"))
    clock.t += timedelta(minutes=5)
    assert src.poll() == 1
    assert [e.instrument for e in src.events] == ["CTD911"]
    assert "message 381 no longer in the log" in src.problems
    clock.t += timedelta(minutes=5)
    src.poll()
    assert src.problems == []  # reported once


def test_old_entries_outside_the_window(elogd):
    s = elogd()
    old, recent = NOW - timedelta(days=5), NOW - timedelta(hours=1)
    s.pages["CSV1"] = csv1(
        (300, old, "CTD911", "deploy", "L4"), (301, recent, "CTD911", "recover", "L4")
    )
    clock = Clock()
    src = source(s, clock, window_days=2)
    src.poll()
    s.pages["CSV1"] = csv1((301, recent, "CTD911", "recover", "L4"))  # 300 fell out of `last=2`
    clock.t += timedelta(minutes=5)
    src.poll()
    assert [e.action for e in src.events] == ["deploy", "recover"]
    assert src.problems == []


# -- login and failures -----------------------------------------------------------------


def test_guest_access_needs_no_login(elogd):
    s = elogd()
    src = source(s)
    src.poll()
    assert s.posts == []


def test_login(elogd):
    s = elogd(password="s3cret-pw")
    src = source(s, username="watch", password="s3cret-pw")
    assert src.poll() == 20
    assert s.posts == [{"uname": "watch", "upwd": "s3cret-pw"}]


def test_login_needed_but_not_configured(elogd):
    src = source(elogd(password="s3cret-pw"))
    assert src.poll() == 0
    assert "needs a login" in src.error


def test_login_rejected_keeps_last_events(elogd, caplog):
    s = elogd(password="s3cret-pw")
    clock = Clock()
    src = source(s, clock, username="watch", password="s3cret-pw")
    src.poll()
    s.password = "changed"
    src.client.cookies.clear()
    clock.t += timedelta(minutes=5)
    with caplog.at_level(logging.DEBUG):
        assert src.poll() == 0
    assert src.error == "ELOG login failed for user watch"
    assert len(src.events) == 20
    assert src.status(clock.t, 30) == "unavailable"
    said = " ".join([src.error, *src.problems, caplog.text, repr(src)])
    assert "s3cret-pw" not in said


def test_unavailable_after_success_keeps_events(elogd):
    s = elogd()
    clock = Clock()
    src = source(s, clock)
    src.poll()
    s.close()
    clock.t += timedelta(minutes=5)
    assert src.poll() == 0
    assert len(src.events) == 20
    assert src.status(clock.t, 30) == "unavailable"
    assert src.error.startswith(f"ELOG unavailable at {s.url}/ar105-03-SE/")


# -- settings and factory -------------------------------------------------------------------


def test_unknown_kind():
    with pytest.raises(ValueError, match="'psi', 'http' or 'csv'"):
        Sources.model_validate({"elog": {"kind": "ftp", "url": "x"}})


def test_password_in_settings():
    with pytest.raises(ValueError, match="password_env"):
        Sources.model_validate({"elog": {"url": "http://e", "password": "x"}})


def test_old_and_new_settings_together():
    with pytest.raises(ValueError, match="not both"):
        Sources.model_validate({"elog_csv": "elog.csv", "elog": {"url": "http://e"}})


def test_elog_defaults():
    e = ElogSettings(url="http://e")
    assert (e.kind, e.format, e.window_days, e.poll_min_s, e.timezone) == (
        "psi",
        "auto",
        2,
        60,
        None,
    )


def test_existing_settings_keep_working(tmp_path):
    p = tmp_path / "elog.csv"
    p.write_text("dateTime8601,Instrument,Action\n2025-01-24T10:00:00Z,CTD911,deploy\n")
    old = make_event_source(Sources(elog_csv=p), "c1")
    new = make_event_source(Sources(elog={"kind": "csv", "path": p}), "c1")
    assert isinstance(old, CsvEventSource) and isinstance(new, CsvEventSource)
    old.poll(), new.poll()
    assert old.events == new.events
    assert isinstance(make_event_source(Sources(elog_url="http://e/api"), None), HttpElogSource)
    assert make_event_source(Sources(), None) is None


def test_password_from_environment_or_file(tmp_path, monkeypatch):
    monkeypatch.setenv("AIBOL_ELOG_PASSWORD", "from-env")
    src = make_event_source(Sources(elog={"url": "http://e", "username": "u"}), None)
    assert src.password == "from-env"
    monkeypatch.delenv("AIBOL_ELOG_PASSWORD")
    f = tmp_path / "pw"
    f.write_text("from-file\n")
    src = make_event_source(
        Sources(elog={"url": "http://e", "username": "u", "password_file": f}), None
    )
    assert src.password == "from-file"


def test_runner_reports_the_elog_format(elogd, tmp_path):
    from test_runner import FakeShip

    from aibol.predict.runner import Runner

    s = elogd()
    (tmp_path / "events.csv").write_text("station,event\nL4,CTD\n")
    cfg = Config.model_validate(
        {
            "cruise": "ar105-03",
            "sources": {"elog": {"url": s.url, "logbook": s.logbook, "window_days": 30}},
            "paths": {
                "plan": str(tmp_path / "events.csv"),
                "out": str(tmp_path / "out"),
                "history": str(tmp_path / "h"),
            },
            "model": {"n_runs": 50},
        }
    )
    runner = Runner(cfg, ship=FakeShip(), history={}, log=lambda *a: None)
    assert isinstance(runner.events, PsiElogSource)
    runner.step(NOW)
    elog = json.loads((tmp_path / "out" / "schedule.json").read_text())["sources"]["elog"]
    assert elog["status"] in ("fresh", "stale")
    assert elog["detail"].startswith("20 events") and elog["detail"].endswith("ELOG csv")


# -- probe -------------------------------------------------------------------------------------


def probe_dir(tmp_path, s, extra=""):
    (tmp_path / "aibol.toml").write_text(
        f'cruise = "ar105-03"\n[sources.elog]\nurl = "{s.url}"\nlogbook = "{s.logbook}"\n'
        f"window_days = 30\n{extra}"
    )
    return tmp_path


def test_probe(elogd, tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    d = probe_dir(tmp_path, elogd())
    assert main(["-C", str(d), "elog-probe"]) == 0
    out = capsys.readouterr().out
    assert "?last=30&mode=CSV1" in out
    assert "format: csv" in out
    assert "events read: 20" in out
    assert "first: 2026-11-28T14:53:35Z Ship startCruise" in out
    assert "not used by the field map: Event, Transect" in out
    assert sorted(p.name for p in d.iterdir()) == ["aibol.toml"]  # wrote nothing


def test_probe_setting_up_a_new_ship(elogd, tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    s = elogd()
    s.pages["CSV1"] = PAGES["CSV1"].replace(b'"Instrument"', b'"Gear"', 1)
    d = probe_dir(tmp_path, s)
    assert main(["-C", str(d), "elog-probe"]) == 1
    out = capsys.readouterr().out
    assert "not used by the field map: Event, Gear" in out
    assert out.count("missing time or instrument") == 20


@pytest.mark.network
def test_live_ar105_03_logbook():
    src = make_event_source(
        Sources(
            elog={"url": "http://elog.whoi.edu:8026", "logbook": "ar105-03-SE", "window_days": 3650}
        ),
        "ar105-03",
    )
    src.poll()
    assert src.error is None, src.error
    assert src.detected_format == "csv"
    assert any(e.action == "endCruise" for e in src.events)
