from datetime import UTC, datetime, timedelta

import pytest

from aibol.events.activities import Activity
from aibol.model.durations import DurationModel
from aibol.model.tows import TowSpeedModel
from aibol.sources.stations import StationTable

ST = StationTable.packaged()
T0 = datetime(2025, 1, 24, 10, 0, tzinfo=UTC)


def tow(minutes, start="L1.5", end="L4.5", *, end_pos=None, start_pos=None, cruise="x"):
    s = ST.lookup(start)
    e = ST.lookup(end)
    slat, slon = start_pos if start_pos is not None else (s.lat, s.lon)
    elat, elon = end_pos if end_pos is not None else (e.lat, e.lon)
    return Activity(
        "Sting Ray",
        start,
        T0,
        T0 + timedelta(minutes=minutes),
        "logged",
        "complete",
        True,
        cruise=cruise,
        lat=slat,
        lon=slon,
        tow=True,
        end_lat=elat,
        end_lon=elon,
        end_station=end,
    )


def test_exclusion_reasons():
    l15 = ST.lookup("L1.5")
    acts = [
        tow(480, end_pos=(None, None)),
        tow(480, start_pos=(None, None)),
        tow(30),
        tow(98 * 60, end_pos=(l15.lat + 0.02, l15.lon)),  # 1.2 nm in 98 h
        tow(60),  # ~30 nm in 1 h: far too fast
    ]
    m = TowSpeedModel.build(acts, [])
    reasons = [x.reason for x in m.excluded]
    assert reasons[0] == "missing an end position"
    assert reasons[1] == "missing a start position"
    assert reasons[2].startswith("shorter than 60")
    assert reasons[3].startswith("too short a distance for a transect tow")
    assert reasons[4].startswith("speed") and "outside 1.5-7 kn" in reasons[4]
    assert m.samples == [] and not m.has_history
    assert m.summary()["basis"] == "no-estimate"
    assert len(m.summary()["excluded"]) == 5


def test_median_on_known_samples():
    # L1.5 -> L4.5 is ~30 nm; these lengths give 3, 3.75, 4.5, 5 and 6 kn.
    from aibol.geo import distance_nm

    l15, l45 = ST.lookup("L1.5"), ST.lookup("L4.5")
    d = distance_nm(l15.lat, l15.lon, l45.lat, l45.lon)
    acts = [tow(d / kn * 60) for kn in (3, 3.75, 4.5, 5, 6)]
    m = TowSpeedModel.build(acts, [], min_samples=5)
    assert m.has_history
    assert m.median_kn == pytest.approx(4.5)
    assert m.summary()["n"] == 5


def test_current_tows_weighted():
    from aibol.geo import distance_nm

    l15, l45 = ST.lookup("L1.5"), ST.lookup("L4.5")
    d = distance_nm(l15.lat, l15.lon, l45.lat, l45.lon)
    past = [tow(d / 3 * 60) for _ in range(3)]
    now = [tow(d / 5 * 60) for _ in range(2)]
    m = TowSpeedModel.build(past, now, min_samples=5, current_weight=3.0)
    assert m.median_kn == pytest.approx(5)  # 6 of 9 weight at 5 kn


def test_long_tow_is_not_an_activity_outlier():
    long = tow(13.4 * 60)
    d = DurationModel([long], [], min_samples=1, max_duration_min=600)
    assert d.excluded == []
    assert "Sting Ray" not in d.samples
    m = TowSpeedModel.build([long], [], min_samples=1)
    assert len(m.samples) == 1  # ~30 nm in 13.4 h is 2.2 kn, plausible


def test_leg_with_a_tow_is_not_a_transit_sample():
    from aibol.events.visits import Visit, transit_legs
    from aibol.model.transit import TransitModel

    l11 = ST.lookup("L11")

    def act(name, station, m0, m1, **kw):
        return Activity(
            name,
            station,
            T0 + timedelta(minutes=m0),
            T0 + timedelta(minutes=m1),
            "logged",
            "complete",
            True,
            cruise="x",
            **kw,
        )

    ctd11, ctd6 = act("CTD", "L11", 0, 60), act("CTD", "L6", 620, 680)
    t = act("Sting Ray", "L11", 90, 570, tow=True, lat=l11.lat, lon=l11.lon)
    v11 = Visit("L11", [ctd11], T0, T0 + timedelta(minutes=95), True)
    v6 = Visit("L6", [ctd6], T0 + timedelta(minutes=600), None, True)
    legs = transit_legs([v11, v6], ST, 1.0, activities=[ctd11, t, ctd6])
    assert len(legs) == 1 and legs[0].during_tow
    tm = TransitModel(legs, [], min_samples=1)
    assert tm.n_tow_legs == 1 and tm.speeds == []
    assert not transit_legs([v11, v6], ST, 1.0, activities=[ctd11, ctd6])[0].during_tow
