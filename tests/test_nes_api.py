import io
import json
from datetime import UTC, datetime, timedelta

import httpx
import polars as pl
import pytest

from aibol.sources.nes_api import HistoryCache, NesApi, fetch_events, history_cruises


def _event(i):
    return {
        "cruise": "en727",
        "message_id": i,
        "time": (datetime(2025, 1, 24, 10, tzinfo=UTC) + timedelta(minutes=i)).isoformat(),
        "instrument": "Bongo Net",
        "action": "deploy" if i % 2 == 0 else "recover",
        "station": "L4",
        "cast": "B1",
        "comment": None,
        "latitude": 40.69,
        "longitude": -70.88,
    }


def paged_handler(total: int, page: int):
    """Recorded-style responses: `total` events split into pages of `page` rows."""
    rows = [_event(i) for i in range(total)]

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/data/events"):
            offset = int(request.url.params.get("cursor") or 0)
            chunk = rows[offset : offset + page]
            nxt = offset + page
            meta = {"row_count": total, "next_cursor": str(nxt) if nxt < total else None}
            return httpx.Response(200, json={"meta": meta, "data": chunk})
        if path.endswith("/data/casts"):
            data = [
                {
                    "cruise": "en727",
                    "cast": "1",
                    "time": "2025-01-24T10:00:00Z",
                    "nearest_station": "L4",
                    "max_depth_m": 70.0,
                }
            ]
            return httpx.Response(200, json={"meta": {"row_count": 1}, "data": data})
        if path.endswith("/files/en727/underway.parquet"):
            buf = io.BytesIO()
            pl.DataFrame(
                {
                    "time": ["2025-01-24T10:00:00Z", "2025-01-24T10:01:00Z"],
                    "latitude": [40.69, 40.70],
                    "longitude": [-70.88, -70.88],
                    "speed_over_ground": [0.2, 0.3],
                }
            ).with_columns(pl.col("time").str.to_datetime(time_zone="UTC")).write_parquet(buf)
            return httpx.Response(200, content=buf.getvalue())
        if path.endswith("/stations"):
            st = [{"station": "L4", "latitude": 40.6933, "longitude": -70.8833}]
            return httpx.Response(200, json={"count": 1, "stations": st})
        if path.endswith("/cruises"):
            cr = [
                {"cruise": "en727", "cruise_type": "NES-LTER", "datasets": {"events": 200}},
                {"cruise": "ar91", "cruise_type": "Opportunistic", "datasets": {"events": 3}},
                {"cruise": "hrs2607", "cruise_type": "NES-LTER", "datasets": {"underway": 9}},
            ]
            return httpx.Response(200, json={"count": 3, "cruises": cr})
        return httpx.Response(404)

    return handler


def api_for(handler) -> NesApi:
    return NesApi("http://api.test/api/v3", httpx.Client(transport=httpx.MockTransport(handler)))


def test_multi_page_fetch_returns_every_row():
    api = api_for(paged_handler(total=2350, page=1000))
    rows = api.fetch("events", cruise="en727")
    assert len(rows) == 2350
    assert [r["message_id"] for r in rows] == list(range(2350))


def test_short_read_is_an_error():
    def handler(request):
        return httpx.Response(200, json={"meta": {"row_count": 5}, "data": [_event(0)]})

    with pytest.raises(RuntimeError, match="reports 5 rows"):
        api_for(handler).fetch("events", cruise="en727")


def test_fetch_events_types():
    df = fetch_events(api_for(paged_handler(10, 4)), "en727")
    assert df.height == 10
    assert df.schema["time"] == pl.Datetime("us", "UTC")
    assert df["station"].to_list()[0] == "L4"


def test_history_cruises_filters_by_type_and_events():
    api = api_for(paged_handler(1, 1))
    assert history_cruises(api, ["NES-LTER"], None) == ["en727"]
    assert history_cruises(api, ["NES-LTER"], ["AR99"]) == ["ar99"]


def test_cache_build_and_offline_read(tmp_path):
    cache = HistoryCache(tmp_path / "history")
    meta = cache.build(api_for(paged_handler(1500, 1000)), ["en727"], log=lambda *_: None)
    assert meta["rows"] == {"events": 1500, "casts": 1, "track": 2}
    assert meta["problems"] == []
    assert json.loads((tmp_path / "history" / "meta.json").read_text())["cruises"] == ["en727"]

    # Reading needs no network: a fresh cache object on the same directory.
    offline = HistoryCache(tmp_path / "history")
    assert offline.exists()
    assert offline.load("events").height == 1500
    assert offline.load("track")["speed_over_ground"].to_list() == [0.2, 0.3]
