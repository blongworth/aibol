# RESEARCH COPY of aibol.predict.simulate: passes station context to models that want it.
"""Monte Carlo walk through the remaining events.

Each run starts from the current state (activity in progress, on station, or
in transit) and steps through the pending rows of the events list in order:

    transit -> arrive -> approach -> activities -> station overhead -> depart -> transit ...

Durations and leg speeds are drawn from the models. The point estimate of each
time is the median over runs; P10 and P90 bound the interval.

Each run begins with `start_run` (model/base.py): durations, transit and tows,
in that order, on the run's main stream. Every draw of the run, the leg home
included, goes through the samplers it returns, so a model can hold state for
one run (a cruise effect) that all of that run's draws share. The leg home keeps
its own stream (seed + 1); the deadline runs (seed + 2) start their own runs.
The current models have no per-run state and draw nothing in `start_run`.

A tow (a row whose activity is `tow: true`) is the visit's last row. It takes
deployment allowance + time in the water + recovery allowance, in place of the
station overhead (and of the approach when the visit is only the tow). Its time
in the water is the first of its end conditions reached in that run: the end
station at a drawn tow speed, `end_time`, or `duration_min`. The ship then is at
the end station, or part-way along the line toward it when time ran out first,
and the next transit starts there.

Each predicted time also carries a basis, the weakest input it depends on:
history > manual > plan-based > no-estimate. An interval is meaningful only for history.

A row with an `expected_start` (the user's own estimate) is blended with the
model's start: the user's time counts fully when the activity is far ahead and
not at all when it is close (see `manual_weight`). The blended start is never
before the model's start, which is the end of the work before it; when the
user's time is later, the ship waits. Every event from the first one moved this
way has basis `manual`, since the user's time has no known spread.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal

from aibol.geo import along, distance_nm
from aibol.model.base import (
    DurationModelLike,
    RunModels,
    TowModelLike,
    TowRun,
    TransitModelLike,
    start_run,
)
from aibol.model.durations import Basis
from aibol.plan.models import Plan, PlanRow

Kind = Literal["arrive", "activity", "depart", "cruise-start", "cruise-end"]
EndCondition = Literal["station", "time", "length", "none"]
RANK = {"history": 3, "manual": 2, "plan-based": 1, "no-estimate": 0}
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
    weights: list[float] = field(default_factory=list)  # manual weight used, one per run
    tow: TowRuns | None = None  # tows only
    fits_share: float | None = None  # share of deadline runs that do this event's visit
    deadline: DeadlineRuns | None = None  # cruise-end only, when there is a planned arrival

    @property
    def manual_weight(self) -> float | None:
        return sum(self.weights) / len(self.weights) if self.weights else None


@dataclass
class TowRuns:
    """Per-run results for one tow: which end condition stopped it, and where."""

    start_lat: float
    start_lon: float
    end_station: str | None
    end_lat: float | None  # the end station's position
    end_lon: float | None
    deploy_min: float
    recover_min: float
    water_min: list[float] = field(default_factory=list)
    ended_by: list[EndCondition] = field(default_factory=list)
    covered_nm: list[float] = field(default_factory=list)
    stop_lat: list[float] = field(default_factory=list)  # where the ship is after the tow
    stop_lon: list[float] = field(default_factory=list)
    late: int = 0  # runs that deploy at or after the planned end time


@dataclass
class DeadlineRuns:
    """Runs with the planned arrival as a deadline: visits that don't fit are skipped.

    Times are minutes after now, one per run.
    """

    planned_min: float  # the planned arrival
    leave: list[float] = field(default_factory=list)  # start of the final transit to port
    arrive: list[float] = field(default_factory=list)
    earliest: list[float] = field(default_factory=list)  # arrival skipping all that can be
    done: list[int] = field(default_factory=list)  # runs that do each visit

    @property
    def n_runs(self) -> int:
        return len(self.arrive)


def tow_basis(row: PlanRow, tows: TowModelLike | None) -> Basis:
    """The weakest of the end conditions that can be used."""
    bases: list[Basis] = []
    if row.end_station and tows is not None and tows.has_history:
        bases.append("history")
    if row.end_time:
        bases.append("manual")
    if row.duration_min:
        bases.append("plan-based")
    if not bases:
        return "no-estimate"
    return BY_RANK[min(RANK[b] for b in bases)]


def _tow_run(
    rng: random.Random,
    row: PlanRow,
    tows: TowModelLike | None,
    tow_run: TowRun | None,
    now: datetime,
    in_water: float,
    from_lat: float,
    from_lon: float,
    elapsed: float = 0.0,
) -> tuple[float, EndCondition, float, float, float, bool]:
    """One run of a tow: (minutes in the water from `in_water`, what ended it, distance
    covered, stop position, deployed after its end time).

    `in_water` is minutes after now when the tow is (or was) in the water; for a tow
    in progress it is negative, `elapsed` is its time in the water so far and
    (from_lat, from_lon) is the ship's position now.
    """
    limits: list[tuple[float, EndCondition]] = []
    speed = tow_run.draw(rng) if tows is not None and tows.has_history else None
    dist = None
    if row.end_station:
        dist = distance_nm(from_lat, from_lon, row.end_lat, row.end_lon)
        if speed is not None:
            limits.append((dist / speed * 60, "station"))
    late = False
    if row.end_time is not None:
        left = (row.end_time - now).total_seconds() / 60 - max(in_water, 0.0)
        late = left <= 0 and elapsed == 0
        limits.append((max(0.0, left), "time"))
    if row.duration_min:
        limits.append((max(0.0, row.duration_min - elapsed), "length"))
    if not limits:
        return 0.0, "none", 0.0, from_lat, from_lon, late
    water, ended_by = min(limits, key=lambda x: x[0])
    if dist is None:
        return water, ended_by, 0.0, from_lat, from_lon, late
    covered = dist if (ended_by == "station" or speed is None) else speed * water / 60
    lat, lon = along(from_lat, from_lon, row.end_lat, row.end_lon, covered)
    return water, ended_by, min(covered, dist), lat, lon, late


def manual_weight(lead_min: float, full_h: float, zero_h: float) -> float:
    """Weight of the user's expected start: 1 at `full_h` or more ahead, 0 at `zero_h` or less."""
    if full_h <= zero_h:
        return 1.0 if lead_min > zero_h * 60 else 0.0
    return min(1.0, max(0.0, (lead_min / 60 - zero_h) / (full_h - zero_h)))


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
    durations: DurationModelLike,
    transit: TransitModelLike,
    radius_nm: float = 1.0,
    n_runs: int = 2000,
    seed: int = 42,
    manual_full_h: float = 12.0,
    manual_zero_h: float = 2.0,
    tows: TowModelLike | None = None,
) -> list[PredEvent]:
    # Pending rows, grouped into visits in list order.
    visits: list[tuple[str, float, float, list[PlanRow]]] = []
    for v in plan.visits:
        rows = [r for r in v.rows if r.state in ("pending", "in_progress")]
        if rows:
            visits.append((v.station, v.lat, v.lon, rows))
    dep = plan.depart if plan.depart is not None and plan.depart.state == "pending" else None
    arr = plan.arrive if plan.arrive is not None and plan.arrive.state == "pending" else None
    if not visits and arr is None:
        return []

    # Before sailing: start at the planned departure (never before now), from the port.
    events: list[PredEvent] = []
    t0, lat0, lon0 = 0.0, start.ship_lat, start.ship_lon
    in_port = False
    if dep is not None:
        in_port = lat0 is None or distance_nm(lat0, lon0, dep.lat, dep.lon) <= radius_nm
        if in_port:
            lat0, lon0 = dep.lat, dep.lon
        cs = PredEvent("cruise-start", "cruise-start", dep.station, None, dep)
        if dep.expected_start is not None:
            u = (dep.expected_start - start.now).total_seconds() / 60
            t0 = max(0.0, u)
            if u < 0 and in_port:
                cs.notes.append("departure is later than planned")
        cs.starts, cs.ends = [t0] * n_runs, [t0] * n_runs
        events.append(cs)

    # Build the event skeleton once (bases do not depend on the draws).
    running: Basis = "history"
    plan_steps = []  # per visit: (lat, lon, arrive event or None, [(row, event, estimate)], depart)
    keep: list[bool] = []  # visits the deadline runs never skip: the ship is there, or work runs
    approach = durations.approach()
    overhead = durations.overhead()
    for i, (station, lat, lon, rows) in enumerate(visits):
        towing_now = rows[0].tow and rows[0].state == "in_progress"
        here_now = i == 0 and (start.at_station == station or towing_now)
        tow_only = len(rows) == 1 and rows[0].tow
        arrive = None
        if not here_now:
            if i == 0 and (lat0 is None or lon0 is None):
                tb: Basis = "no-estimate"
            else:
                tb = "history" if transit.has_history else "plan-based"
            running = weakest(running, tb)
            arrive = PredEvent(f"arrive-{rows[0].id}", "arrive", station, None, None)
            arrive.start_basis = arrive.end_basis = running
            events.append(arrive)
            if not tow_only:
                running = weakest(running, approach.basis)
        steps = []
        for r in rows:
            ev = PredEvent(r.id, "activity", station, r.activity, r)
            ev.start_basis = running
            if r.tow:
                est = None
                running = weakest(running, tow_basis(r, tows))
                if not r.end_conditions:
                    ev.notes.append("tow has no end station, end time or length: no estimate")
                elif r.end_station and not (tows is not None and tows.has_history):
                    ev.notes.append("no tow speed history: time to the end station unknown")
                ev.tow = TowRuns(
                    lat, lon, r.end_station, r.end_lat, r.end_lon, r.deploy_min, r.recover_min
                )
                ev.end_basis = running
                events.append(ev)
                steps.append((r, ev, est))
                continue
            est = (durations.estimate(r.activity, r.duration_min, station=station)
                   if getattr(durations, 'by_station', False) else durations.estimate(r.activity, r.duration_min))
            if r.blocking:
                running = weakest(running, est.basis)
                if est.basis == "no-estimate":
                    ev.notes.append("no duration estimate: counted as 0 minutes")
            ev.end_basis = running
            events.append(ev)
            steps.append((r, ev, est))
        if not rows[-1].tow:
            running = weakest(running, overhead.basis)
        depart = PredEvent(f"depart-{rows[-1].id}", "depart", station, None, None)
        depart.start_basis = depart.end_basis = running
        events.append(depart)
        plan_steps.append((lat, lon, arrive, steps, depart))
        keep.append(i == 0 and (here_now or any(r.state == "in_progress" for r in rows)))

    leg_from = []
    for i, (station, _lat, _lon, rows) in enumerate(visits):
        if i == 0:
            leg_from.append(start.at_station)
        else:
            prev = visits[i - 1][3][-1]
            leg_from.append(prev.end_station if prev.tow and prev.end_station else visits[i - 1][0])
    last_station = None
    if visits:
        lr = visits[-1][3][-1]
        last_station = lr.end_station if lr.tow and lr.end_station else visits[-1][0]
    ctx = getattr(transit, 'by_leg', False)

    cruise_end = None
    if arr is not None:
        no_position = not plan_steps and (lat0 is None or lon0 is None)
        tb = "no-estimate" if no_position else ("history" if transit.has_history else "plan-based")
        cruise_end = PredEvent("cruise-end", "cruise-end", arr.station, None, arr)
        cruise_end.start_basis = cruise_end.end_basis = weakest(running, tb)

    def walk(rng, run: RunModels, i, t, lat, lon, on_circle, record, first):
        """One visit of one run from (t, lat, lon). `record` writes the times to the events."""
        slat, slon, arrive, steps, depart = plan_steps[i]
        if arrive is not None:
            if lat is None or lon is None:
                leg_min = 0.0
            else:
                gap = 2 * radius_nm if on_circle else radius_nm
                d = max(0.0, distance_nm(lat, lon, slat, slon) - gap)
                kw = dict(from_station=leg_from[i], to_station=visits[i][0]) if ctx else {}
                draw = run.transit.leg(rng, d, start.sog_kn, active=(first and not in_port), **kw)
                leg_min = draw.minutes
                if record and draw.note and draw.note not in arrive.notes:
                    arrive.notes.append(draw.note)
            t += leg_min
            if record:
                arrive.starts.append(t)
                arrive.ends.append(t)
            if not (len(steps) == 1 and steps[0][0].tow):
                t += run.durations.draw(approach, rng)
        end_lat, end_lon, end_on_circle = slat, slon, True
        for r, ev, est in steps:
            running_now = r.state == "in_progress" and r.actual_start is not None
            s = t
            if not running_now:
                if r.expected_start is not None:
                    u = (r.expected_start - start.now).total_seconds() / 60
                    w = manual_weight(max(u, s), manual_full_h, manual_zero_h)
                    later = u > s  # an earlier time is not possible: the model's is used
                    if later:
                        s += w * (u - s)
                    if record:
                        ev.weights.append(w if later else 0.0)
            if r.tow:
                t, end_lat, end_lon, ended_by = _step_tow(
                    rng, r, ev, tows, run.tows, start, s, slat, slon, record
                )
                end_on_circle = ended_by == "station" or not r.end_station
                continue
            if running_now:
                elapsed = (start.now - r.actual_start).total_seconds() / 60
                s = -elapsed
                dur = elapsed + run.durations.draw_remaining(est, rng, elapsed)
            else:
                dur = run.durations.draw(est, rng) if r.blocking else 0.0
            if record:
                ev.starts.append(s)
                ev.ends.append(s + dur)
            if r.blocking:
                t = max(t, s + dur)
        if arrive is not None and not steps[-1][0].tow:
            t += run.durations.draw(overhead, rng)  # gaps and time after the last activity
        if record:
            depart.starts.append(t)
            depart.ends.append(t)
        return t, end_lat, end_lon, end_on_circle

    def home(rng, run: RunModels, lat, lon, on_circle, active):
        """The transit back to port, ending at its circle: (minutes, note)."""
        if lat is None or lon is None:
            return 0.0, ""
        gap = 2 * radius_nm if on_circle else radius_nm
        d = max(0.0, distance_nm(lat, lon, arr.lat, arr.lon) - gap)
        kw = dict(from_station=last_station, to_station=arr.station) if ctx else {}
        draw = run.transit.leg(rng, d, start.sog_kn, active=active, **kw)
        return draw.minutes, draw.note

    rng = random.Random(seed)
    rng_end = random.Random(seed + 1)  # own draws: an Arrive row leaves the rest unchanged
    for _ in range(n_runs):
        run = start_run(rng, durations, transit, tows)
        t, lat, lon, on_circle = t0, lat0, lon0, False
        for i in range(len(plan_steps)):
            t, lat, lon, on_circle = walk(rng, run, i, t, lat, lon, on_circle, True, i == 0)
        if cruise_end is not None:
            # The run's own samplers (a per-run effect applies here too), on its own stream.
            active = not plan_steps and not in_port
            leg_min, note = home(rng_end, run, lat, lon, on_circle, active)
            t += leg_min
            if note and note not in cruise_end.notes:
                cruise_end.notes.append(note)
            cruise_end.starts.append(t)
            cruise_end.ends.append(t)

    if cruise_end is not None and arr.expected_start is not None:
        dl = DeadlineRuns((arr.expected_start - start.now).total_seconds() / 60)
        dl.done = [0] * len(plan_steps)
        rng_dl = random.Random(seed + 2)  # own draws: the as-written runs are unchanged
        for _ in range(n_runs):
            run = start_run(rng_dl, durations, transit, tows)  # its own per-run state
            t, lat, lon, on_circle = t0, lat0, lon0, False
            first = True
            h, _ = home(rng_dl, run, lat, lon, on_circle, not in_port)  # going to port now
            earliest = t + h
            for i in range(len(plan_steps)):
                nt, nlat, nlon, noc = walk(rng_dl, run, i, t, lat, lon, on_circle, False, first)
                nh, _ = home(rng_dl, run, nlat, nlon, noc, False)
                if keep[i] or nt + nh <= dl.planned_min:
                    t, lat, lon, on_circle, h, first = nt, nlat, nlon, noc, nh, False
                    dl.done[i] += 1
                    if keep[i]:
                        earliest = t + h
            dl.leave.append(t)
            dl.arrive.append(t + h)
            dl.earliest.append(earliest)
        for i, (_, _, arrive, steps, depart) in enumerate(plan_steps):
            share = dl.done[i] / n_runs
            for ev in [arrive, *(e for _, e, _ in steps), depart]:
                if ev is not None:
                    ev.fits_share = share
        cruise_end.deadline = dl
        cruise_end.fits_share = 1.0  # the ship always gets back
        for ev in events:
            if ev.kind == "cruise-start":
                ev.fits_share = 1.0
    for ev in events:
        if ev.tow is not None and ev.tow.late > n_runs / 2:
            ev.notes.append(
                "deployment is predicted after the planned end time: 0 min in the water"
            )
    if cruise_end is not None:
        events.append(cruise_end)
    _mark_manual(events, start.now)
    return events


def _step_tow(
    rng: random.Random,
    r: PlanRow,
    ev: PredEvent,
    tows: TowModelLike | None,
    tow_run: TowRun | None,
    start: StartState,
    s: float,
    slat: float,
    slon: float,
    record: bool = True,
) -> tuple[float, float, float, EndCondition]:
    """One run of a tow deploying at s (or running now).

    Returns (end of recovery, stop position, what ended it). `record` writes the run to the event.
    """
    tr = ev.tow
    if r.state == "in_progress" and r.actual_start is not None:
        elapsed = (start.now - r.actual_start).total_seconds() / 60
        here = (start.ship_lat, start.ship_lon) if start.ship_lat is not None else (slat, slon)
        water, ended_by, covered, lat, lon, late = _tow_run(
            rng, r, tows, tow_run, start.now, -elapsed, *here, elapsed=elapsed
        )
        s, end = -elapsed - r.deploy_min, water + r.recover_min
    else:
        in_water = s + r.deploy_min
        water, ended_by, covered, lat, lon, late = _tow_run(
            rng, r, tows, tow_run, start.now, in_water, slat, slon
        )
        end = in_water + water + r.recover_min
    if not record:
        return end, lat, lon, ended_by
    tr.water_min.append(water)
    tr.ended_by.append(ended_by)
    tr.covered_nm.append(covered)
    tr.stop_lat.append(lat)
    tr.stop_lon.append(lon)
    tr.late += late
    ev.starts.append(s)
    ev.ends.append(end)
    return end, lat, lon, ended_by


def _mark_manual(events: list[PredEvent], now: datetime) -> None:
    """Basis `manual` from the first event moved by an expected start onwards."""
    moved = False
    for ev in events:
        row = ev.row
        if row is not None and row.expected_start is not None and ev.weights:
            if ev.manual_weight > 0:
                ev.start_basis = weakest(ev.start_basis, "manual")
                moved = True
            u = (row.expected_start - now).total_seconds() / 60
            if u < sorted(ev.starts)[len(ev.starts) // 2] - 1:
                ev.notes.append(
                    f"expected start {row.expected_start:%Y-%m-%d %H:%MZ} is earlier than "
                    "the work before it allows"
                )
        if moved:
            ev.start_basis = weakest(ev.start_basis, "manual")
            ev.end_basis = weakest(ev.end_basis, "manual")
