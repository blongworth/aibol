import csv
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from aibol.events.activities import build_activities
from aibol.events.normalize import Event, Normalizer
from aibol.events.track import Fix, Track
from aibol.events.visits import current_status, process_cruise, resolve_events
from aibol.sources.stations import StationTable

ST = StationTable.packaged()
NORM = Normalizer.from_yaml()
T0 = datetime(2025, 1, 24, 10, 0, tzinfo=UTC)
L4, L5 = ST.lookup("L4"), ST.lookup("L5")


def ev(minutes, instrument, action, station="L4", where=None):
    s = where or ST.lookup(station) or L4
    return Event(T0 + timedelta(minutes=minutes), instrument, action, station, None, s.lat, s.lon)


def acts(events, track=None):
    norm = resolve_events(events, NORM, ST, 1.0)
    return build_activities(norm, ST, track, 1.0)


# --- normalization -------------------------------------------------------


def test_ring_net_spelling_variants_are_one_instrument():
    a = NORM.normalize(Event(T0, "Ring net", "deploy"))
    b = NORM.normalize(Event(T0, "Ring Net", "deploy"))
    assert a.activity == b.activity == "Ring Net"
    assert a.kind == b.kind == "activity"


def test_unmapped_instrument_kept_and_reported():
    n = Normalizer.from_yaml()
    out = n.normalize(Event(T0, "Glider recovery thing", "deploy"))
    assert out.kind == "unmapped"
    assert out.activity == "Glider recovery thing"
    assert n.unmapped == {"Glider recovery thing"}


def test_ignored_instrument_is_not_unmapped():
    n = Normalizer.from_yaml()
    assert n.normalize(Event(T0, "IFCB continuous", "start")).kind == "ignored"
    assert n.unmapped == set()


def test_action_names_normalized():
    assert NORM.normalize(Event(T0, "Sting Ray", "deploy towed")).action == "deploy"
    assert NORM.normalize(Event(T0, "GO pCO2 8050", "end")).action == "stop"


# --- activities ----------------------------------------------------------


def test_net_tow_duration():
    a = acts([ev(0, "Bongo Net", "deploy"), ev(40, "Bongo Net", "recover")])
    assert len(a) == 1
    assert a[0].duration_min == 40
    assert a[0].end_kind == "logged" and a[0].status == "complete"


def test_ctd_end_inferred_from_next_event_at_station():
    a = acts([ev(0, "CTD911", "deploy"), ev(75, "Bongo Net", "deploy")])
    ctd = a[0]
    assert ctd.activity == "CTD"
    assert ctd.end == T0 + timedelta(minutes=75)
    assert ctd.end_kind == "inferred" and ctd.status == "complete"


def test_ctd_end_inferred_from_departure_on_track():
    fixes = [Fix(T0 + timedelta(minutes=m), L4.lat, L4.lon) for m in range(0, 50, 5)]
    fixes += [Fix(T0 + timedelta(minutes=m), L4.lat - 0.05 * (m - 45), L4.lon) for m in (50, 55)]
    a = acts([ev(0, "CTD911", "deploy")], Track(fixes))
    assert a[0].end_kind == "inferred"
    assert a[0].end == T0 + timedelta(minutes=50)


def test_unpaired_start_not_used():
    a = acts([ev(0, "Bongo Net", "deploy"), ev(120, "CTD911", "deploy", "L5")])
    bongo = next(x for x in a if x.activity == "Bongo Net")
    assert bongo.status == "unpaired"
    assert bongo.duration_min is None


def test_activity_in_progress_is_current():
    log = process_cruise([ev(0, "CTD911", "deploy"), ev(50, "Bongo Net", "deploy")], NORM, ST)
    cur = current_status(log, ST)
    assert cur.station == "L4"
    assert cur.activity.activity == "Bongo Net"
    assert cur.activity.start == T0 + timedelta(minutes=50)
    assert [a.activity for a in cur.completed_here] == ["CTD"]


def test_free_text_station_assigned_to_visit():
    near_l5 = Event(T0, "CTD911", "deploy", "L5 underway", None, L5.lat + 0.004, L5.lon)
    log = process_cruise([near_l5], NORM, ST)
    assert [v.station for v in log.visits] == ["L5"]


def test_overlapping_logs_keep_non_blocking_out_of_visits():
    log = process_cruise(
        [
            ev(0, "Sting Ray", "deploy towed", "L4"),
            ev(60, "Sting Ray", "recover", "L5"),
            ev(70, "CTD911", "deploy", "L5"),
        ],
        NORM,
        ST,
    )
    assert [v.station for v in log.visits] == ["L5"]
    tow = next(a for a in log.activities if a.activity == "Sting Ray")
    assert tow.duration_min == 60 and not tow.blocking


# --- en727 fixture -------------------------------------------------------

FIXTURE = Path(__file__).parent / "data" / "en727_events.csv"


def load_fixture() -> list[Event]:
    out = []
    for r in csv.DictReader(FIXTURE.open()):
        out.append(
            Event(
                datetime.fromisoformat(r["time"]),
                r["instrument"],
                r["action"],
                r["station"] or None,
                r["cast"] or None,
                float(r["latitude"]) if r["latitude"] else None,
                float(r["longitude"]) if r["longitude"] else None,
                r["comment"] or None,
                r["cruise"],
            )
        )
    return out


@pytest.fixture(scope="module")
def en727():
    return process_cruise(load_fixture(), Normalizer.from_yaml(), ST)


def test_en727_visits_follow_transect(en727):
    stations = [v.station for v in en727.visits]
    assert stations[0] == "L1"
    assert {"L1", "L2", "L4", "L5", "L6", "L9", "L11"} <= set(stations)
    # No two consecutive visits at the same station.
    assert all(a != b for a, b in zip(stations, stations[1:], strict=False))


def test_en727_net_durations_plausible(en727):
    bongos = [a for a in en727.activities if a.activity == "Bongo Net" and a.status == "complete"]
    assert len(bongos) >= 10
    assert all(3 <= a.duration_min <= 90 for a in bongos)  # L1 tows are ~5 min


def test_en727_nothing_in_progress_at_end(en727):
    cur = current_status(en727, ST, 41.49, -71.42)  # ship back at the dock
    assert cur.station is None
    assert cur.in_progress == []
    assert en727.unmapped == set()
