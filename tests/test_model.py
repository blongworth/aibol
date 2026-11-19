import random
import statistics
from datetime import UTC, datetime, timedelta

import pytest

from aibol.events.activities import Activity
from aibol.events.visits import Leg
from aibol.model.durations import DurationModel
from aibol.model.transit import TransitModel, transit_minutes

T0 = datetime(2025, 1, 24, tzinfo=UTC)


def act(name, minutes, end_kind="logged", cruise="x"):
    return Activity(
        name, "L4", T0, T0 + timedelta(minutes=minutes), end_kind, "complete", True, cruise=cruise
    )


def test_enough_history_reports_quantiles():
    hist = [act("Bongo Net", m) for m in range(5, 45)]  # 40 samples, 5..44 min
    e = DurationModel(hist, []).estimate("Bongo Net")
    assert e.basis == "history" and e.n == 40 and e.n_current == 0
    assert e.median == 24.5 and e.quantile(0.1) == 8.5 and e.quantile(0.9) == 40.5


def test_logged_and_inferred_counted_separately():
    hist = [act("CTD", 30, "inferred") for _ in range(6)] + [act("CTD", 20) for _ in range(2)]
    e = DurationModel(hist, []).estimate("CTD")
    assert (e.n, e.n_logged, e.n_inferred) == (8, 2, 6)


def test_current_cruise_runs_long_moves_median():
    hist = [act("CTD", 30) for _ in range(20)]
    cur = [act("CTD", 60, cruise="now") for _ in range(8)]
    e = DurationModel(hist, cur, current_weight=3.0).estimate("CTD")
    assert e.n_current == 8
    assert e.median_history_only == 30
    assert e.median == 60  # 8*3 = 24 weight vs 20 for past cruises
    assert DurationModel(hist, cur, current_weight=1.0).estimate("CTD").median == 30


def test_negative_duration_excluded_and_listed():
    bad = Activity("Bongo Net", "L4", T0, T0 - timedelta(minutes=5), "logged", "complete", True)
    m = DurationModel([bad, act("Bongo Net", 20)], [])
    assert m.estimate("Bongo Net").n == 1
    assert len(m.excluded) == 1
    x = m.excluded[0]
    assert "negative" in x.reason and x.start == T0 and x.end == T0 - timedelta(minutes=5)


def test_too_long_excluded():
    m = DurationModel([act("CTD", 900)], [], max_duration_min=600)
    assert m.excluded[0].reason == "longer than the 600 min maximum"


def test_plan_fallback_for_new_activity_type():
    m = DurationModel([act("Ring Net", 20), act("Ring Net", 25)], [], min_samples=5)
    e = m.estimate("Ring Net", planned_min=90)
    assert e.basis == "plan-based" and e.median == 90 and e.n == 2


def test_no_information():
    e = DurationModel([], []).estimate("Glider recovery")
    assert e.basis == "no-estimate" and e.median is None
    assert e.draw(random.Random(1)) == 0.0


def test_remaining_time_never_negative():
    e = DurationModel([act("CTD", m) for m in (20, 30, 40, 50, 60)], []).estimate("CTD")
    rng = random.Random(3)
    draws = [e.draw_remaining(rng, 45) for _ in range(200)]
    assert min(draws) > 0 and set(round(d) for d in draws) <= {5, 15}
    assert e.draw_remaining(rng, 120) == 0.0  # outlasted every sample: ends now


# --- transit ----------------------------------------------------------------


def legs(speeds):
    return [Leg("x", "A", "B", s * 2, 120) for s in speeds]  # 2 h legs at each speed


def test_transit_minutes():
    assert transit_minutes(24, 10) == 144


def test_active_leg_median_follows_current_speed():
    tm = TransitModel(legs([6, 8, 9, 10, 11, 12, 14]), [])
    rng = random.Random(42)
    draws = [tm.leg(rng, 24, current_sog_kn=10, active=True) for _ in range(4000)]
    assert statistics.median(d.minutes for d in draws) == pytest.approx(144, rel=0.02)
    assert draws[0].basis == "history"


def test_stopped_ship_uses_distribution():
    tm = TransitModel(legs([8, 9, 10, 11, 12]), [])
    rng = random.Random(1)
    d = tm.leg(rng, 20, current_sog_kn=0.2, active=True)
    assert "stopped" in d.note
    assert 20 / 12 * 60 <= d.minutes <= 20 / 8 * 60


def test_no_leg_history_is_plan_based():
    tm = TransitModel([], [], default_kn=10)
    d = tm.leg(random.Random(1), 30)
    assert (d.minutes, d.basis) == (180, "plan-based")
    d = tm.leg(random.Random(1), 30, current_sog_kn=12, active=True)
    assert d.minutes == 150


# --- overhead and legs from a cruise with a track ---------------------------


def test_overhead_and_leg_speed_from_track():
    from aibol.events.normalize import Event, Normalizer
    from aibol.events.track import Fix, Track
    from aibol.events.visits import process_cruise, transit_legs
    from aibol.geo import distance_nm
    from aibol.sources.stations import StationTable

    st = StationTable.packaged()
    l4, l5 = st.lookup("L4"), st.lookup("L5")
    fixes = []
    # On station at L4 from 0 to 90 min, steam to L5 at 10 kn, on station at L5 after.
    for m in range(0, 91):
        fixes.append(Fix(T0 + timedelta(minutes=m), l4.lat, l4.lon))
    d = distance_nm(l4.lat, l4.lon, l5.lat, l5.lon)
    steam = d / 10 * 60
    for m in range(1, int(steam)):
        f = m / steam
        fixes.append(
            Fix(T0 + timedelta(minutes=90 + m), l4.lat + f * (l5.lat - l4.lat), l4.lon, 10.0)
        )
    t_arr = 90 + int(steam)
    for m in range(t_arr, t_arr + 120):
        fixes.append(Fix(T0 + timedelta(minutes=m), l5.lat, l5.lon))

    def ev(m, inst, action, s):
        return Event(T0 + timedelta(minutes=m), inst, action, s.name, None, s.lat, s.lon, None, "x")

    events = [
        ev(10, "CTD911", "deploy", l4),
        ev(50, "Bongo Net", "deploy", l4),
        ev(70, "Bongo Net", "recover", l4),
        ev(t_arr + 15, "CTD911", "deploy", l5),
    ]
    log = process_cruise(events, Normalizer.from_yaml(), st, Track(fixes), 1.0)
    v4 = log.visits[0]
    assert v4.from_track
    # Track says on station 0..~95 min; activities cover 10..70; departure when >1 nm away.
    assert 25 <= v4.overhead_min() <= 40
    lg = transit_legs(log.visits, st, 1.0)
    assert len(lg) == 1
    assert lg[0].speed_kn == pytest.approx(10, rel=0.05)  # circle-to-circle distance and time

    m = DurationModel(log.activities, [], min_samples=1, history_visits=log.visits)
    assert m.overhead().basis == "history"
    assert m.estimate("CTD").n == 1  # the L5 cast is still in progress
