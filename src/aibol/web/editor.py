"""Read and replace the upcoming events list for the page's edit view.

The edit view sends the whole list as JSON. Before anything is written:

- the list must be based on the current file (its SHA-256 `version`), so a
  concurrent edit by another user or by hand is never silently overwritten;
- the new list must pass the same validation the predictor uses.

Every saved row gets a stable `id` (kept when it has one), so predictions and
accuracy records follow a row when the list is reordered.

The replaced file is kept in `<plan dir>/backups/` (the newest `MAX_BACKUPS`), and
the new one replaces it in one step, so the predictor never reads a partial file.
"""

from __future__ import annotations

import csv
import hashlib
import io
import os
import secrets
import shutil
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from aibol.events.normalize import Normalizer
from aibol.plan.load import load_plan, parse_time
from aibol.plan.models import PlanError
from aibol.sources.stations import StationTable

COLUMNS = (
    "id",
    "station",
    "event",
    "latitude",
    "longitude",
    "duration_min",
    "status",
    "expected_start",
    "notes",
)
MAX_ROWS = 2000
MAX_BACKUPS = 200


class EditError(Exception):
    def __init__(self, status: int, message: str, errors: list[str] | None = None):
        self.status = status
        self.message = message
        self.errors = errors or []
        super().__init__(message)


def _version(data: bytes | None) -> str | None:
    return None if data is None else hashlib.sha256(data).hexdigest()


def _new_id(taken: set[str]) -> str:
    while True:
        uid = "e" + secrets.token_hex(3)
        if uid not in taken:
            return uid


def _assign_ids(rows: list[dict]) -> None:
    """Give every row without an id a new one, in place."""
    taken = {_cell(r.get("id")) for r in rows} - {""}
    for r in rows:
        if not _cell(r.get("id")):
            r["id"] = _new_id(taken)
            taken.add(r["id"])


def _prune(backups: Path, stem: str, keep: int) -> None:
    old = sorted(backups.glob(f"{stem}-*.csv"))
    for f in old[: max(0, len(old) - keep)]:
        f.unlink(missing_ok=True)


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


class EventsEditor:
    def __init__(
        self,
        path: Path,
        stations: StationTable,
        normalizer: Normalizer,
        tz: str = "UTC",
        conflict_nm: float = 2.0,
        allow_edits: bool = True,
        manual_hours: tuple[float, float] = (12.0, 2.0),  # for the page's help text
    ):
        self.path = Path(path)
        self.stations = stations
        self.normalizer = normalizer
        self.tz = tz
        self.conflict_nm = conflict_nm
        self.allow_edits = allow_edits
        self.manual_full_h, self.manual_zero_h = manual_hours
        self._lock = threading.Lock()

    def _bytes(self) -> bytes | None:
        try:
            return self.path.read_bytes()
        except FileNotFoundError:
            return None

    def _local(self, value: str) -> str:
        """An expected start as a wall-clock time in the display time zone, for the form."""
        try:
            t = parse_time(value, self.tz)
        except ValueError:
            return value  # shown as written; saving reports the error
        return t.astimezone(ZoneInfo(self.tz)).strftime("%Y-%m-%dT%H:%M")

    def read(self) -> dict:
        data = self._bytes()
        rows = []
        if data is not None:
            reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
            for i, raw in enumerate(reader, start=1):  # numbered as the predictor numbers rows
                r = {str(k).strip().lower(): (v or "").strip() for k, v in raw.items() if k}
                if not any(r.values()):
                    continue
                row = {c: r.get(c, "") for c in COLUMNS} | {"row": i}
                if row["expected_start"]:
                    row["expected_start"] = self._local(row["expected_start"])
                rows.append(row)
        mtime = self.path.stat().st_mtime if data is not None else None
        return {
            "version": _version(data),
            "path": str(self.path),
            "modified": datetime.fromtimestamp(mtime, UTC).isoformat() if mtime else None,
            "editable": self.allow_edits,
            "manual_full_h": self.manual_full_h,
            "manual_zero_h": self.manual_zero_h,
            "timezone": self.tz,
            "columns": list(COLUMNS),
            "rows": rows,
            "stations": sorted(s.name for s in self.stations.stations),
            "events": sorted(self.normalizer.rules),
        }

    def _csv(self, rows: list[dict]) -> str:
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(COLUMNS)
        for r in rows:
            cells = [_cell(r.get(c)) for c in COLUMNS]
            i = COLUMNS.index("expected_start")
            if cells[i]:
                try:  # stored in UTC so the file does not depend on the display time zone
                    cells[i] = parse_time(cells[i], self.tz).strftime("%Y-%m-%dT%H:%MZ")
                except ValueError:
                    pass  # validation reports it
            w.writerow(cells)
        return buf.getvalue()

    def save(self, body: dict) -> dict:
        if not self.allow_edits:
            raise EditError(403, "editing the events list is turned off on this server")
        rows = body.get("rows")
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise EditError(400, "expected {version, rows: [...]}")
        if len(rows) > MAX_ROWS:
            raise EditError(400, f"more than {MAX_ROWS} rows")
        rows = [r for r in rows if any(_cell(r.get(c)) for c in COLUMNS if c != "id")]
        _assign_ids(rows)
        text = self._csv(rows)
        with self._lock:
            current = self._bytes()
            if body.get("version") != _version(current):
                raise EditError(
                    409,
                    "the events list was changed since you loaded it; reload to see the "
                    "changes, then make your edit again",
                )
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".events-", suffix=".csv")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(text)
                    f.flush()
                    os.fsync(f.fileno())
                try:
                    load_plan(Path(tmp), self.stations, self.normalizer, self.conflict_nm, self.tz)
                except PlanError as e:
                    raise EditError(422, "the list was not saved", e.errors) from e
                if current is not None:
                    backups = self.path.parent / "backups"
                    backups.mkdir(exist_ok=True)
                    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")  # several saves a second
                    shutil.copy2(self.path, backups / f"{self.path.stem}-{stamp}.csv")
                    _prune(backups, self.path.stem, MAX_BACKUPS)
                os.chmod(tmp, 0o644)
                os.replace(tmp, self.path)
            finally:
                Path(tmp).unlink(missing_ok=True)
        mtime = self.path.stat().st_mtime
        return {
            "version": _version(text.encode()),
            "modified": datetime.fromtimestamp(mtime, UTC).isoformat(),
            "rows": len(rows),
            "ids": [_cell(r["id"]) for r in rows],
        }
