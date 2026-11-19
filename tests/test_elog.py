import json
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

from aibol.sources.elog import CsvEventSource, HttpElogSource, rows_to_events

ROWS = [
    {"time": "2025-01-24T10:00:00Z", "instrument": "CTD911", "action": "deploy", "station": "L4"},
    {"time": "2025-01-24T11:00:00Z", "instrument": "Bongo Net", "action": "deploy"},
    {"time": "2025-01-24T11:20:00Z", "instrument": "Bongo Net", "action": "recover"},
]


class FakeElog:
    """A real local HTTP server standing in for the shipboard Elog."""

    def __init__(self):
        self.rows = list(ROWS[:2])
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                q = parse_qs(urlparse(self.path).query)
                outer.requests.append(q)
                since = q.get("since", [None])[0]
                rows = outer.rows
                if since:
                    cut = datetime.fromisoformat(since)
                    rows = [
                        r for r in rows if datetime.fromisoformat(r["time"]) >= cut
                    ]  # inclusive, like many APIs: the client must de-duplicate
                body = json.dumps({"data": rows}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/events"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def elog():
    f = FakeElog()
    yield f
    f.close()


def test_incremental_read_without_duplicates(elog):
    src = HttpElogSource(url=elog.url)
    assert src.poll() == 2
    elog.rows.append(ROWS[2])
    assert src.poll() == 1  # the repeated boundary row is not added twice
    assert [e.action for e in src.events] == ["deploy", "deploy", "recover"]
    assert "since" in elog.requests[-1]
    assert src.status(datetime.now(UTC), 30) == "fresh"


def test_unreachable_keeps_last_events_and_reports():
    src = HttpElogSource(url="http://127.0.0.1:9/none", timeout_s=1)
    assert src.poll() == 0
    assert src.status(datetime.now(UTC), 30) == "unavailable"


def test_unavailable_after_success_keeps_events(elog):
    src = HttpElogSource(url=elog.url)
    src.poll()
    url = elog.url
    elog.close()
    src.url = url
    src.timeout_s = 1
    assert src.poll() == 0
    assert len(src.events) == 2
    assert src.status(datetime.now(UTC), 30) == "unavailable"
    assert "Elog unavailable" in src.error


def test_stale_when_last_read_is_old(elog):
    src = HttpElogSource(url=elog.url)
    src.poll()
    later = datetime.now(UTC) + timedelta(minutes=45)
    assert src.status(later, 30) == "stale"


def test_csv_source_rereads_on_change(tmp_path):
    p = tmp_path / "elog.csv"
    p.write_text("dateTime8601,Instrument,Action,Station\n2025-01-24T10:00:00Z,CTD911,deploy,L4\n")
    src = CsvEventSource(path=p)
    assert src.poll() == 1
    assert src.poll() == 0
    with p.open("a") as f:
        f.write("2025-01-24T11:00:00Z,Bongo Net,deploy,L4\n")
    import os

    os.utime(p, (p.stat().st_atime, p.stat().st_mtime + 5))
    assert src.poll() == 1
    assert src.events[-1].instrument == "Bongo Net"


def test_bad_rows_reported():
    events, problems = rows_to_events([{"time": "yesterday", "instrument": "CTD911"}, {"x": 1}])
    assert events == []
    assert len(problems) == 2
