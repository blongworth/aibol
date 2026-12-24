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
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta

from aibol.config import Config
from aibol.events.activities import Activity
from aibol.events.normalize import Event, Normalizer
from aibol.events.track import Track
from aibol.events.visits import CruiseLog, current_status, process_cruise, transit_legs
from aibol.geo import distance_nm
from aibol.model.factory import ModelInputs, Models, build_models
from aibol.model.recency import cruise_starts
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


@dataclass
class Scored:
    """One prediction of a not-yet-started activity, with every simulated run."""

    at: datetime  # replay time
    row: int
    activity: str
    station: str
    basis: str  # start basis of the prediction
    actual: datetime  # when it actually started
    starts: list[float]  # each run's start, minutes after `at`

    @property
    def lead_h(self) -> float:
        return (self.actual - self.at).total_seconds() / 3600

    @property
    def actual_min(self) -> float:
        return (self.actual - self.at).total_seconds() / 60


Builder = Callable[[Config, ModelInputs, datetime], Models]


def replay(
    cruise: str,
    events: list[Event],
    track: Track,
    history: dict[str, CruiseLog],
    stations: StationTable,
    names: Normalizer,
    cfg: Config,
    every_h: float = 2.0,
    n_runs: int = 500,
    build: Builder = build_models,
) -> Iterator[Scored]:
    """Replay `cruise` every `every_h` hours, yielding each scored prediction.

    Shared by `aibol backtest` and `aibol evaluate`; `build` makes the models
    (the production factory unless a caller injects another).
    """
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
    hist_legs = [
        leg
        for lg in others.values()
        for leg in transit_legs(lg.visits, stations, r, activities=lg.activities)
    ]

    if not full.visits:
        return
    t = full.visits[0].arrival
    end = max(a.start for a in full.activities)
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
        # Ages from the replay time: the weights a live run would have had then.
        m = build(
            cfg,
            ModelInputs(
                hist_acts,
                hist_visits,
                hist_legs,
                starts,
                log.activities,
                log.visits,
                transit_legs(log.visits, stations, r, activities=log.activities),
            ),
            t,
        )
        start = StartState(
            t,
            cur.station,
            last.lat if last else None,
            last.lon if last else None,
            _sog(tr, t, th.sog_window_min),
        )
        for ev in simulate(
            plan, start, m.durations, m.transit, r, n_runs, cfg.model.seed, tows=m.tows
        ):
            if ev.kind != "activity" or ev.row.state != "pending":
                continue
            a = actual.get(ev.row.row)
            if a is None or a <= t:
                continue
            row = ev.row
            yield Scored(t, row.row, row.activity, row.station, ev.start_basis, a, ev.starts)
        t += timedelta(hours=every_h)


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
    out: list[Outcome] = []
    for s in replay(cruise, events, track, history, stations, names, cfg, every_h, n_runs):
        p50, p10, p90 = summarize(s.starts, s.at)
        inside = p10 <= s.actual <= p90 if s.basis == "history" else None
        out.append(
            Outcome(
                s.at,
                s.row,
                s.activity,
                s.lead_h,
                (p50 - s.actual).total_seconds() / 60,
                inside,
            )
        )
    return out


def report(outcomes: list[Outcome]) -> dict:
    return _summarize([(o.lead_h, o.error_min, o.inside) for o in outcomes])
