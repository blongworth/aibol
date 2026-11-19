"""Replay a past cruise to measure prediction error and interval coverage.

The events list for the replay is the cruise's actual sequence of station
visits and blocking activities, so the backtest measures timing only, not plan
changes. At each replay time T, only data up to T is used: events logged by T,
the track up to T, and past cruises other than this one. Each prediction of a
not-yet-started activity is compared with when it actually started.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import datetime, timedelta

from aibol.config import Config
from aibol.events.normalize import Event, Normalizer
from aibol.events.track import Track
from aibol.events.visits import CruiseLog, current_status, process_cruise, transit_legs
from aibol.geo import distance_nm
from aibol.model.durations import DurationModel
from aibol.model.transit import TransitModel
from aibol.plan.load import apply_status
from aibol.plan.models import Plan, PlanRow
from aibol.predict.record import _summarize
from aibol.predict.simulate import StartState, simulate, summarize
from aibol.sources.ship import smoothed_sog
from aibol.sources.stations import StationTable


@dataclass
class Outcome:
    at: datetime
    row: int
    activity: str
    lead_h: float
    error_min: float  # predicted - actual
    inside: bool | None  # None when no interval was shown


def plan_from_log(log: CruiseLog, stations: StationTable) -> Plan:
    rows = []
    for v in log.visits:
        s = stations.lookup(v.station)
        for a in v.activities:
            rows.append(
                PlanRow(
                    row=len(rows) + 1,
                    station=v.station,
                    lat=s.lat,
                    lon=s.lon,
                    event=a.activity,
                    activity=a.activity,
                    mapped=True,
                    blocking=True,
                )
            )
    return Plan(rows)


def _sog(track: Track, at: datetime, window_min: float) -> float | None:
    fixes = [f for f in track.fixes if at - timedelta(minutes=window_min) <= f.time <= at]
    sog = smoothed_sog(fixes, at, window_min)
    if sog is None and len(fixes) >= 2:  # archive without SOG: derive from positions
        a, b = fixes[0], fixes[-1]
        hours = (b.time - a.time).total_seconds() / 3600
        sog = distance_nm(a.lat, a.lon, b.lat, b.lon) / hours if hours > 0 else None
    return sog


def backtest_cruise(
    cruise: str,
    events: list[Event],
    track: Track,
    history: dict[str, CruiseLog],
    stations: StationTable,
    names: Normalizer,
    cfg: Config,
    every_h: float = 2.0,
    n_runs: int = 500,
) -> list[Outcome]:
    th = cfg.thresholds
    r = th.station_radius_nm
    full = process_cruise(events, names, stations, track, r)
    plan_full = plan_from_log(full, stations)
    apply_status(plan_full, full)
    actual = {row.row: row.actual_start for row in plan_full.rows}

    others = {k: v for k, v in history.items() if k != cruise}
    hist_acts = [a for lg in others.values() for a in lg.activities]
    hist_visits = [v for lg in others.values() for v in lg.visits]
    hist_legs = [leg for lg in others.values() for leg in transit_legs(lg.visits, stations, r)]

    if not full.visits:
        return []
    t = full.visits[0].arrival
    end = max(a.start for a in full.activities)
    out: list[Outcome] = []
    while t < end:
        evs = [e for e in events if e.time <= t]
        tr = Track([f for f in track.fixes if f.time <= t])
        log = process_cruise(evs, names, stations, tr, r)
        plan = copy.deepcopy(plan_full)
        apply_status(plan, log)
        last = tr.fixes[-1] if tr.fixes else None
        cur = current_status(
            log, stations, last.lat if last else None, last.lon if last else None, r
        )
        durations = DurationModel(
            hist_acts,
            log.activities,
            th.min_samples,
            cfg.model.current_weight,
            cfg.model.max_duration_min,
            hist_visits,
            log.visits,
        )
        transit = TransitModel(
            hist_legs,
            transit_legs(log.visits, stations, r),
            th.min_samples,
            cfg.model.current_weight,
            cfg.model.default_transit_kn,
            th.stopped_kn,
            th.max_speed_kn,
        )
        start = StartState(
            t,
            cur.station,
            last.lat if last else None,
            last.lon if last else None,
            _sog(tr, t, th.sog_window_min),
        )
        for ev in simulate(plan, start, durations, transit, r, n_runs, cfg.model.seed):
            if ev.kind != "activity" or ev.row.state != "pending":
                continue
            a = actual.get(ev.row.row)
            if a is None or a <= t:
                continue
            p50, p10, p90 = summarize(ev.starts, t)
            inside = p10 <= a <= p90 if ev.start_basis == "history" else None
            out.append(
                Outcome(
                    t,
                    ev.row.row,
                    ev.row.activity,
                    (a - t).total_seconds() / 3600,
                    (p50 - a).total_seconds() / 60,
                    inside,
                )
            )
        t += timedelta(hours=every_h)
    return out


def report(outcomes: list[Outcome]) -> dict:
    return _summarize([(o.lead_h, o.error_min, o.inside) for o in outcomes])
