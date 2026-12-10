"""Read and validate the events list CSV; mark rows done from the event log."""

from __future__ import annotations

import csv
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from aibol.events.activities import Activity
from aibol.events.normalize import Normalizer
from aibol.events.visits import CruiseLog
from aibol.geo import distance_nm
from aibol.plan.models import Plan, PlanError, PlanRow
from aibol.sources.stations import StationTable

REQUIRED = ("station", "event")
OPTIONAL = ("id", "latitude", "longitude", "duration_min", "status", "expected_start", "notes")


def _num(value: str, field: str, where: str, errors: list[str]) -> float | None:
    if value is None or value.strip() == "":
        return None
    try:
        return float(value)
    except ValueError:
        errors.append(f"{where}: {field} {value!r} is not a number")
        return None


def parse_time(value: str, tz: str) -> datetime:
    """ISO 8601 date and time; without a UTC offset it is read in `tz`. Returns UTC."""
    t = datetime.fromisoformat(value.strip().replace("z", "Z"))
    if t.tzinfo is None:
        t = t.replace(tzinfo=ZoneInfo(tz))
    return t.astimezone(UTC)


def _time(value: str, field: str, where: str, tz: str, errors: list[str]) -> datetime | None:
    if value is None or value.strip() == "":
        return None
    try:
        return parse_time(value, tz)
    except ValueError:
        errors.append(
            f"{where}: {field} {value!r} is not a date and time (use e.g. 2026-11-20 22:00)"
        )
        return None


def load_plan(
    path: Path,
    stations: StationTable,
    normalizer: Normalizer,
    conflict_nm: float = 2.0,
    tz: str = "UTC",
) -> Plan:
    """Load the events list. Raises PlanError listing every problem by row."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as e:
        raise PlanError([f"cannot read {path}: {e}"]) from e
    plan = parse_plan(text, stations, normalizer, conflict_nm, tz, path.name)
    plan.path, plan.mtime = path, path.stat().st_mtime
    return plan


def parse_plan(
    text: str,
    stations: StationTable,
    normalizer: Normalizer,
    conflict_nm: float = 2.0,
    tz: str = "UTC",
    name: str = "events list",
) -> Plan:
    """Validate events list CSV text (a file, or a draft from the edit view)."""
    reader = csv.DictReader(text.splitlines())
    headers = [h.strip().lower() for h in (reader.fieldnames or [])]
    missing = [h for h in REQUIRED if h not in headers]
    if missing:
        raise PlanError([f"{name}: missing column(s) {', '.join(missing)}"])
    unknown = [h for h in headers if h and h not in REQUIRED + OPTIONAL]

    errors: list[str] = []
    warnings: list[str] = [f"unknown column ignored: {h}" for h in unknown]
    rows: list[PlanRow] = []
    seen_ids: dict[str, int] = {}
    for i, raw in enumerate(reader, start=1):
        r = {str(k).strip().lower(): (v or "").strip() for k, v in raw.items() if k is not None}
        if not any(r.values()):
            continue  # blank line
        where = f"row {i} (line {i + 1})"
        n_err = len(errors)
        for f in REQUIRED:
            if not r.get(f):
                errors.append(f"{where}: {f} is missing")
        lat = _num(r.get("latitude", ""), "latitude", where, errors)
        lon = _num(r.get("longitude", ""), "longitude", where, errors)
        dur = _num(r.get("duration_min", ""), "duration_min", where, errors)
        expected = _time(r.get("expected_start", ""), "expected_start", where, tz, errors)
        if (lat is None) != (lon is None):
            errors.append(f"{where}: give both latitude and longitude, or neither")
        if lat is not None and not -90 <= lat <= 90:
            errors.append(f"{where}: latitude {lat} is out of range")
        if lon is not None and not -180 <= lon <= 180:
            errors.append(f"{where}: longitude {lon} is out of range")
        if dur is not None and dur <= 0:
            errors.append(f"{where}: duration_min must be greater than 0 (got {dur:g})")
        status = r.get("status", "").lower() or None
        if status not in (None, "done", "skip"):
            errors.append(f"{where}: status must be done, skip or empty (got {status!r})")
        uid = r.get("id", "")
        if uid:
            if uid in seen_ids:
                errors.append(f"{where}: id {uid!r} is also used by row {seen_ids[uid]}")
            else:
                seen_ids[uid] = i
        if len(errors) > n_err:
            continue

        name = r["station"]
        known = stations.lookup(name)
        if known is None and lat is None:
            errors.append(
                f"{where}: station {name!r} is not in the station list; add latitude and longitude"
            )
            continue
        if known is not None and lat is not None:
            d = distance_nm(lat, lon, known.lat, known.lon)
            if d > conflict_nm:
                warnings.append(
                    f"{where}: coordinates for {known.name} are {d:.1f} nm from the station list "
                    f"position; using the coordinates in the file"
                )
        station = known.name if known else name
        if lat is None:
            lat, lon = known.lat, known.lon

        activity = normalizer.activity(r["event"])
        rule = normalizer.rules.get(activity) if activity else None
        if activity is None:
            warnings.append(
                f"{where}: event {r['event']!r} is not in the mapping table; kept as written"
                + ("" if dur else " and has no duration_min, so it has no estimate")
            )
        rows.append(
            PlanRow(
                row=i,
                station=station,
                lat=lat,
                lon=lon,
                event=r["event"],
                activity=activity or r["event"],
                mapped=activity is not None,
                blocking=rule.blocking if rule else True,
                duration_min=dur,
                status=status,
                expected_start=expected,
                notes=r.get("notes", ""),
                uid=uid,
            )
        )
    if errors:
        raise PlanError(errors)
    plan = Plan(rows, None, None, warnings)
    apply_status(plan, None)
    return plan


def apply_status(plan: Plan, log: CruiseLog | None) -> None:
    """Mark rows done or in progress from the event log; `status` takes priority.

    Plan visits and logged station visits are matched in order: each plan visit
    looks for the next logged visit to the same station. Rows in a matched visit
    are done when an activity of the same canonical type was logged there.
    """
    for r in plan.rows:
        r.state, r.actual_start, r.actual_end = "pending", None, None
    if log is not None:
        _match(plan, log)
    for r in plan.rows:
        if r.status == "skip":
            r.state = "skip"
        elif r.status == "done":
            r.state = "done"


def _visit_candidates(log: CruiseLog) -> list[tuple[str, list[Activity]]]:
    """Each logged visit with its activities, plus non-blocking activities at that
    station that started before the next visit."""
    out = []
    for i, v in enumerate(log.visits):
        nxt = log.visits[i + 1].start if i + 1 < len(log.visits) else None
        extra = [
            a
            for a in log.activities
            if not a.blocking
            and a.station == v.station
            and a.status in ("complete", "in_progress")
            and a.start >= v.arrival
            and (nxt is None or a.start < nxt)
        ]
        acts = [a for a in v.activities if a.status in ("complete", "in_progress")]
        out.append((v.station, sorted(acts + extra, key=lambda a: a.start)))
    return out


def _match(plan: Plan, log: CruiseLog) -> None:
    logged = _visit_candidates(log)
    j = 0
    for pv in plan.visits:
        k = next((k for k in range(j, len(logged)) if logged[k][0] == pv.station), None)
        if k is None:
            break  # later plan visits have not happened yet
        pool = list(logged[k][1])
        for r in pv.rows:
            a = next((a for a in pool if a.activity == r.activity), None)
            if a is None:
                continue
            pool.remove(a)
            r.state = "in_progress" if a.status == "in_progress" else "done"
            r.actual_start, r.actual_end = a.start, a.end
        j = k + 1


class PlanWatcher:
    """Reloads the events list when the file changes; keeps the last valid one."""

    def __init__(
        self,
        path: Path,
        stations: StationTable,
        normalizer: Normalizer,
        conflict_nm,
        tz: str = "UTC",
    ):
        self.path = Path(path)
        self.tz = tz
        self.stations = stations
        self.normalizer = normalizer
        self.conflict_nm = conflict_nm
        self.plan: Plan | None = None
        self.errors: list[str] = []
        self.loaded_at: datetime | None = None
        self._mtime: float | None = None

    def check(self) -> bool:
        """Reload if the file changed. Returns True when the file changed (valid or not).

        An invalid file leaves the last valid list in use and sets `errors`.
        """
        try:
            mtime = self.path.stat().st_mtime
        except OSError as e:
            self.errors = [f"cannot read {self.path}: {e}"]
            return False
        if mtime == self._mtime:
            return False
        self._mtime = mtime
        try:
            plan = load_plan(self.path, self.stations, self.normalizer, self.conflict_nm, self.tz)
        except PlanError as e:
            self.errors = e.errors
            return True
        self.plan, self.errors = plan, []
        return True
