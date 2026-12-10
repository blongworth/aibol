import json
import threading

import httpx
import pytest

from aibol.web.serve import make_server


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


# --- 10.3 events list API --------------------------------------------------


@pytest.fixture
def editing(tmp_path):
    from aibol.events.normalize import Normalizer
    from aibol.sources.stations import StationTable
    from aibol.web.editor import EventsEditor

    def start(allow=True):
        plan = tmp_path / "plan" / "events.csv"
        plan.parent.mkdir(exist_ok=True)
        plan.write_text("station,event,status\nL1,CTD,done\nL5,IKMT,\n")
        ed = EventsEditor(
            plan, StationTable.packaged(), Normalizer.from_yaml(), "America/New_York", 2.0, allow
        )
        srv = make_server("127.0.0.1", 0, tmp_path, ed)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        return f"http://127.0.0.1:{srv.server_port}/api/events", plan

    servers = []
    yield start
    for srv in servers:
        srv.shutdown()
        srv.server_close()


def test_events_read_and_save(editing):
    api, plan = editing()
    got = httpx.get(api).json()
    assert [r["station"] for r in got["rows"]] == ["L1", "L5"] and got["editable"]
    assert "L5" in got["stations"] and "CTD" in got["events"]
    rows = got["rows"]
    rows[1]["expected_start"] = "2026-11-20T22:00"  # local, America/New_York
    rows.append({"station": "L6", "event": "CTD"})
    r = httpx.put(api, json={"version": got["version"], "rows": rows})
    assert r.status_code == 200, r.text
    text = plan.read_text()
    assert "L5,IKMT,,,,,2026-11-21T03:00Z," in text and text.strip().endswith("L6,CTD,,,,,,")
    assert len(list((plan.parent / "backups").iterdir())) == 1
    again = httpx.get(api).json()
    assert again["version"] == r.json()["version"]
    assert again["rows"][1]["expected_start"] == "2026-11-20T22:00"


def test_events_invalid_not_written(editing):
    api, plan = editing()
    before = plan.read_text()
    got = httpx.get(api).json()
    rows = got["rows"] + [{"station": "Nowhere", "event": "CTD"}]
    r = httpx.put(api, json={"version": got["version"], "rows": rows})
    assert r.status_code == 422
    assert "row 3" in r.json()["errors"][0] and "Nowhere" in r.json()["errors"][0]
    assert plan.read_text() == before


def test_events_conflict(editing):
    api, plan = editing()
    got = httpx.get(api).json()
    plan.write_text(plan.read_text() + "L7,CTD,\n")  # someone else edits
    r = httpx.put(api, json={"version": got["version"], "rows": got["rows"]})
    assert r.status_code == 409
    assert "L7" in plan.read_text()


def test_events_disabled(editing):
    api, plan = editing(allow=False)
    got = httpx.get(api).json()
    assert got["editable"] is False
    r = httpx.put(api, json={"version": got["version"], "rows": []})
    assert r.status_code == 403 and "L5" in plan.read_text()


def test_events_needs_json(editing):
    api, plan = editing()
    r = httpx.put(
        api, content=b"rows=", headers={"Content-Type": "application/x-www-form-urlencoded"}
    )
    assert r.status_code == 415
    assert httpx.post(api, json={}).status_code == 405


def test_events_ids_assigned_and_kept(editing):
    api, plan = editing()
    got = httpx.get(api).json()
    assert [r["id"] for r in got["rows"]] == ["", ""]  # a file written before ids
    r = httpx.put(api, json={"version": got["version"], "rows": got["rows"]})
    ids = r.json()["ids"]
    assert len(set(ids)) == 2 and all(i.startswith("e") for i in ids)
    assert r.json()["modified"]
    got = httpx.get(api).json()
    assert [r["id"] for r in got["rows"]] == ids
    rows = got["rows"][::-1] + [{"station": "L6", "event": "CTD"}]  # reorder and add
    r = httpx.put(api, json={"version": got["version"], "rows": rows})
    assert r.json()["ids"][:2] == ids[::-1]
    assert r.json()["ids"][2] not in ids
    assert plan.read_text().splitlines()[1].startswith(f"{ids[1]},L5,IKMT")


def test_events_duplicate_ids_refused(editing):
    api, plan = editing()
    got = httpx.get(api).json()
    rows = got["rows"]
    rows[0]["id"] = rows[1]["id"] = "e000001"
    r = httpx.put(api, json={"version": got["version"], "rows": rows})
    assert r.status_code == 422 and "also used by row 1" in r.json()["errors"][0]


def test_events_backups_pruned(editing, monkeypatch):
    import aibol.web.editor

    monkeypatch.setattr(aibol.web.editor, "MAX_BACKUPS", 3)
    api, plan = editing()
    for _ in range(5):
        got = httpx.get(api).json()
        assert httpx.put(api, json={"version": got["version"], "rows": got["rows"]}).is_success
    assert len(list((plan.parent / "backups").iterdir())) == 3
