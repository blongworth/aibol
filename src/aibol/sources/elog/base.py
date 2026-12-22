"""What every event source shares: the protocol, status, and rows → events.

Column names are matched loosely so both API v3 names (time, instrument, ...) and
R2R Elog export names (dateTime8601, Instrument, ...) work.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal, Protocol

from aibol.events.normalize import Event

SourceStatus = Literal["fresh", "stale", "unavailable"]

COLUMN_ALIASES = {
    "time": ["time", "datetime8601", "datetime", "timestamp", "date_time"],
    "instrument": ["instrument"],
    "action": ["action"],
    "station": ["station"],
    "cast": ["cast"],
    "latitude": ["latitude", "lat", "decimallatitude"],
    "longitude": ["longitude", "lon", "decimallongitude"],
    "comment": ["comment", "comments"],
}


def _parse_time(value: str) -> datetime:
    t = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    return t.replace(tzinfo=UTC) if t.tzinfo is None else t.astimezone(UTC)


MISSING = {"", "nan"}  # an ELOG writes NaN for an empty number or name


def text(value) -> str | None:
    """A trimmed value, or None when it is empty or NaN."""
    if value is None:
        return None
    v = str(value).strip()
    return None if v.lower() in MISSING else v


def _float(value) -> float | None:
    v = text(value)
    if v is None:
        return None
    try:
        return float(v)
    except ValueError:
        return None


def make_event(get: dict, time: datetime, cruise: str | None) -> Event:
    """An event from values already picked out by field name (time is parsed)."""
    return Event(
        time=time,
        instrument=str(get["instrument"]).strip(),
        action=text(get.get("action")) or "",
        station=text(get.get("station")),
        cast=text(get.get("cast")),
        latitude=_float(get.get("latitude")),
        longitude=_float(get.get("longitude")),
        comment=text(get.get("comment")),
        cruise=cruise,
    )


def rows_to_events(rows: list[dict], cruise: str | None = None) -> tuple[list[Event], list[str]]:
    """Events from loosely named rows; returns (events, problems)."""
    events, problems = [], []
    for i, row in enumerate(rows, start=1):
        lower = {str(k).strip().lower(): v for k, v in row.items()}
        get = {
            name: next((lower[a] for a in aliases if a in lower), None)
            for name, aliases in COLUMN_ALIASES.items()
        }
        if not text(get["time"]) or not text(get["instrument"]):
            problems.append(f"row {i}: missing time or instrument")
            continue
        try:
            t = _parse_time(str(get["time"]))
        except ValueError:
            problems.append(f"row {i}: unreadable time {get['time']!r}")
            continue
        events.append(make_event(get, t, cruise))
    return events, problems


class EventSource(Protocol):
    events: list[Event]
    last_success: datetime | None
    error: str | None

    def poll(self) -> int:
        """Read new events; return how many were added."""
        ...

    def status(self, now: datetime, stale_after_min: float) -> SourceStatus: ...


@dataclass
class _Incremental:
    cruise: str | None = None
    events: list[Event] = field(default_factory=list)
    last_success: datetime | None = None
    error: str | None = None
    problems: list[str] = field(default_factory=list)
    _seen: set = field(default_factory=set)

    def _add(self, new: list[Event]) -> int:
        added = 0
        for e in new:
            k = e.key()
            if k not in self._seen:
                self._seen.add(k)
                self.events.append(e)
                added += 1
        if added:
            self.events.sort(key=lambda e: e.time)
        return added

    def status(self, now: datetime, stale_after_min: float) -> SourceStatus:
        if self.last_success is None:
            return "unavailable"
        if self.error is not None:
            return "unavailable"
        age = (now - self.last_success).total_seconds() / 60
        return "fresh" if age <= stale_after_min else "stale"

    def age_s(self, now: datetime) -> float | None:
        return None if self.last_success is None else (now - self.last_success).total_seconds()

    def latest_event(self) -> datetime | None:
        return self.events[-1].time if self.events else None
