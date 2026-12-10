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

    @property
    def id(self) -> str:
        return self.uid or f"r{self.row}"


@dataclass
class PlanVisit:
    station: str
    lat: float
    lon: float
    rows: list[PlanRow]


@dataclass
class Plan:
    rows: list[PlanRow]
    path: Path | None = None
    mtime: float | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def visits(self) -> list[PlanVisit]:
        """Consecutive rows at the same station form one visit."""
        out: list[PlanVisit] = []
        for r in self.rows:
            if out and out[-1].station == r.station:
                out[-1].rows.append(r)
            else:
                out.append(PlanVisit(r.station, r.lat, r.lon, [r]))
        return out

    def pending(self) -> list[PlanRow]:
        return [r for r in self.rows if r.state in ("pending", "in_progress")]


class PlanError(Exception):
    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors))
