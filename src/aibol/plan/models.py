"""The upcoming events list: rows the user writes, grouped into station visits."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal

RowState = Literal["pending", "in_progress", "done", "skip"]


@dataclass
class PlanRow:
    row: int  # 1-based data row number (the CSV line number is row + 1)
    station: str  # resolved station name (or the name as written for unlisted stations)
    lat: float
    lon: float
    event: str  # as written
    activity: str  # canonical activity name, or `event` when not in the mapping table
    mapped: bool
    blocking: bool
    duration_min: float | None = None
    status: Literal["done", "skip"] | None = None  # user override
    expected_start: datetime | None = None  # the user's own estimate (UTC), blended by the model
    notes: str = ""
    state: RowState = "pending"
    actual_start: datetime | None = None
    actual_end: datetime | None = None
    uid: str = ""  # stable id from the file's `id` column; empty: `r<row>`
    tow: bool = False  # a tow: blocks the ship and moves it toward its end station
    end_station: str | None = None  # tows: where the tow line ends (None: stays at its start)
    end_lat: float | None = None
    end_lon: float | None = None
    end_time: datetime | None = None  # tows: planned stop time (UTC)
    deploy_min: float = 0.0  # tows: handling before and after the time in the water
    recover_min: float = 0.0
    cruise: Literal["start", "end"] | None = None  # Depart / Arrive: expected_start is planned

    @property
    def end_conditions(self) -> bool:
        """True when a tow has something to end it: an end station, an end time or a length."""
        return bool(self.end_station or self.end_time or self.duration_min)

    @property
    def id(self) -> str:
        return self.uid or f"r{self.row}"


@dataclass
class PlanVisit:
    station: str
    lat: float
    lon: float
    rows: list[PlanRow]

    @property
    def tow(self) -> PlanRow | None:
        """The tow that ends this visit, if any."""
        return self.rows[-1] if self.rows[-1].tow else None

    @property
    def end_position(self) -> tuple[float, float]:
        """Where the ship is when the visit ends, if every tow reaches its end station."""
        t = self.tow
        if t is not None and t.end_lat is not None:
            return t.end_lat, t.end_lon
        return self.lat, self.lon


@dataclass
class Plan:
    rows: list[PlanRow]
    path: Path | None = None
    mtime: float | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def visits(self) -> list[PlanVisit]:
        """Consecutive rows at the same station form one visit.

        A tow ends its visit: it joins the visit before it when it starts at that
        station, and the next row starts a new visit even at the same station.
        Depart and Arrive rows are not visits.
        """
        out: list[PlanVisit] = []
        for r in self.rows:
            if r.cruise:
                continue
            if out and out[-1].station == r.station and out[-1].tow is None:
                out[-1].rows.append(r)
            else:
                out.append(PlanVisit(r.station, r.lat, r.lon, [r]))
        return out

    @property
    def depart(self) -> PlanRow | None:
        """The Depart row (cruise start), if any; it is always the first row."""
        return next((r for r in self.rows if r.cruise == "start"), None)

    @property
    def arrive(self) -> PlanRow | None:
        """The Arrive row (cruise end), if any; it is always the last row."""
        return next((r for r in self.rows if r.cruise == "end"), None)

    def pending(self) -> list[PlanRow]:
        return [r for r in self.rows if r.state in ("pending", "in_progress")]


class PlanError(Exception):
    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors))
