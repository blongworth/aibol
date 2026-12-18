"""Group activities into station visits; current status; transit legs."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from aibol.events.activities import Activity, build_activities
from aibol.events.normalize import Event, Normalizer, NormEvent
from aibol.events.track import Track
from aibol.geo import distance_nm
from aibol.sources.stations import StationTable


@dataclass
class Visit:
    station: str
    activities: list[Activity]
    arrival: datetime  # from the track when available, else the first activity start
    departure: datetime | None  # None while the ship is still there (or unknown)
    from_track: bool = False

    @property
    def start(self) -> datetime:
        return self.activities[0].start

    @property
    def last_end(self) -> datetime | None:
        ends = [a.end for a in self.activities if a.end is not None]
        if any(a.status == "in_progress" for a in self.activities) or not ends:
            return None
        return max(ends)

    def overhead_min(self) -> float | None:
        """Time on station not covered by any activity, in minutes."""
        if self.departure is None or not self.from_track:
            return None
        spans = sorted((a.start, a.end) for a in self.activities if a.end is not None)
        covered = timedelta(0)
        cur_s, cur_e = None, None
        for s, e in spans:
            if cur_e is None or s > cur_e:
                if cur_e is not None:
                    covered += cur_e - cur_s
                cur_s, cur_e = s, e
            else:
                cur_e = max(cur_e, e)
        if cur_e is not None:
            covered += cur_e - cur_s
        total = self.departure - self.arrival
        return max(0.0, (total - covered).total_seconds() / 60)

    def approach_min(self) -> float | None:
        """Arrival on station (entering the radius) to the first activity, in minutes."""
        if not self.from_track:
            return None
        return max(0.0, (self.start - self.arrival).total_seconds() / 60)


@dataclass
class CruiseLog:
    """Everything derived from one cruise's event log."""

    events: list[NormEvent]
    activities: list[Activity]
    visits: list[Visit]
    unmapped: set[str] = field(default_factory=set)
    unresolved: list[NormEvent] = field(default_factory=list)


def resolve_events(
    events: list[Event], normalizer: Normalizer, stations: StationTable, radius_nm: float
) -> list[NormEvent]:
    out = []
    for e in events:
        st = stations.resolve(e.station, e.latitude, e.longitude, radius_nm)
        out.append(normalizer.normalize(e, st.name if st else None))
    return out


def build_visits(
    activities: list[Activity],
    stations: StationTable,
    track: Track | None = None,
    radius_nm: float = 1.0,
) -> list[Visit]:
    """Consecutive blocking activities at the same station form one visit.

    Tows are not part of any visit: they move the ship between visits.
    """
    groups: list[list[Activity]] = []
    for a in activities:
        if a.tow or not a.blocking or a.station is None or a.status in ("unpaired", "aborted"):
            continue
        if groups and groups[-1][0].station == a.station:
            groups[-1].append(a)
        else:
            groups.append([a])
    visits: list[Visit] = []
    for i, acts in enumerate(groups):
        v = Visit(acts[0].station, acts, acts[0].start, None)
        prev_dep = visits[-1].departure if visits else None
        next_start = groups[i + 1][0].start if i + 1 < len(groups) else None
        first = _where(acts[0], stations)
        if track and first is not None and track.covers(v.start):
            arr = track.arrival(v.start, *first, radius_nm, prev_dep)
            if arr is not None:
                v.arrival, v.from_track = arr, True
            end = v.last_end
            last = _where(acts[-1], stations)
            if end is not None and last is not None:
                v.departure = track.departure(end, *last, radius_nm, next_start)
        if v.departure is None and next_start is not None:
            v.departure = v.last_end  # left before the next visit; best available estimate
            v.from_track = False
        visits.append(v)
    return visits


def _where(a: Activity, stations: StationTable) -> tuple[float, float] | None:
    if a.lat is not None and a.lon is not None:
        return a.lat, a.lon
    s = stations.lookup(a.station) if a.station else None
    return (s.lat, s.lon) if s else None


def process_cruise(
    events: list[Event],
    normalizer: Normalizer,
    stations: StationTable,
    track: Track | None = None,
    radius_nm: float = 1.0,
) -> CruiseLog:
    norm = resolve_events(events, normalizer, stations, radius_nm)
    acts = build_activities(norm, stations, track, radius_nm)
    visits = build_visits(acts, stations, track, radius_nm)
    unmapped = {n.activity for n in norm if n.kind == "unmapped"}
    unresolved = [
        n
        for n in norm
        if n.kind == "activity" and n.rule.blocking and not n.rule.tow and not n.station
    ]
    return CruiseLog(norm, acts, visits, unmapped, unresolved)


@dataclass
class CurrentStatus:
    station: str | None  # station the ship is at, or None when in transit/unknown
    in_progress: list[Activity]
    completed_here: list[Activity]
    last_visit: Visit | None
    tow: Activity | None = None  # a tow in the water now (deployed, not yet recovered)

    @property
    def activity(self) -> Activity | None:
        if self.tow is not None:
            return self.tow
        return self.in_progress[-1] if self.in_progress else None


def current_status(
    log: CruiseLog,
    stations: StationTable,
    ship_lat: float | None = None,
    ship_lon: float | None = None,
    radius_nm: float = 1.0,
) -> CurrentStatus:
    """Where the ship is in its plan: current station and activity in progress.

    The ship is at the last visited station while an activity there is in
    progress, or while its position is within radius_nm of that station. While
    a tow is in the water the ship is not on station.
    """
    tows = [a for a in log.activities if a.tow and a.status in ("complete", "in_progress")]
    tow = tows[-1] if tows and tows[-1].status == "in_progress" else None
    if tow is not None and (not log.visits or tow.start >= log.visits[-1].start):
        last = log.visits[-1] if log.visits else None
        return CurrentStatus(None, [], [], last, tow)
    if not log.visits:
        return CurrentStatus(None, [], [], None)
    last = log.visits[-1]
    in_progress = [a for a in last.activities if a.status == "in_progress"]
    done = [a for a in last.activities if a.status == "complete"]
    here = bool(in_progress)
    s = stations.lookup(last.station)
    if not here and s is not None and ship_lat is not None and ship_lon is not None:
        here = distance_nm(ship_lat, ship_lon, s.lat, s.lon) <= radius_nm
    return CurrentStatus(last.station if here else None, in_progress, done, last)


@dataclass(frozen=True)
class Leg:
    cruise: str | None
    from_station: str
    to_station: str
    distance_nm: float
    minutes: float
    during_tow: bool = False  # a tow took place on this leg: not a transit sample

    @property
    def speed_kn(self) -> float:
        return self.distance_nm / (self.minutes / 60)


def transit_legs(
    visits: list[Visit],
    stations: StationTable,
    radius_nm: float = 1.0,
    min_nm: float = 2.0,
    min_minutes: float = 15,
    activities: list[Activity] = (),
) -> list[Leg]:
    """Station-to-station legs with observed departure and arrival times.

    Departure and arrival are when the ship crosses the radius_nm circle around
    each station, so the leg distance is circle to circle: the centre-to-centre
    distance minus 2 * radius_nm. Prediction uses the same convention.

    A leg during which a tow (from `activities`) was in the water is marked
    `during_tow`: its time is towing, not transit.
    """
    tows = [a for a in activities if a.tow and a.status in ("complete", "in_progress")]
    legs = []
    for a, b in zip(visits, visits[1:], strict=False):
        if a.departure is None or not (a.from_track and b.from_track):
            continue
        sa, sb = stations.lookup(a.station), stations.lookup(b.station)
        if sa is None or sb is None:
            continue
        d = distance_nm(sa.lat, sa.lon, sb.lat, sb.lon) - 2 * radius_nm
        minutes = (b.arrival - a.departure).total_seconds() / 60
        if d >= min_nm and minutes >= min_minutes:
            cruise = a.activities[0].cruise
            towed = any(
                t.start < b.arrival and (t.end is None or t.end > a.departure) for t in tows
            )
            legs.append(Leg(cruise, a.station, b.station, d, minutes, towed))
    return legs
