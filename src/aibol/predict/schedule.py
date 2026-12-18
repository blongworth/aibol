"""Assemble the schedule (gating, labels, data freshness) and write schedule.json."""

from __future__ import annotations

import json
import os
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from aibol.plan.models import Plan, PlanRow
from aibol.predict.simulate import DeadlineRuns, PredEvent, TowRuns, summarize

LABELS = {
    "history": None,
    "manual": "manual",
    "plan-based": "plan-based",
    "no-estimate": "no estimate",
}
SCHEMA_VERSION = 1


def iso(t: datetime | None) -> str | None:
    return t.isoformat(timespec="seconds").replace("+00:00", "Z") if t else None


@dataclass
class SourceInfo:
    status: str  # fresh | stale | unavailable
    age_s: float | None = None
    last: datetime | None = None
    detail: str | None = None

    def as_dict(self) -> dict:
        return {
            "status": self.status,
            "age_s": None if self.age_s is None else round(self.age_s),
            "last": iso(self.last),
            "detail": self.detail,
        }


@dataclass
class ScheduleInputs:
    now: datetime
    cruise: str
    display_count: int
    timezone: str
    plan: Plan | None
    plan_errors: list[str]
    events: list[PredEvent]
    sources: dict[str, SourceInfo]
    ship: dict = field(default_factory=dict)
    current: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    model: dict = field(default_factory=dict)
    page: dict = field(default_factory=dict)  # settings for the web page
    round_min: int = 5  # the page rounds displayed times to this many minutes


def _median(xs: list[float]) -> float:
    return sorted(xs)[len(xs) // 2]


def _planned_tow(r: PlanRow) -> dict:
    return {
        "start_station": r.station,
        "end_station": r.end_station,
        "end_lat": r.end_lat,
        "end_lon": r.end_lon,
        "planned_end_time": iso(r.end_time),
        "planned_length_min": r.duration_min,
        "deploy_min": r.deploy_min,
        "recover_min": r.recover_min,
    }


def tow_entry(ev: PredEvent, now: datetime) -> dict:
    """What the runs say about one tow: what ended it, where, and its handling times.

    `ended_by` is the end condition reached first in most runs (station, time,
    length or none); `ended_by_share` gives the share of runs for each. The stop
    position is that of the run with the median distance covered.
    """
    tr: TowRuns = ev.tow
    out = _planned_tow(ev.row)
    n = len(tr.ended_by)
    counts = Counter(tr.ended_by)
    ended_by = counts.most_common(1)[0][0] if n else None
    order = sorted(range(n), key=lambda i: tr.covered_nm[i])
    mid = order[n // 2] if n else None
    in_water = [s + tr.deploy_min for s in ev.starts]
    out_of_water = [e - tr.recover_min for e in ev.ends]
    out |= {
        "ended_by": ended_by,
        "ended_by_share": {k: round(v / n, 3) for k, v in counts.most_common()},
        "reaches_end_station": bool(tr.end_station) and ended_by == "station",
        "water_min": round(_median(tr.water_min), 1) if n else None,
        "covered_nm": round(tr.covered_nm[mid], 1) if mid is not None else None,
        "stop_lat": round(tr.stop_lat[mid], 4) if mid is not None else None,
        "stop_lon": round(tr.stop_lon[mid], 4) if mid is not None else None,
        "in_water": iso(summarize(in_water, now)[0]) if n else None,
        "out_of_water": iso(summarize(out_of_water, now)[0]) if n else None,
    }
    return out


def _cruise_times(inp: ScheduleInputs, out_events: list[dict]) -> dict:
    """Planned and actual departure; planned and predicted arrival, and whether it is late."""
    plan = inp.plan
    out: dict = {"start": None, "end": None}
    if plan is None:
        return out
    if (dep := plan.depart) is not None:
        out["start"] = {
            "station": dep.station,
            "planned": iso(dep.expected_start),
            "actual": iso(dep.actual_start),
            "departed": dep.state in ("done", "skip"),
        }
    if (arr := plan.arrive) is not None:
        ev = next((e for e in out_events if e["kind"] == "cruise-end"), None)
        pred = next((e for e in inp.events if e.kind == "cruise-end"), None)
        end = {
            "station": arr.station,
            "planned": iso(arr.expected_start),
            "state": arr.state,
            "start": None,
            "start_p10": None,
            "start_p90": None,
            "label": None,
            "late": False,
            "late_min": None,
            "late_share": None,
            "deadline": None,
        }
        if pred is not None and ev is not None:
            end |= {k: ev[k] for k in ("start", "start_p10", "start_p90", "label")}
            if arr.expected_start is not None and pred.starts:
                planned = (arr.expected_start - inp.now).total_seconds() / 60
                late_min = _median(pred.starts) - planned
                end["late_min"] = round(late_min)
                end["late_share"] = round(
                    sum(t > planned for t in pred.starts) / len(pred.starts), 3
                )
                end["late"] = late_min > inp.round_min
            if pred.deadline is not None:
                end["deadline"] = _deadline(pred.deadline, arr.expected_start, inp)
        out["end"] = end
    return out


def _deadline(dl: DeadlineRuns, planned: datetime, inp: ScheduleInputs) -> dict:
    """What the deadline runs say: when to leave for port, and what likely won't fit."""
    dropped = [
        e.id
        for e in inp.events
        if e.kind == "activity" and e.fits_share is not None and e.fits_share < 0.5
    ]
    return {
        "planned": iso(planned),
        "leave_for_port": iso(summarize(dl.leave, inp.now)[0]),
        "arrive": iso(summarize(dl.arrive, inp.now)[0]),
        "on_time_share": round(sum(t <= dl.planned_min for t in dl.arrive) / dl.n_runs, 3),
        "can_meet": _median(dl.earliest) <= dl.planned_min,
        "dropped": dropped,
        "n_dropped": len(dropped),
    }


def _gate(basis: str, stale: bool) -> tuple[bool, str | None]:
    """(show interval?, label)."""
    if stale:
        return False, "stale data"
    return basis == "history", LABELS[basis]


def build_schedule(inp: ScheduleInputs) -> dict:
    stale_sources = [
        k for k in ("ship", "elog") if inp.sources.get(k, SourceInfo("fresh")).status != "fresh"
    ]
    stale = bool(stale_sources)
    out_events = []
    if inp.plan is not None:
        for r in inp.plan.rows:
            if r.state in ("done", "skip"):
                kind = {"start": "cruise-start", "end": "cruise-end"}.get(r.cruise, "activity")
                out_events.append(
                    {
                        "id": r.id,
                        "kind": kind,
                        "station": r.station,
                        "activity": r.activity,
                        "row": r.row,
                        "state": r.state,
                        "start": iso(r.actual_start),
                        "end": iso(r.actual_end),
                        "start_p10": None,
                        "start_p90": None,
                        "end_p10": None,
                        "end_p90": None,
                        "label": None,
                        "expected_start": iso(r.expected_start),
                        "manual_weight": None,
                        "notes": r.notes,
                        "tow": _planned_tow(r) if r.tow else None,
                        "fits_share": None,
                    }
                )
    for ev in inp.events:
        s50, s10, s90 = summarize(ev.starts, inp.now)
        e50, e10, e90 = summarize(ev.ends, inp.now)
        show_s, label_s = _gate(ev.start_basis, stale)
        show_e, label_e = _gate(ev.end_basis, stale)
        state = ev.row.state if ev.row else "pending"
        if state == "in_progress" and ev.row.actual_start:
            s50, show_s = ev.row.actual_start, False  # already started: actual time
            label_s = "started"
        if ev.kind == "cruise-start":
            show_s = show_e = False  # the planned departure: a set time, no spread
            label_s = label_e = "planned"
        out_events.append(
            {
                "id": ev.id,
                "kind": ev.kind,
                "station": ev.station,
                "activity": ev.activity,
                "row": ev.row.row if ev.row else None,
                "state": state,
                "start": iso(s50),
                "end": iso(e50),
                "start_p10": iso(s10) if show_s else None,
                "start_p90": iso(s90) if show_s else None,
                "end_p10": iso(e10) if show_e else None,
                "end_p90": iso(e90) if show_e else None,
                "label": label_s,
                "end_label": label_e,
                "basis": ev.end_basis,
                "expected_start": iso(ev.row.expected_start) if ev.row else None,
                "manual_weight": (None if ev.manual_weight is None else round(ev.manual_weight, 2)),
                "notes": "; ".join([*ev.notes, (ev.row.notes if ev.row else "")]).strip("; "),
                "tow": tow_entry(ev, inp.now) if ev.tow is not None else None,
                "fits_share": None if ev.fits_share is None else round(ev.fits_share, 3),
            }
        )
    return {
        "schema": SCHEMA_VERSION,
        "generated_at": iso(inp.now),
        "cruise": inp.cruise,
        "display_count": inp.display_count,
        "timezone": inp.timezone,
        "round_min": inp.round_min,
        "page": inp.page,
        "cruise_times": _cruise_times(inp, out_events),
        "ship": inp.ship,
        "current": inp.current,
        "sources": {k: v.as_dict() for k, v in inp.sources.items()},
        "stale_sources": stale_sources,
        "plan": {
            "path": str(inp.plan.path) if inp.plan and inp.plan.path else None,
            "modified": (
                iso(datetime.fromtimestamp(inp.plan.mtime).astimezone())
                if inp.plan and inp.plan.mtime
                else None
            ),
            "errors": inp.plan_errors,
            "warnings": inp.plan.warnings if inp.plan else [],
        },
        "notes": inp.notes,
        "model": inp.model,
        "events": out_events,
    }


def write_schedule(path: Path, data: dict) -> None:
    """Replace the file in one step so a reader never sees a partial file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".schedule-", suffix=".json")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
