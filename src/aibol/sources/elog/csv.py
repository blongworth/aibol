"""A CSV export of the event log, re-read when it changes."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from aibol.sources.elog.base import _Incremental, rows_to_events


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
