"""Monte Carlo walk through the remaining events.

Each run starts from the current state (activity in progress, on station, or
in transit) and steps through the pending rows of the events list in order:

    transit -> arrive -> approach -> activities -> station overhead -> depart -> transit ...

Durations and leg speeds are drawn from the models. The point estimate of each
time is the median over runs; P10 and P90 bound the interval.

Each predicted time also carries a basis, the weakest input it depends on:
history > plan-based > no-estimate. An interval is meaningful only for history.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal

from aibol.geo import distance_nm
from aibol.model.durations import Basis, DurationModel
from aibol.model.transit import TransitModel
from aibol.plan.models import Plan, PlanRow

Kind = Literal["arrive", "activity", "depart"]
RANK = {"history": 2, "plan-based": 1, "no-estimate": 0}
BY_RANK = {v: k for k, v in RANK.items()}


def weakest(a: Basis, b: Basis) -> Basis:
    return BY_RANK[min(RANK[a], RANK[b])]


@dataclass
class PredEvent:
    id: str
    kind: Kind
    station: str
    activity: str | None
    row: PlanRow | None
    start_basis: Basis = "history"
    end_basis: Basis = "history"
    starts: list[float] = field(default_factory=list)  # minutes after now, one per run
    ends: list[float] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class StartState:
    now: datetime
    at_station: str | None  # station the ship is at now (None: in transit / unknown)
    ship_lat: float | None
    ship_lon: float | None
    sog_kn: float | None  # smoothed speed over ground


def _quantile(sorted_vals: list[float], q: float) -> float:
    i = min(len(sorted_vals) - 1, max(0, round(q * (len(sorted_vals) - 1))))
    return sorted_vals[i]


def summarize(values: list[float], now: datetime) -> tuple[datetime, datetime, datetime]:
    s = sorted(values)
    return tuple(now + timedelta(minutes=_quantile(s, q)) for q in (0.5, 0.1, 0.9))


def simulate(
    plan: Plan,
    start: StartState,
    durations: DurationModel,
    transit: TransitModel,
    radius_nm: float = 1.0,
    n_runs: int = 2000,
    seed: int = 42,
) -> list[PredEvent]:
    # Pending rows, grouped into visits in list order.
    visits: list[tuple[str, float, float, list[PlanRow]]] = []
    for v in plan.visits:
        rows = [r for r in v.rows if r.state in ("pending", "in_progress")]
        if rows:
            visits.append((v.station, v.lat, v.lon, rows))
    if not visits:
        return []

    # Build the event skeleton once (bases do not depend on the draws).
    events: list[PredEvent] = []
    running: Basis = "history"
    plan_steps = []  # per visit: (lat, lon, arrive event or None, [(row, event, estimate)], depart)
    approach = durations.approach()
    overhead = durations.overhead()
    for i, (station, lat, lon, rows) in enumerate(visits):
        here_now = i == 0 and start.at_station == station
        arrive = None
        if not here_now:
            if i == 0 and (start.ship_lat is None or start.ship_lon is None):
                tb: Basis = "no-estimate"
            else:
                tb = "history" if transit.has_history else "plan-based"
            running = weakest(running, tb)
            arrive = PredEvent(f"arrive-{rows[0].id}", "arrive", station, None, None)
            arrive.start_basis = arrive.end_basis = running
            events.append(arrive)
            running = weakest(running, approach.basis)
        steps = []
        for r in rows:
            est = durations.estimate(r.activity, r.duration_min)
            ev = PredEvent(r.id, "activity", station, r.activity, r)
            ev.start_basis = running
            if r.blocking:
                running = weakest(running, est.basis)
                if est.basis == "no-estimate":
                    ev.notes.append("no duration estimate: counted as 0 minutes")
            ev.end_basis = running
            events.append(ev)
            steps.append((r, ev, est))
        running = weakest(running, overhead.basis)
        depart = PredEvent(f"depart-{rows[-1].id}", "depart", station, None, None)
        depart.start_basis = depart.end_basis = running
        events.append(depart)
        plan_steps.append((lat, lon, arrive, steps, depart))

    rng = random.Random(seed)
    for _ in range(n_runs):
        t = 0.0
        lat, lon = start.ship_lat, start.ship_lon
        for i, (slat, slon, arrive, steps, depart) in enumerate(plan_steps):
            if arrive is not None:
                if lat is None or lon is None:
                    leg_min = 0.0
                else:
                    if i == 0:
                        d = max(0.0, distance_nm(lat, lon, slat, slon) - radius_nm)
                    else:
                        d = max(0.0, distance_nm(lat, lon, slat, slon) - 2 * radius_nm)
                    draw = transit.leg(rng, d, start.sog_kn, active=(i == 0))
                    leg_min = draw.minutes
                    if draw.note and draw.note not in arrive.notes:
                        arrive.notes.append(draw.note)
                t += leg_min
                arrive.starts.append(t)
                arrive.ends.append(t)
                t += approach.draw(rng)
            for r, ev, est in steps:
                if r.state == "in_progress" and r.actual_start is not None:
                    elapsed = (start.now - r.actual_start).total_seconds() / 60
                    s = -elapsed
                    dur = elapsed + est.draw_remaining(rng, elapsed)
                else:
                    s = t
                    dur = est.draw(rng) if r.blocking else 0.0
                ev.starts.append(s)
                ev.ends.append(s + dur)
                if r.blocking:
                    t = max(t, s + dur)
            if arrive is not None:
                t += overhead.draw(rng)  # gaps and time after the last activity
            depart.starts.append(t)
            depart.ends.append(t)
            lat, lon = slat, slon
    return events
