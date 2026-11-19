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
