"""Read and validate the events list CSV; mark rows done from the event log."""

from __future__ import annotations

import csv
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from aibol.events.activities import Activity
from aibol.events.normalize import Normalizer
from aibol.events.track import Track
from aibol.events.visits import CruiseLog
from aibol.geo import distance_nm
from aibol.plan.models import Plan, PlanError, PlanRow
from aibol.sources.stations import StationTable

REQUIRED = ("station", "event")
OPTIONAL = (
    "id",
    "latitude",
    "longitude",
    "duration_min",
    "status",
    "expected_start",
    "notes",
    # tow rows only: where the tow ends (a station, or a point) and when it stops
    "end_station",
    "end_latitude",
    "end_longitude",
    "end_time",
)
TOW_COLUMNS = ("end_station", "end_latitude", "end_longitude", "end_time")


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
        end_lat = _num(r.get("end_latitude", ""), "end_latitude", where, errors)
        end_lon = _num(r.get("end_longitude", ""), "end_longitude", where, errors)
        end_time = _time(r.get("end_time", ""), "end_time", where, tz, errors)
        if (end_lat is None) != (end_lon is None):
            errors.append(f"{where}: give both end_latitude and end_longitude, or neither")
        if end_lat is not None and not -90 <= end_lat <= 90:
            errors.append(f"{where}: end_latitude {end_lat} is out of range")
        if end_lon is not None and not -180 <= end_lon <= 180:
            errors.append(f"{where}: end_longitude {end_lon} is out of range")
        if end_lat is not None and not r.get("end_station"):
            errors.append(f"{where}: end_latitude and end_longitude need an end_station name")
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
        is_tow = bool(rule and rule.tow)
        given = [c for c in TOW_COLUMNS if r.get(c)]
        if given and not is_tow:
            errors.append(
                f"{where}: {', '.join(given)} {'is' if len(given) == 1 else 'are'} only for "
                f"tows, and {r['event']!r} is not a tow"
            )
            continue
        cruise = rule.cruise if rule else None
        if cruise:
            bad = [c for c in ("duration_min", *TOW_COLUMNS) if r.get(c)]
            if bad:
                errors.append(
                    f"{where}: {', '.join(bad)} cannot be set on a {r['event']!r} row "
                    "(its expected_start is the planned "
                    f"{'departure' if cruise == 'start' else 'arrival'})"
                )
                continue
            if expected is None:
                warnings.append(
                    f"{where}: {r['event']!r} has no expected_start, so the cruise has no "
                    f"planned {'start' if cruise == 'start' else 'end'}"
                )
        end_station = None
        if r.get("end_station"):
            end_name = r["end_station"]
            end_known = stations.lookup(end_name)
            if end_known is None and end_lat is None:
                errors.append(
                    f"{where}: end_station {end_name!r} is not in the station list; "
                    "add end_latitude and end_longitude"
                )
                continue
            if end_known is not None and end_lat is not None:
                d = distance_nm(end_lat, end_lon, end_known.lat, end_known.lon)
                if d > conflict_nm:
                    warnings.append(
                        f"{where}: end coordinates for {end_known.name} are {d:.1f} nm from the "
                        "station list position; using the coordinates in the file"
                    )
            end_station = end_known.name if end_known else end_name
            if end_lat is None:
                end_lat, end_lon = end_known.lat, end_known.lon
        if is_tow and not (end_station or end_time or dur):
            warnings.append(
                f"{where}: tow {r['event']!r} has no end station, end_time or duration_min, "
                "so it has no estimate; add an end time or a planned length"
            )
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
                tow=is_tow,
                end_station=end_station,
                end_lat=end_lat,
                end_lon=end_lon,
                end_time=end_time,
                deploy_min=rule.deploy_min if is_tow else 0.0,
                recover_min=rule.recover_min if is_tow else 0.0,
                duration_min=dur,
                status=status,
                expected_start=expected,
                notes=r.get("notes", ""),
                uid=uid,
                cruise=cruise,
            )
        )
    _check_cruise_rows(rows, errors)
    if errors:
        raise PlanError(errors)
    plan = Plan(rows, None, None, warnings)
    apply_status(plan, None)
    return plan


def _check_cruise_rows(rows: list[PlanRow], errors: list[str]) -> None:
    """One Depart row, first; one Arrive row, last; arrival after departure."""

    def where(r: PlanRow) -> str:
        return f"row {r.row} (line {r.row + 1})"

    for kind, name, pos, place in (("start", "Depart", 0, "first"), ("end", "Arrive", -1, "last")):
        found = [r for r in rows if r.cruise == kind]
        for r in found[1:]:
            errors.append(f"{where(r)}: only one {name} row is allowed (also row {found[0].row})")
        if found and rows[pos] is not found[0]:
            errors.append(f"{where(found[0])}: the {name} row must be the {place} row")
    dep = next((r for r in rows if r.cruise == "start"), None)
    arr = next((r for r in rows if r.cruise == "end"), None)
    if dep and arr and dep.expected_start and arr.expected_start:
        if arr.expected_start <= dep.expected_start:
            errors.append(
                f"{where(arr)}: planned arrival {arr.expected_start:%Y-%m-%d %H:%MZ} is not "
                f"after the planned departure {dep.expected_start:%Y-%m-%d %H:%MZ}"
            )


def apply_status(
    plan: Plan, log: CruiseLog | None, radius_nm: float = 1.0, track: Track | None = None
) -> None:
    """Mark rows done or in progress from the event log; `status` takes priority.

    Plan visits and logged station visits are matched in order: each plan visit
    looks for the next logged visit to the same station. Rows in a matched visit
    are done when an activity of the same canonical type was logged there.
    Tow rows are matched separately, in list order, to logged tows of the same
    activity that started at the row's station (see `_match_tows`).
    The Depart row is done once the ship has left port (see `_match_departure`);
    the Arrive row is only ever done by its `status`.
    """
    for r in plan.rows:
        r.state, r.actual_start, r.actual_end = "pending", None, None
    if log is not None:
        _match(plan, log)
        _match_tows(plan, log, radius_nm)
    _match_departure(plan, log, radius_nm, track)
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
        rows = [r for r in pv.rows if not r.tow]
        if not rows:
            continue  # a tow-only visit: no station work to match
        k = next((k for k in range(j, len(logged)) if logged[k][0] == pv.station), None)
        if k is None:
            break  # later plan visits have not happened yet
        pool = list(logged[k][1])
        for r in rows:
            a = next((a for a in pool if a.activity == r.activity), None)
            if a is None:
                continue
            pool.remove(a)
            r.state = "in_progress" if a.status == "in_progress" else "done"
            r.actual_start, r.actual_end = a.start, a.end
        j = k + 1


def _match_tows(plan: Plan, log: CruiseLog, radius_nm: float) -> None:
    """Each tow row takes the next logged tow of its activity that started at its station."""
    tows = [a for a in log.activities if a.tow and a.status in ("complete", "in_progress")]
    j = 0
    for r in (r for r in plan.rows if r.tow):
        for k in range(j, len(tows)):
            a = tows[k]
            here = a.station is not None and a.station.lower() == r.station.lower()
            if not here and a.lat is not None and a.lon is not None:
                here = distance_nm(a.lat, a.lon, r.lat, r.lon) <= radius_nm
            if a.activity == r.activity and here:
                r.state = "in_progress" if a.status == "in_progress" else "done"
                r.actual_start, r.actual_end = a.start, a.end
                j = k + 1
                break
        else:
            break  # later tows have not happened yet


def _match_departure(
    plan: Plan, log: CruiseLog | None, radius_nm: float, track: Track | None
) -> None:
    """Depart is done when the track shows the ship leaving the port circle: a fix
    inside followed, without a gap, by a fix outside (the latest such exit gives
    the departure time; returning to port later does not undo it). Without an
    observed exit, a ship in port now has not departed; otherwise Depart is done
    when the event log has any activity this cruise."""
    dep = plan.depart
    if dep is None:
        return
    if track:
        fixes = track.fixes
        inside = [distance_nm(f.lat, f.lon, dep.lat, dep.lon) <= radius_nm for f in fixes]
        left = None
        for i in range(len(fixes) - 1):
            if inside[i] and not inside[i + 1]:
                t = track.departure(fixes[i].time, dep.lat, dep.lon, radius_nm, None)
                if t is not None:
                    left = t
        if left is not None:
            dep.state, dep.actual_start = "done", left
            return
        if inside[-1]:
            return  # in port now
    if log is not None and any(a.status in ("complete", "in_progress") for a in log.activities):
        dep.state = "done"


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
