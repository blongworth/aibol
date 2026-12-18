"""The published events list, the edit view's draft, and publishing.

- **Published**: the events list file (`paths.plan`). The predictor's schedule, the
  large-print display and the full schedule use only this. It changes when a draft
  is published, when a row is marked done (which does not wait for publishing), or
  when someone edits the file by hand.
- **Draft**: `<plan>.draft.json`, the edit view's working copy: its rows (valid or
  not), the published version and rows it started from, and who changed it last.
  It is kept on disk, so it survives a restart or a closed browser.
- `<plan>.published.json` records who published the current file and when. When the
  file no longer matches it, the file was edited by hand.

Every row gets a stable `id` (kept when it has one), so predictions and accuracy
records follow a row when the list is reordered. Each replaced version of the file
is kept in `<plan dir>/backups/` (the newest `MAX_BACKUPS`), and the new one
replaces it in one step, so the predictor never reads a partial file.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import secrets
import shutil
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from aibol.events.normalize import Normalizer
from aibol.plan.load import parse_plan, parse_time
from aibol.plan.models import Plan, PlanError
from aibol.sources.stations import StationTable

COLUMNS = (
    "id",
    "station",
    "event",
    "latitude",
    "longitude",
    "end_station",
    "end_latitude",
    "end_longitude",
    "duration_min",
    "end_time",
    "status",
    "expected_start",
    "notes",
)
TIME_COLUMNS = ("expected_start", "end_time")  # local in the form, UTC in the file
MAX_ROWS = 2000
MAX_BACKUPS = 200


class StoreError(Exception):
    def __init__(self, status: int, message: str, errors: list[str] | None = None):
        self.status = status
        self.message = message
        self.errors = errors or []
        super().__init__(message)


def version_of(data: bytes | None) -> str | None:
    return None if data is None else hashlib.sha256(data).hexdigest()


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def row_key(row: dict) -> str | None:
    """A row's id, or `r<row>` for a row from a file without ids (as the predictor names it)."""
    return _cell(row.get("id")) or (f"r{row['row']}" if row.get("row") else None)


def _new_id(taken: set[str]) -> str:
    while True:
        uid = "e" + secrets.token_hex(3)
        if uid not in taken:
            return uid


def assign_ids(rows: list[dict], taken: set[str] = frozenset()) -> None:
    """Give every row without an id a new one, in place, avoiding `taken` too."""
    used = set(taken) | {_cell(r.get("id")) for r in rows} - {""}
    for r in rows:
        if not _cell(r.get("id")):
            r["id"] = _new_id(used)
            used.add(r["id"])


def _prune(backups: Path, stem: str, keep: int) -> None:
    old = sorted(backups.glob(f"{stem}-*.csv"))
    for f in old[: max(0, len(old) - keep)]:
        f.unlink(missing_ok=True)


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}-", suffix=path.suffix)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


class PlanStore:
    def __init__(
        self,
        path: Path,
        stations: StationTable,
        normalizer: Normalizer,
        tz: str = "UTC",
        conflict_nm: float = 2.0,
    ):
        self.path = Path(path)
        self.draft_path = self.path.with_name(f"{self.path.stem}.draft.json")
        self.meta_path = self.path.with_name(f"{self.path.stem}.published.json")
        self.stations = stations
        self.normalizer = normalizer
        self.tz = tz
        self.conflict_nm = conflict_nm
        self._mx = threading.RLock()

    # -- reading -----------------------------------------------------------------

    def _bytes(self) -> bytes | None:
        try:
            return self.path.read_bytes()
        except FileNotFoundError:
            return None

    def _local(self, value: str) -> str:
        """A time column as a wall-clock time in the display time zone, for the form."""
        try:
            t = parse_time(value, self.tz)
        except ValueError:
            return value  # shown as written; validation reports the error
        return t.astimezone(ZoneInfo(self.tz)).strftime("%Y-%m-%dT%H:%M")

    def _rows(self, data: bytes | None) -> list[dict]:
        rows = []
        if data is None:
            return rows
        reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
        for i, raw in enumerate(reader, start=1):  # numbered as the predictor numbers rows
            r = {str(k).strip().lower(): (v or "").strip() for k, v in raw.items() if k}
            if not any(r.values()):
                continue
            row = {c: r.get(c, "") for c in COLUMNS} | {"row": i}
            for c in TIME_COLUMNS:
                if row[c]:
                    row[c] = self._local(row[c])
            rows.append(row)
        return rows

    def published(self) -> dict:
        data = self._bytes()
        return {
            "version": version_of(data),
            "rows": self._rows(data),
            "path": str(self.path),
        } | self.edit_info(data)

    def edit_info(self, data: bytes | None = None) -> dict:
        """When the published list last changed, and who published it (None: by hand)."""
        data = self._bytes() if data is None else data
        if data is None:
            return {"edited_at": None, "edited_by": None}
        try:
            meta = json.loads(self.meta_path.read_text())
        except OSError, ValueError:
            meta = {}
        if meta.get("version") == version_of(data):
            return {"edited_at": meta.get("at"), "edited_by": meta.get("by")}
        mtime = datetime.fromtimestamp(self.path.stat().st_mtime, UTC)
        return {
            "edited_at": mtime.isoformat(timespec="seconds").replace("+00:00", "Z"),
            "edited_by": None,
        }

    def draft(self) -> dict | None:
        try:
            return json.loads(self.draft_path.read_text())
        except FileNotFoundError:
            return None
        except ValueError:
            return None  # unreadable: treated as no draft

    # -- validation ----------------------------------------------------------------

    def to_csv(self, rows: list[dict]) -> str:
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(COLUMNS)
        i_times = [COLUMNS.index(c) for c in TIME_COLUMNS]
        for r in rows:
            cells = [_cell(r.get(c)) for c in COLUMNS]
            for i in i_times:
                if cells[i]:
                    try:  # stored in UTC so the file does not depend on the display time zone
                        cells[i] = parse_time(cells[i], self.tz).strftime("%Y-%m-%dT%H:%MZ")
                    except ValueError:
                        pass  # validation reports it
            w.writerow(cells)
        return buf.getvalue()

    def check(self, rows: list[dict]) -> tuple[Plan | None, list[str]]:
        """(plan, []) for a valid list, or (None, errors by row)."""
        try:
            return parse_plan(
                self.to_csv(rows), self.stations, self.normalizer, self.conflict_nm, self.tz
            ), []
        except PlanError as e:
            return None, e.errors

    @staticmethod
    def clean(rows) -> list[dict]:
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise StoreError(400, "expected rows: [...]")
        if len(rows) > MAX_ROWS:
            raise StoreError(400, f"more than {MAX_ROWS} rows")
        out = []
        for r in rows:
            row = {c: _cell(r.get(c)) for c in COLUMNS}
            if any(v for c, v in row.items() if c != "id"):
                out.append(row)
        return out

    # -- writing -----------------------------------------------------------------

    def _write_published(self, text: str, by: str | None) -> None:
        """Back up the current file, replace it, and record who published it."""
        data = text.encode()
        if self.path.exists():
            backups = self.path.parent / "backups"
            backups.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")  # several saves a second
            shutil.copy2(self.path, backups / f"{self.path.stem}-{stamp}.csv")
            _prune(backups, self.path.stem, MAX_BACKUPS)
        _atomic_write(self.path, data)
        meta = {"version": version_of(data), "at": _now(), "by": by}
        _atomic_write(self.meta_path, json.dumps(meta).encode())

    def save_draft(self, rows, by: str | None) -> dict:
        """Store the edit view's rows (valid or not). Returns ids, errors and the plan if valid."""
        if not isinstance(rows, list):
            raise StoreError(400, "expected rows: [...]")
        with self._mx:
            pub = self.published()
            d = self.draft()
            if d is None:
                # A new draft: its rows are the published rows, which need ids to match.
                if any(not r["id"] for r in pub["rows"]):
                    pub = self._give_ids(pub)
                by_row = {r["row"]: r["id"] for r in pub["rows"]}
                for r in rows:
                    if isinstance(r, dict) and not _cell(r.get("id")) and r.get("row") in by_row:
                        r["id"] = by_row[r["row"]]
            rows = self.clean(rows)
            assign_ids(rows, {k for r in pub["rows"] if (k := row_key(r))})
            d = d or {
                "base_version": pub["version"],
                "base_rows": pub["rows"],
                "since": _now(),
            }
            d |= {"rows": rows, "by": by, "updated": _now()}
            _atomic_write(self.draft_path, json.dumps(d).encode())
        plan, errors = self.check(rows)
        return {
            "ids": [r["id"] for r in rows],
            "errors": errors,
            "warnings": plan.warnings if plan else [],
            "plan": plan,
        }

    def _give_ids(self, pub: dict) -> dict:
        """Add ids to a published file without them; when and by whom it was edited stay."""
        rows = [{c: r.get(c, "") for c in COLUMNS} for r in pub["rows"]]
        assign_ids(rows)
        text = self.to_csv(rows)
        _atomic_write(self.path, text.encode())
        meta = {
            "version": version_of(text.encode()),
            "at": pub["edited_at"],
            "by": pub["edited_by"],
        }
        _atomic_write(self.meta_path, json.dumps(meta).encode())
        return self.published()

    def discard(self) -> None:
        with self._mx:
            self.draft_path.unlink(missing_ok=True)

    def publish(self, by: str | None, force: bool = False) -> dict:
        with self._mx:
            d = self.draft()
            if d is None:
                raise StoreError(400, "there are no changes to publish")
            plan, errors = self.check(d["rows"])
            if plan is None:
                raise StoreError(422, "the list was not published", errors)
            pub = self.published()
            if pub["version"] != d.get("base_version") and not force:
                raise StoreError(
                    409,
                    "the published events list was changed (by hand) since this draft started",
                    changes(d.get("base_rows", []), pub["rows"]),
                )
            self._write_published(self.to_csv(d["rows"]), by)
            self.draft_path.unlink(missing_ok=True)
        return {"rows": len(d["rows"])}

    def set_done(self, key: str, done: bool, by: str | None) -> dict:
        """Mark a row done (or not) at once in the published list, and in the draft.

        A row only in the draft (added since publishing) changes in the draft only.
        """
        with self._mx:
            pub = self.published()
            d = self.draft()
            in_pub = [r for r in pub["rows"] if row_key(r) == key]
            in_draft = [r for r in (d or {}).get("rows", []) if row_key(r) == key]
            if not in_pub and not in_draft:
                raise StoreError(404, f"no row {key!r} in the events list")
            status = "done" if done else ""
            for r in in_pub + in_draft:
                if done or r["status"] == "done":
                    r["status"] = status
            if in_pub:
                rows = [{c: r.get(c, "") for c in COLUMNS} for r in pub["rows"]]
                assign_ids(rows)  # a file without ids gets them now
                text = self.to_csv(rows)
                self._write_published(text, by)
                if d is not None and d.get("base_version") == pub["version"]:
                    # The draft still starts from the published list, which now has this change.
                    d["base_version"] = version_of(text.encode())
                    d["base_rows"] = self._rows(text.encode())
            if d is not None:
                _atomic_write(self.draft_path, json.dumps(d).encode())
        return {"published": bool(in_pub)}


def changes(before: list[dict], after: list[dict]) -> list[str]:
    """What changed between two versions of the list, one line per row."""

    def label(r):
        return f"{r.get('station', '')} {r.get('event', '')}".strip() or "(empty row)"

    a = {row_key(r): r for r in before}
    b = {row_key(r): r for r in after}
    out = []
    for k, r in b.items():
        if k not in a:
            out.append(f"{label(r)}: added")
        elif any(_cell(r.get(c)) != _cell(a[k].get(c)) for c in COLUMNS):
            out.append(f"{label(r)}: changed")
    out += [f"{label(r)}: removed" for k, r in a.items() if k not in b]
    if not out and [row_key(r) for r in before] != [row_key(r) for r in after]:
        out.append("rows reordered")
    return out
