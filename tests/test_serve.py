import json
import select
import socket
import threading
import time

import httpx
import pytest

from aibol.web.serve import client_addr, make_server


@pytest.fixture
def server(tmp_path):
    (tmp_path / "schedule.json").write_text(json.dumps({"events": []}))
    (tmp_path / "secret.txt").write_text("not for the network")
    srv = make_server("127.0.0.1", 0, tmp_path)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}", tmp_path
    srv.shutdown()
    srv.server_close()


def test_get_page_and_data(server):
    url, _ = server
    r = httpx.get(url + "/")
    assert r.status_code == 200 and "<title>Cruise schedule</title>" in r.text
    assert httpx.get(url + "/app.js").status_code == 200
    r = httpx.get(url + "/schedule.json")
    assert r.json() == {"events": []}
    assert r.headers["cache-control"] == "no-store"


def test_post_refused_and_nothing_changes(server):
    url, out = server
    before = (out / "schedule.json").read_text()
    for method in ("POST", "PUT", "DELETE", "PATCH"):
        r = httpx.request(method, url + "/schedule.json", content=b'{"hacked": true}')
        assert r.status_code == 405, method
        assert r.headers["allow"] == "GET, HEAD"
    assert (out / "schedule.json").read_text() == before


def test_only_known_files_served(server):
    url, _ = server
    assert httpx.get(url + "/secret.txt").status_code == 404
    assert httpx.get(url + "/../pyproject.toml").status_code == 404
    assert httpx.get(url + "/static/").status_code == 404


def test_page_has_no_external_requests():
    from aibol.web.serve import STATIC_FILES, static_dir

    for name in STATIC_FILES:
        text = (static_dir() / name).read_text()
        assert "http://" not in text and "https://" not in text and "//cdn" not in text, name


# --- stalled clients ---------------------------------------------------------

STALLED = (
    b"POST /api/lock HTTP/1.1\r\nContent-Type: application/json\r\nContent-Length: 999\r\n\r\n{"
)


@pytest.fixture
def limited(tmp_path, monkeypatch):
    """Start a server with short limits; its edit API is never reached."""
    from aibol.web import serve

    started = []

    def start(idle=30.0, total=30.0, connections=64):
        monkeypatch.setattr(serve.ScheduleHandler, "timeout", idle)
        monkeypatch.setattr(serve.ScheduleServer, "max_connection_s", total)
        monkeypatch.setattr(serve.ScheduleServer, "max_connections", connections)
        srv = make_server("127.0.0.1", 0, tmp_path, api=object())
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        started.append(srv)
        return srv

    yield start
    for srv in started:
        srv.shutdown()
        srv.server_close()


def _stall(srv, data=STALLED):
    s = socket.create_connection(srv.server_address, timeout=10)
    s.sendall(data)
    return s


@pytest.mark.parametrize("sent", [b"", b"GET / HT", STALLED])
def test_stalled_connection_is_closed(limited, sent):
    with _stall(limited(idle=0.2), sent) as s:
        assert s.recv(100) == b""  # closed by the server, not our 10 s timeout


def test_trickling_connection_is_closed(limited):
    with _stall(limited(idle=5, total=0.5)) as s:
        end = time.monotonic() + 8
        with pytest.raises(OSError):
            while time.monotonic() < end:
                s.sendall(b" ")  # always inside the idle timeout
                time.sleep(0.1)
                if select.select([s], [], [], 0)[0] and not s.recv(1):
                    raise ConnectionError("closed")


def test_connections_are_capped_and_freed(limited):
    srv = limited(connections=2)
    url = f"http://127.0.0.1:{srv.server_port}/"
    held = [_stall(srv) for _ in range(2)]
    with pytest.raises(httpx.HTTPError):
        httpx.get(url)
    for s in held:
        s.close()
    end = time.monotonic() + 5
    while srv._open and time.monotonic() < end:
        time.sleep(0.02)
    assert httpx.get(url).status_code == 200


# --- edit view API: lock, draft, publish ------------------------------------


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


@pytest.fixture
def editing(tmp_path):
    from aibol.events.normalize import Normalizer
    from aibol.plan.store import PlanStore
    from aibol.sources.stations import StationTable
    from aibol.web.editor import EditApi
    from aibol.web.lock import EditLock

    published = []

    def start(allow=True):
        plan = tmp_path / "plan" / "events.csv"
        plan.parent.mkdir(exist_ok=True)
        plan.write_text("station,event,status\nL1,CTD,done\nL5,IKMT,\n")
        store = PlanStore(plan, StationTable.packaged(), Normalizer.from_yaml(), "America/New_York")
        clock = Clock()

        def predict(p):  # stands in for Runner.predict_draft
            return {
                "events": [{"id": r.id, "kind": "activity", "station": r.station} for r in p.rows]
            }

        api = EditApi(store, EditLock(120, clock), predict, lambda: published.append(1), allow)
        srv = make_server("127.0.0.1", 0, tmp_path, api)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        return f"http://127.0.0.1:{srv.server_port}/api", plan, clock

    servers = []
    yield start, published
    for srv in servers:
        srv.shutdown()
        srv.server_close()


def lock(api, name="Ann", **kw):
    return httpx.post(f"{api}/lock", json={"name": name} | kw)


def test_draft_does_not_change_published_until_publish(editing):
    start, published = editing
    api, plan, _ = start()
    before = plan.read_text()
    token = lock(api).json()["token"]
    got = httpx.get(f"{api}/events").json()
    assert got["draft"] is None and got["lock"]["name"] == "Ann"
    assert {"stingray", "sting ray"} <= set(got["tow_events"]) and "ctd" not in got["tow_events"]
    rows = got["published"]["rows"][::-1] + [{"station": "L6", "event": "CTD"}]
    rows[1]["expected_start"] = "2026-11-20T22:00"  # local, America/New_York
    r = httpx.put(f"{api}/draft", json={"token": token, "rows": rows})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["errors"] == [] and [e["station"] for e in body["events"]] == ["L5", "L1", "L6"]
    assert [e["id"] for e in body["events"]] == body["ids"]  # predictions match rows by id
    # the published list got ids (unchanged otherwise); the draft is separate
    assert plan.read_text() != before and "L5" in plan.read_text().splitlines()[2]
    assert httpx.get(f"{api}/draft").json()["events"] == body["events"]
    got = httpx.get(f"{api}/events").json()
    assert got["draft"]["by"] == "Ann" and len(got["draft"]["rows"]) == 3
    assert not published

    r = httpx.post(f"{api}/publish", json={"token": token})
    assert r.status_code == 200, r.text
    text = plan.read_text()
    assert text.splitlines()[1].split(",")[1:3] == ["L5", "IKMT"]
    assert ",2026-11-21T03:00Z," in text and text.strip().endswith("L6,CTD,,,,,,,,,,")
    assert published == [1]
    ed = httpx.get(f"{api}/editing").json()
    assert ed["draft"] is None and ed["edited_by"] == "Ann" and ed["edited_at"]
    assert len(list((plan.parent / "backups").iterdir())) == 1


def test_invalid_draft_kept_but_not_published(editing):
    start, _ = editing
    api, plan, _ = start()
    token = lock(api).json()["token"]
    rows = httpx.get(f"{api}/events").json()["published"]["rows"]
    rows.append({"station": "Nowhere", "event": "CTD"})
    body = httpx.put(f"{api}/draft", json={"token": token, "rows": rows}).json()
    assert "row 3" in body["errors"][0] and body["events"] is None
    assert len(httpx.get(f"{api}/events").json()["draft"]["rows"]) == 3  # kept
    before = plan.read_text()
    r = httpx.post(f"{api}/publish", json={"token": token})
    assert r.status_code == 422 and "Nowhere" in r.json()["errors"][0]
    assert plan.read_text() == before


def test_discard(editing):
    start, _ = editing
    api, plan, _ = start()
    token = lock(api).json()["token"]
    rows = httpx.get(f"{api}/events").json()["published"]["rows"][:1]
    httpx.put(f"{api}/draft", json={"token": token, "rows": rows})
    before = plan.read_text()
    assert httpx.post(f"{api}/draft/discard", json={"token": token}).is_success
    assert httpx.get(f"{api}/events").json()["draft"] is None
    assert plan.read_text() == before


def test_one_editor_takeover_and_expiry(editing):
    start, _ = editing
    api, _, clock = start()
    ann = lock(api, "Ann").json()["token"]
    r = lock(api, "Bob")
    assert r.status_code == 423 and r.json()["holder"]["name"] == "Ann"
    rows = httpx.get(f"{api}/events").json()["published"]["rows"]
    assert httpx.put(f"{api}/draft", json={"token": "x", "rows": rows}).status_code == 423
    # take over: Ann can no longer change anything, and learns who took over
    r = lock(api, "Bob", force=True)
    bob = r.json()["token"]
    assert r.json()["took_over_from"]["name"] == "Ann"
    assert httpx.put(f"{api}/draft", json={"token": ann, "rows": rows}).status_code == 423
    renew = httpx.post(f"{api}/lock/renew", json={"token": ann}).json()
    assert renew == {"ok": False, "lock": renew["lock"]} and renew["lock"]["name"] == "Bob"
    # expiry: Bob stops renewing; after the timeout Ann can take it without forcing
    clock.t += 121
    assert lock(api, "Ann").status_code == 200
    assert not httpx.post(f"{api}/lock/renew", json={"token": bob}).json()["ok"]


def test_release_by_beacon(editing):
    start, _ = editing
    api, _, _ = start()
    token = lock(api).json()["token"]
    r = httpx.post(
        f"{api}/lock/release",
        content=json.dumps({"token": token}),
        headers={"Content-Type": "text/plain;charset=UTF-8"},
    )
    assert r.is_success
    assert httpx.get(f"{api}/events").json()["lock"] is None


def test_draft_carries_over_to_next_editor(editing):
    start, _ = editing
    api, _, _ = start()
    ann = lock(api, "Ann").json()["token"]
    rows = httpx.get(f"{api}/events").json()["published"]["rows"][:1]
    httpx.put(f"{api}/draft", json={"token": ann, "rows": rows})
    httpx.post(f"{api}/lock/release", json={"token": ann})
    bob = lock(api, "Bob").json()["token"]
    got = httpx.get(f"{api}/events").json()
    assert got["draft"]["by"] == "Ann" and len(got["draft"]["rows"]) == 1
    assert httpx.post(f"{api}/publish", json={"token": bob}).is_success


def test_publish_after_hand_edit_needs_force(editing):
    start, _ = editing
    api, plan, _ = start()
    token = lock(api).json()["token"]
    rows = httpx.get(f"{api}/events").json()["published"]["rows"]
    httpx.put(f"{api}/draft", json={"token": token, "rows": rows[:1]})
    plan.write_text(plan.read_text() + "e999999,L7,CTD,,,,,,\n")  # someone edits by hand
    assert httpx.get(f"{api}/editing").json()["edited_by"] is None  # by hand
    r = httpx.post(f"{api}/publish", json={"token": token})
    assert r.status_code == 409 and "L7 CTD: added" in r.json()["changes"]
    assert "L7" in plan.read_text()
    assert httpx.post(f"{api}/publish", json={"token": token, "force": True}).is_success
    assert "L7" not in plan.read_text()


def test_done_skips_draft(editing):
    start, published = editing
    api, plan, _ = start()
    token = lock(api).json()["token"]
    rows = httpx.get(f"{api}/events").json()["published"]["rows"]
    ids = httpx.put(f"{api}/draft", json={"token": token, "rows": rows[::-1]}).json()["ids"]
    r = httpx.post(f"{api}/status", json={"token": token, "id": ids[0], "done": True})
    assert r.json() == {"published": True} and published == [1]
    assert f"{ids[0]},L5,IKMT,,,,,,,,done" in plan.read_text()  # published at once ...
    assert plan.read_text().index("L1") < plan.read_text().index("L5")  # ... and nothing else
    draft = httpx.get(f"{api}/events").json()["draft"]
    assert draft["rows"][0]["status"] == "done" and not draft["base_changed"]
    # the draft still publishes cleanly (its base moved with the change)
    assert httpx.post(f"{api}/publish", json={"token": token}).is_success
    assert plan.read_text().index("L5") < plan.read_text().index("L1")
    # a new row only in a draft is marked done in the draft only
    rows = httpx.get(f"{api}/events").json()["published"]["rows"] + [
        {"station": "L6", "event": "CTD"}
    ]
    ids = httpx.put(f"{api}/draft", json={"token": token, "rows": rows}).json()["ids"]
    r = httpx.post(f"{api}/status", json={"token": token, "id": ids[2], "done": True})
    assert r.json() == {"published": False} and "L6" not in plan.read_text()


def test_skip_goes_to_draft(editing):
    start, _ = editing
    api, plan, _ = start()
    token = lock(api).json()["token"]
    rows = httpx.get(f"{api}/events").json()["published"]["rows"]
    rows[1]["status"] = "skip"
    httpx.put(f"{api}/draft", json={"token": token, "rows": rows})
    assert "skip" not in plan.read_text()


def test_editing_disabled(editing):
    start, _ = editing
    api, plan, _ = start(allow=False)
    assert httpx.get(f"{api}/events").json()["editable"] is False
    assert lock(api).status_code == 403
    assert httpx.put(f"{api}/draft", json={"token": "x", "rows": []}).status_code == 403


def test_writes_need_json_and_known_address(editing):
    start, _ = editing
    api, _, _ = start()
    r = httpx.post(
        f"{api}/lock",
        content=b"name=x",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert r.status_code == 415
    r = httpx.post(f"{api}/draft/discard", content=b"{}", headers={"Content-Type": "text/plain"})
    assert r.status_code == 415  # only the release beacon may send text/plain
    assert httpx.post(f"{api}/events", json={}).status_code == 405
    assert httpx.delete(f"{api}/draft").status_code == 405


def test_read_only_server_has_no_api(server):
    url, _ = server
    assert httpx.get(url + "/api/events").status_code == 404
    assert httpx.post(url + "/api/lock", json={"name": "x"}).status_code == 405


def test_client_addr_trusts_forwarded_for_only_from_local_proxy():
    assert client_addr("127.0.0.1", "10.1.2.3") == "10.1.2.3"
    assert client_addr("::1", "203.0.113.9, 10.1.2.3") == "10.1.2.3"  # nginx appends the peer
    assert client_addr("127.0.0.1", None) == "127.0.0.1"
    assert client_addr("10.9.9.9", "10.1.2.3") == "10.9.9.9"  # forged by a client: ignored


def test_lock_names_editor_by_forwarded_address(tmp_path):
    class Api:
        def take_lock(self, body, addr):
            self.addr = addr
            return {"token": "t", "took_over_from": None}

    api = Api()
    srv = make_server("127.0.0.1", 0, tmp_path, api=api)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        r = httpx.post(
            f"http://127.0.0.1:{srv.server_port}/api/lock",
            json={"name": ""},
            headers={"X-Forwarded-For": "10.1.2.3"},
        )
        assert r.status_code == 200
        assert api.addr == "10.1.2.3"
    finally:
        srv.shutdown()
        srv.server_close()
