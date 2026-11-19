from datetime import UTC, datetime, timedelta

import httpx
import pytest

from aibol.events.track import Fix
from aibol.sources.ship import ShipClient, ShipMonitor, ship_state, smoothed_sog

NOW = datetime(2025, 1, 24, 12, 0, tzinfo=UTC)


def rows(n=31, step_s=60, end=NOW, sog=10.0):
    return [
        {
            "t": (end - timedelta(seconds=step_s * (n - 1 - i))).isoformat(),
            "lat": 40.5 + i * 0.0028,  # ~10 kn northward at 1 fix/min
            "lon": -70.88,
            "sog": sog,
            "cog": 0.0,
        }
        for i in range(n)
    ]


def client_for(payload=None, fail=False) -> ShipClient:
    def handler(request):
        if fail:
            raise httpx.ConnectError("refused")
        assert request.url.path == "/api/positions"
        return httpx.Response(200, json=payload)

    return ShipClient(
        "http://ship.test", client=httpx.Client(transport=httpx.MockTransport(handler))
    )


def test_client_parses_positions():
    fixes = client_for(rows(3)).positions()
    assert len(fixes) == 3
    assert fixes[-1].time == NOW
    assert fixes[-1].sog_kn == 10.0


def test_fresh_fix():
    fixes = client_for(rows(3, end=NOW - timedelta(seconds=30))).positions()
    st = ship_state(fixes, NOW, 10, 30, 20)
    assert st.status == "fresh"
    assert st.time == NOW - timedelta(seconds=30)
    assert st.sog_kn == 10.0 and st.cog_deg == 0.0


def test_smoothed_speed_is_time_weighted():
    t = NOW - timedelta(minutes=30)
    # 8 kn for 20 minutes, then 11 kn for 10 minutes.
    fixes = [Fix(t, 40, -70, 8.0), Fix(t + timedelta(minutes=20), 40, -70, 11.0)]
    assert smoothed_sog(fixes, NOW, 30) == pytest.approx((8 * 20 + 11 * 10) / 30)


def test_old_fix_is_stale_with_age():
    fixes = client_for(rows(5, end=NOW - timedelta(minutes=25))).positions()
    st = ship_state(fixes, NOW, 10, 30, 20)
    assert st.status == "stale"
    assert st.age_s == pytest.approx(25 * 60)


def test_service_unreachable_keeps_last_state():
    mon = ShipMonitor(client_for(rows(5)), 10, 30, 20)
    good = mon.poll(NOW)
    assert good.status == "fresh"
    mon.client = client_for(fail=True)
    st = mon.poll(NOW + timedelta(minutes=3))
    assert st.status == "unavailable"
    assert st.lat == good.lat
    assert st.age_s == pytest.approx(180)
    assert "unavailable" in st.error


def test_position_jump_flagged_and_excluded():
    r = rows(10)
    r[-1]["lat"] += 20 / 60  # 20 nm north of where it should be, one minute later
    r[-1]["sog"] = 10.0
    st = ship_state(client_for(r).positions(), NOW, 10, 30, 20)
    assert len(st.flagged) == 1
    assert "jump" in st.flagged[0].reason
    assert st.time == NOW - timedelta(minutes=1)  # the flagged fix is not used
    assert st.sog_smoothed_kn == pytest.approx(10.0)


def test_impossible_values_flagged():
    r = rows(3)
    r[0]["lat"] = 95.0
    r[1]["sog"] = 45.0
    st = ship_state(client_for(r).positions(), NOW, 10, 30, 20)
    assert [f.reason for f in st.flagged] == ["position out of range", "speed 45.0 kn above 20 kn"]
