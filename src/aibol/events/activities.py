"""Pair event-log rows into activities with start and end times."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from aibol.events.normalize import NormEvent
from aibol.events.track import Track
from aibol.geo import distance_nm
from aibol.sources.stations import StationTable

Status = Literal["complete", "in_progress", "unpaired", "aborted"]


@dataclass
class Activity:
    activity: str
    station: str | None
    start: datetime
    end: datetime | None
    end_kind: Literal["logged", "inferred"] | None
    status: Status
    blocking: bool
    infer_end: bool = False
    cruise: str | None = None
    cast: str | None = None
    lat: float | None = None
    lon: float | None = None
    note: str = ""
    tow: bool = False
    # Tows only: where the tow was recovered, and the station there (within the radius).
    end_lat: float | None = None
    end_lon: float | None = None
    end_station: str | None = None

    @property
    def duration_min(self) -> float | None:
        if self.end is None:
            return None
        return (self.end - self.start).total_seconds() / 60


def _from(n: NormEvent) -> Activity:
    e = n.event
    return Activity(
        activity=n.activity,
        station=n.station,
        start=e.time,
        end=None,
        end_kind=None,
        status="in_progress",
        blocking=n.rule.blocking,
        infer_end=n.rule.infer_end,
        cruise=e.cruise,
        cast=e.cast,
        lat=e.latitude,
        lon=e.longitude,
        tow=n.rule.tow,
    )


def build_activities(
    events: list[NormEvent],
    stations: StationTable,
    track: Track | None = None,
    radius_nm: float = 1.0,
) -> list[Activity]:
    """Activities from one cruise's normalized events (any order).

    deploy/recover, start/stop and startSample/stopSample pairs give logged ends.
    Gear that often logs no end (CTD) gets an inferred end: the next blocking
    event at the same station, or the ship leaving the station, whichever is
    first. An open activity followed by events at another station is unpaired.
    """
    evs = sorted((n for n in events if n.kind == "activity"), key=lambda n: n.time)
    blocking_evs = [n for n in evs if n.rule.blocking]
    out: list[Activity] = []
    open_: dict[tuple, Activity] = {}

    def close_unended(key: tuple, reason: str) -> None:
        a = open_.pop(key)
        a.status, a.note = "unpaired", reason
        out.append(a)

    for n in evs:
        rule, act = n.rule, n.action
        if rule.pairing == "instant":
            a = _from(n)
            a.end, a.end_kind, a.status = n.time, "logged", "complete"
            out.append(a)
            continue
        key = (n.activity,) if rule.pairing == "deploy-recover" else (n.activity, n.event.cast)
        opening = act == "deploy" if rule.pairing == "deploy-recover" else act == "start"
        closing = act == "recover" if rule.pairing == "deploy-recover" else act == "stop"
        if opening:
            if key in open_:
                if rule.infer_end:
                    out.append(open_.pop(key))  # end inferred below
                else:
                    close_unended(key, "deployed again before a recover was logged")
            open_[key] = _from(n)
        elif closing and key in open_:
            a = open_.pop(key)
            a.end, a.end_kind, a.status = n.time, "logged", "complete"
            if a.tow:
                _set_tow_end(a, n, stations, radius_nm)
            out.append(a)
        elif act == "abort" and key in open_:
            a = open_.pop(key)
            a.status, a.note = "aborted", "aborted"
            out.append(a)
    out.extend(open_.values())

    # Settle every activity that is still open: infer an end, or decide whether
    # it is still in progress or unpaired.
    for a in out:
        if a.status != "in_progress":
            continue
        nxt = next((n for n in blocking_evs if n.time > a.start), None)
        elsewhere = next(
            (n for n in evs if n.time > a.start and n.station and n.station != a.station), None
        )
        if a.tow:
            # A tow moves the ship, so leaving its start station says nothing. Work
            # logged after it means its recover was missed (or is not logged yet).
            if nxt is not None and not nxt.rule.tow:
                a.status, a.note = "unpaired", "no recover logged before later work"
        elif a.infer_end:
            candidates = []
            if nxt is not None and nxt.station and nxt.station == a.station:
                candidates.append(nxt.time)
            pos = _position(a, stations) if track else None
            if pos is not None:
                dep = track.departure(a.start, *pos, radius_nm, None)
                if dep is not None:
                    candidates.append(dep)
            if candidates:
                a.end, a.end_kind, a.status = min(candidates), "inferred", "complete"
            elif nxt is not None or _left_station(a, events, stations, radius_nm):
                a.status, a.note = "unpaired", "no end event and the ship has left the station"
        elif a.blocking and (
            elsewhere is not None or _left_station(a, events, stations, radius_nm)
        ):
            a.status, a.note = "unpaired", "no end event before the ship left the station"
    out.sort(key=lambda a: a.start)
    return out


def _set_tow_end(a: Activity, n: NormEvent, stations: StationTable, radius_nm: float) -> None:
    """The recover event's position, and the station within radius_nm of it."""
    e = n.event
    a.end_lat, a.end_lon = e.latitude, e.longitude
    if e.latitude is not None and e.longitude is not None:
        s = stations.nearest(e.latitude, e.longitude, radius_nm)
        a.end_station = s.name if s else None
    else:
        a.end_station = n.station


def _left_station(
    a: Activity, events: list[NormEvent], stations: StationTable, radius_nm: float
) -> bool:
    """True when any later logged event has a position away from where a happened."""
    pos = _position(a, stations)
    if pos is None:
        return False
    for n in events:
        e = n.event
        if e.time > a.start and e.latitude is not None and e.longitude is not None:
            if distance_nm(e.latitude, e.longitude, *pos) > radius_nm:
                return True
    return False


def _position(a: Activity, stations: StationTable) -> tuple[float, float] | None:
    """Where the activity happened: its logged position, else its station's."""
    if a.lat is not None and a.lon is not None:
        return a.lat, a.lon
    s = stations.lookup(a.station) if a.station else None
    return (s.lat, s.lon) if s else None
