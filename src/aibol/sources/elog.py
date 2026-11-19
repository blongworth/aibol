"""Live event-log sources: the shipboard Elog over HTTP, or a CSV export.

The Elog HTTP API has not been documented yet, so HttpElogSource accepts the
likely shapes: a JSON list of rows, JSON {"data": [...]}, or CSV. Column names
are matched loosely so both API v3 names (time, instrument, ...) and R2R Elog
export names (dateTime8601, Instrument, ...) work.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol

import httpx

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


def _float(value) -> float | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        return float(value)
    except ValueError:
        return None


def rows_to_events(rows: list[dict], cruise: str | None = None) -> tuple[list[Event], list[str]]:
    """Events from loosely named rows; returns (events, problems)."""
    events, problems = [], []
    for i, row in enumerate(rows, start=1):
        lower = {str(k).strip().lower(): v for k, v in row.items()}
        get = {
            name: next((lower[a] for a in aliases if a in lower), None)
            for name, aliases in COLUMN_ALIASES.items()
        }
        if not get["time"] or not get["instrument"]:
            problems.append(f"row {i}: missing time or instrument")
            continue
        try:
            t = _parse_time(str(get["time"]))
        except ValueError:
            problems.append(f"row {i}: unreadable time {get['time']!r}")
            continue
        events.append(
            Event(
                time=t,
                instrument=str(get["instrument"]).strip(),
                action=str(get["action"] or "").strip(),
                station=(str(get["station"]).strip() or None) if get["station"] else None,
                cast=(str(get["cast"]).strip() or None) if get["cast"] else None,
                latitude=_float(get["latitude"]),
                longitude=_float(get["longitude"]),
                comment=get["comment"],
                cruise=cruise,
            )
        )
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


@dataclass
class CsvEventSource(_Incremental):
    """A CSV export of the event log that is re-read when it changes."""

    path: Path = Path("elog.csv")
    _mtime: float | None = None

    def poll(self) -> int:
        try:
            mtime = self.path.stat().st_mtime
            if mtime == self._mtime:
                self.last_success, self.error = datetime.now(UTC), None
                return 0
            with self.path.open(newline="", encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f))
        except OSError as e:
            self.error = f"cannot read {self.path}: {e}"
            return 0
        events, self.problems = rows_to_events(rows, self.cruise)
        self._mtime = mtime
        self.last_success, self.error = datetime.now(UTC), None
        return self._add(events)


@dataclass
class HttpElogSource(_Incremental):
    """The shipboard Elog over HTTP. Asks only for events since the last one read."""

    url: str = ""
    since_param: str = "since"
    timeout_s: float = 20.0
    client: httpx.Client | None = None

    def poll(self) -> int:
        client = self.client or httpx.Client(timeout=self.timeout_s)
        params = {}
        if self.events:
            params[self.since_param] = self.events[-1].time.isoformat()
        try:
            r = client.get(self.url, params=params)
            r.raise_for_status()
        except httpx.HTTPError as e:
            self.error = f"Elog unavailable: {e}"
            return 0
        if "json" in r.headers.get("content-type", ""):
            body = r.json()
            rows = body.get("data", body.get("events", [])) if isinstance(body, dict) else body
        else:
            rows = list(csv.DictReader(io.StringIO(r.text)))
        events, self.problems = rows_to_events(rows, self.cruise)
        self.last_success, self.error = datetime.now(UTC), None
        return self._add(events)


def make_event_source(
    url: str | None, csv_path: Path | None, cruise: str | None, timeout_s: float = 20.0
) -> CsvEventSource | HttpElogSource:
    if url:
        return HttpElogSource(cruise=cruise, url=url, timeout_s=timeout_s)
    if csv_path:
        return CsvEventSource(cruise=cruise, path=Path(csv_path))
    raise ValueError("no event log source configured: set sources.elog_url or sources.elog_csv")
