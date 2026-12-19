"""Replay a past cruise to measure prediction error and interval coverage.

The events list for the replay is the cruise's actual sequence of station
visits, blocking activities and tows (each tow ending at its logged recover
station or position), so the backtest measures timing only, not plan changes.
At each replay time T, only data up to T is used: events logged by T, the
track up to T, and past cruises other than this one. Each prediction of a
not-yet-started activity is compared with when it actually started.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import datetime, timedelta

from aibol.config import Config
from aibol.events.activities import Activity
from aibol.events.normalize import Event, Normalizer
from aibol.events.track import Track
from aibol.events.visits import CruiseLog, current_status, process_cruise, transit_legs
from aibol.geo import distance_nm
from aibol.model.durations import DurationModel
from aibol.model.recency import cruise_starts, recency_weights
from aibol.model.tows import TowSpeedModel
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


def plan_from_log(log: CruiseLog, stations: StationTable, names: Normalizer | None = None) -> Plan:
    items = [(v.start, v) for v in log.visits]
    items += [(a.start, a) for a in log.activities if a.tow and a.status == "complete"]
    rows = []
    for _, it in sorted(items, key=lambda x: x[0]):
        if isinstance(it, Activity):
            row = _tow_row(it, stations, names)
            if row is not None:
                row.row = len(rows) + 1
                rows.append(row)
            continue
        s = stations.lookup(it.station)
        for a in it.activities:
            rows.append(
                PlanRow(
                    row=len(rows) + 1,
                    station=it.station,
                    lat=s.lat,
                    lon=s.lon,
                    event=a.activity,
                    activity=a.activity,
                    mapped=True,
                    blocking=True,
                )
            )
    return Plan(rows)


def _tow_row(a: Activity, stations: StationTable, names: Normalizer | None) -> PlanRow | None:
    """A logged tow as a tow row ending at its recover station (or position)."""
    start = stations.lookup(a.station)
    lat, lon = (start.lat, start.lon) if start else (a.lat, a.lon)
    if lat is None or a.end_lat is None:
        return None  # nowhere to start or end
    end = stations.lookup(a.end_station)
    rule = names.rules.get(a.activity) if names else None
    return PlanRow(
        row=0,
        station=a.station or f"{lat:.3f},{lon:.3f}",
        lat=lat,
        lon=lon,
        event=a.activity,
        activity=a.activity,
        mapped=True,
        blocking=True,
        tow=True,
        end_station=a.end_station or "recover position",
        end_lat=end.lat if end else a.end_lat,
        end_lon=end.lon if end else a.end_lon,
        deploy_min=rule.deploy_min if rule else 0.0,
        recover_min=rule.recover_min if rule else 0.0,
    )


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
    plan_full = plan_from_log(full, stations, names)
    apply_status(plan_full, full, r)
    actual = {row.row: row.actual_start for row in plan_full.rows}

    others = {k: v for k, v in history.items() if k != cruise}
    starts = cruise_starts(others)
    hist_acts = [a for lg in others.values() for a in lg.activities]
    hist_visits = [v for lg in others.values() for v in lg.visits]
    th_kn = (th.tow_speed_min_kn, th.tow_speed_max_kn)
    hist_legs = [
        leg
        for lg in others.values()
        for leg in transit_legs(lg.visits, stations, r, activities=lg.activities)
    ]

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
        apply_status(plan, log, r)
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
        # Ages from the replay time: the weights a live run would have had then.
        weights = recency_weights(starts, t, cfg.model.recency_half_life_y)
        transit = TransitModel(
            hist_legs,
            transit_legs(log.visits, stations, r, activities=log.activities),
            th.min_samples,
            cfg.model.current_transit_weight,
            cfg.model.default_transit_kn,
            th.stopped_kn,
            th.max_speed_kn,
            weights,
        )
        tows = TowSpeedModel.build(
            hist_acts,
            log.activities,
            th.min_samples,
            cfg.model.current_transit_weight,
            *th_kn,
            weights,
        )
        start = StartState(
            t,
            cur.station,
            last.lat if last else None,
            last.lon if last else None,
            _sog(tr, t, th.sog_window_min),
        )
        for ev in simulate(plan, start, durations, transit, r, n_runs, cfg.model.seed, tows=tows):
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
