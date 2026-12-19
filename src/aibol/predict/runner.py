"""The run loop: poll sources, re-predict on new data or on a timer, write outputs.

Each prediction starts from a `Snapshot` of the sources and models. The published
events list's prediction is written to schedule.json and the prediction log; a
draft from the edit view is predicted from the same snapshot (`predict_draft`), so
the two differ only by the edits, and is neither written nor logged.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from aibol.config import Config
from aibol.events.normalize import Normalizer
from aibol.events.visits import (
    CruiseLog,
    CurrentStatus,
    current_status,
    process_cruise,
    transit_legs,
)
from aibol.history import load_history
from aibol.model.durations import DurationModel
from aibol.model.recency import cruise_starts, recency_weights
from aibol.model.tows import TowSpeedModel
from aibol.model.transit import TransitModel
from aibol.plan.load import PlanWatcher, apply_status
from aibol.plan.models import Plan
from aibol.plan.store import PlanStore
from aibol.predict.record import append_predictions
from aibol.predict.schedule import ScheduleInputs, SourceInfo, build_schedule, iso, write_schedule
from aibol.predict.simulate import StartState, simulate
from aibol.sources.elog import EventSource, make_event_source
from aibol.sources.nes_api import HistoryCache
from aibol.sources.ship import ShipClient, ShipMonitor, ShipState
from aibol.sources.stations import StationTable


@dataclass
class Snapshot:
    now: datetime
    log: CruiseLog
    current: CurrentStatus
    durations: DurationModel
    transit: TransitModel
    ship: ShipState  # position and speed the prediction starts from
    tows: TowSpeedModel


def _say(msg: str) -> None:
    print(msg, flush=True)  # flush so service logs (systemd, launchd) show it at once


class Runner:
    def __init__(
        self,
        cfg: Config,
        ship: ShipMonitor | None = None,
        events: EventSource | None = None,
        history: dict[str, CruiseLog] | None = None,
        log=None,
    ):
        self.cfg = cfg
        self.say = log or _say
        th = cfg.thresholds
        self.stations = StationTable.load(cfg.paths.history)
        self.names = Normalizer.from_yaml(cfg.paths.instruments)
        self.notes_static: list[str] = []
        cache = HistoryCache(cfg.paths.history)
        if history is None:
            if cache.exists():
                history = load_history(
                    cache,
                    self.names,
                    self.stations,
                    th.station_radius_nm,
                    exclude={cfg.cruise.lower()} if cfg.cruise else None,
                )
            else:
                history = {}
                self.notes_static.append(
                    "no history cache: run `aibol build-history` before sailing"
                )
        self.history = history
        self.history_built = cache.meta().get("built_at")
        self.cruise_starts = cruise_starts(history)
        self.hist_acts = [a for lg in history.values() for a in lg.activities]
        self.hist_visits = [v for lg in history.values() for v in lg.visits]
        self.hist_legs = [
            leg
            for lg in history.values()
            for leg in transit_legs(
                lg.visits, self.stations, th.station_radius_nm, activities=lg.activities
            )
        ]
        self.ship = ship or ShipMonitor(
            ShipClient(cfg.sources.ship_url, cfg.sources.timeout_s),
            th.ship_stale_min,
            th.sog_window_min,
            th.max_speed_kn,
        )
        if events is None and (cfg.sources.elog_url or cfg.sources.elog_csv):
            events = make_event_source(
                cfg.sources.elog_url, cfg.sources.elog_csv, cfg.cruise, cfg.sources.timeout_s
            )
        self.events = events
        self.plan = PlanWatcher(
            cfg.paths.plan, self.stations, self.names, th.coord_conflict_nm, cfg.display.timezone
        )
        self.store = PlanStore(
            cfg.paths.plan, self.stations, self.names, cfg.display.timezone, th.coord_conflict_nm
        )
        self.last_predict: datetime | None = None
        self.schedule: dict | None = None
        self.snap: Snapshot | None = None
        # Predictions run on the loop's thread and on web server threads (drafts, publishing).
        self._mx = threading.RLock()

    # -- one cycle -----------------------------------------------------------

    def poll(self, now: datetime) -> bool:
        """Read all sources. True when there is a new event or a changed plan."""
        self.ship.poll(now)
        new_events = self.events.poll() if self.events is not None else 0
        with self._mx:
            plan_changed = self.plan.check()
        return bool(new_events) or plan_changed

    def step(self, now: datetime | None = None) -> bool:
        """Poll, and re-predict if something changed or the interval has passed."""
        now = now or datetime.now(UTC)
        changed = self.poll(now)
        due = (
            self.last_predict is None
            or (now - self.last_predict).total_seconds() >= self.cfg.run.predict_every_s
        )
        if changed or due:
            self.predict(now)
            return True
        return False

    def snapshot(self, now: datetime) -> Snapshot:
        """The event log, ship status and models as of now, shared by published and draft."""
        cfg, th = self.cfg, self.cfg.thresholds
        ship = self.ship.state
        evs = self.events.events if self.events is not None else []
        log = process_cruise(evs, self.names, self.stations, ship.track, th.station_radius_nm)
        cur = current_status(log, self.stations, ship.lat, ship.lon, th.station_radius_nm)
        durations = DurationModel(
            self.hist_acts,
            log.activities,
            th.min_samples,
            cfg.model.current_weight,
            cfg.model.max_duration_min,
            self.hist_visits,
            log.visits,
        )
        weights = recency_weights(self.cruise_starts, now, cfg.model.recency_half_life_y)
        transit = TransitModel(
            self.hist_legs,
            transit_legs(
                log.visits, self.stations, th.station_radius_nm, activities=log.activities
            ),
            th.min_samples,
            cfg.model.current_transit_weight,
            cfg.model.default_transit_kn,
            th.stopped_kn,
            th.max_speed_kn,
            weights,
        )
        tows = TowSpeedModel.build(
            self.hist_acts,
            log.activities,
            th.min_samples,
            cfg.model.current_transit_weight,
            th.tow_speed_min_kn,
            th.tow_speed_max_kn,
            weights,
        )
        return Snapshot(now, log, cur, durations, transit, ship, tows)

    def _schedule(self, plan: Plan | None, plan_errors: list[str], snap: Snapshot) -> dict:
        cfg, th = self.cfg, self.cfg.thresholds
        now, log, cur, ship = snap.now, snap.log, snap.current, snap.ship
        durations, transit = snap.durations, snap.transit
        pred = []
        if plan is not None:
            apply_status(plan, log, th.station_radius_nm, ship.track)
            start = StartState(now, cur.station, ship.lat, ship.lon, ship.sog_smoothed_kn)
            pred = simulate(
                plan,
                start,
                durations,
                transit,
                th.station_radius_nm,
                cfg.model.n_runs,
                cfg.model.seed,
                cfg.model.manual_full_h,
                cfg.model.manual_zero_h,
                snap.tows,
            )
        schedule = build_schedule(
            ScheduleInputs(
                now=now,
                cruise=cfg.cruise,
                display_count=cfg.display.display_count,
                timezone=cfg.display.timezone,
                round_min=cfg.display.round_min,
                plan=plan,
                plan_errors=plan_errors,
                events=pred,
                sources=self._sources(now),
                ship=self._ship_dict(),
                current={
                    "station": cur.station,
                    "activity": cur.activity.activity if cur.activity else None,
                    "activity_since": iso(cur.activity.start) if cur.activity else None,
                    "last_station": cur.last_visit.station if cur.last_visit else None,
                },
                notes=self._notes(log, durations, snap.tows),
                model=self._model_summary(plan, durations, transit, snap.tows),
                page={
                    "refresh_s": cfg.run.poll_s,
                    "schedule_stale_min": th.schedule_stale_min,
                },
            )
        )
        schedule["plan"] |= self.store.edit_info()
        return schedule

    def predict(self, now: datetime) -> dict:
        """Predict the published list; write schedule.json and log the prediction."""
        with self._mx:
            snap = self.snapshot(now)
            schedule = self._schedule(self.plan.plan, self.plan.errors, snap)
            out = Path(self.cfg.paths.out)
            write_schedule(out / "schedule.json", schedule)
            append_predictions(out / "predictions.parquet", schedule)
            self.last_predict, self.schedule, self.snap = now, schedule, snap
            return schedule

    def predict_draft(self, plan: Plan) -> dict:
        """Predict a draft list from the latest snapshot. Nothing is written or logged."""
        with self._mx:
            snap = self.snap or self.snapshot(datetime.now(UTC))
            return self._schedule(plan, [], snap)

    # -- helpers ---------------------------------------------------------------

    def _sources(self, now: datetime) -> dict[str, SourceInfo]:
        th = self.cfg.thresholds
        s = self.ship.state
        out = {"ship": SourceInfo(s.status, s.age_s, s.time, s.error)}
        if self.events is None:
            out["elog"] = SourceInfo("unavailable", detail="no event log source configured")
        else:
            e = self.events
            latest = e.events[-1].time if e.events else None
            detail = e.error or f"{len(e.events)} events; latest logged {iso(latest) or 'none'}"
            age = None if e.last_success is None else (now - e.last_success).total_seconds()
            out["elog"] = SourceInfo(e.status(now, th.elog_stale_min), age, e.last_success, detail)
        p = self.plan
        out["plan"] = SourceInfo(
            "unavailable" if p.plan is None else ("invalid" if p.errors else "fresh"),
            None,
            datetime.fromtimestamp(p.plan.mtime, UTC) if p.plan and p.plan.mtime else None,
            "; ".join(p.errors) if p.errors else str(p.path),
        )
        out["history"] = SourceInfo(
            "fresh" if self.history else "unavailable",
            None,
            datetime.fromisoformat(self.history_built) if self.history_built else None,
            f"{len(self.history)} past cruises",
        )
        return out

    def _ship_dict(self) -> dict:
        def r(v, n=4):
            return None if v is None else round(v, n)

        s = self.ship.state
        return {
            "time": iso(s.time),
            "lat": r(s.lat),
            "lon": r(s.lon),
            "sog_kn": r(s.sog_kn, 1),
            "sog_smoothed_kn": r(s.sog_smoothed_kn, 1),
            "cog_deg": r(s.cog_deg, 0),
            "status": s.status,
        }

    def _notes(self, log: CruiseLog, durations: DurationModel, tows: TowSpeedModel) -> list[str]:
        notes = list(self.notes_static)
        for f in self.ship.state.flagged[-5:]:
            notes.append(f"position fix at {iso(f.fix.time)} ignored: {f.reason}")
        if log.unmapped:
            notes.append(
                "event log instruments not in the mapping table: " + ", ".join(sorted(log.unmapped))
            )
        for a in log.activities:
            if a.status == "unpaired" and a.blocking:
                notes.append(f"{a.activity} at {a.station} {iso(a.start)}: {a.note}")
        for x in durations.excluded:
            if x.cruise == self.cfg.cruise:
                notes.append(f"{x.activity} {iso(x.start)}: duration not used ({x.reason})")
        for x in tows.excluded:
            if x.cruise == self.cfg.cruise:
                notes.append(f"{x.activity} tow {iso(x.start)}: speed not used ({x.reason})")
        return notes

    def _model_summary(
        self, plan, durations: DurationModel, transit: TransitModel, tows: TowSpeedModel
    ) -> dict:
        acts = sorted({r.activity for r in plan.rows if r.blocking}) if plan else []
        planned = {r.activity: r.duration_min for r in plan.rows if r.duration_min} if plan else {}
        return {
            "min_samples": self.cfg.thresholds.min_samples,
            "vessel": self.cfg.current_vessel,
            "activities": [durations.estimate(a, planned.get(a)).summary() for a in acts],
            "approach": durations.approach().summary(),
            "overhead": durations.overhead().summary(),
            "transit": {
                "legs": len(transit.speeds),
                "legs_current_cruise": transit.n_current,
                "median_kn": round(transit.median_kn, 2),
                "basis": "history" if transit.has_history else "plan-based",
                "legs_with_tow_left_out": transit.n_tow_legs,
                "half_life_y": self.cfg.model.recency_half_life_y,
                "n_eff_past": round(transit.n_eff_past, 1),
                "current_share": round(transit.current_share, 2),
            },
            "tow_speed": {
                **tows.summary(),
                "half_life_y": self.cfg.model.recency_half_life_y,
            },
        }

    def check_plan(self, now: datetime | None = None) -> bool:
        """Re-predict at once if the events list changed. The ship and event log are not polled."""
        with self._mx:
            if not self.plan.check():
                return False
            self.predict(now or datetime.now(UTC))
            return True

    def _report(self) -> None:
        n = len([e for e in self.schedule["events"] if e["state"] != "done"])
        self.say(f"{self.schedule['generated_at']}: schedule with {n} upcoming events")

    def loop(self) -> None:  # pragma: no cover - long-running
        self.say(f"aibol run: writing {Path(self.cfg.paths.out) / 'schedule.json'}")
        run = self.cfg.run
        while True:
            try:
                if self.step():
                    self._report()
            except Exception as e:  # keep running; the page shows the schedule age
                self.say(f"prediction failed: {e!r}")
            # Between full polls, watch only the events list so edits show up within seconds.
            deadline = time.monotonic() + run.poll_s
            while (left := deadline - time.monotonic()) > 0:
                time.sleep(min(run.plan_check_s, left))
                try:
                    if self.check_plan():
                        self._report()
                except Exception as e:
                    self.say(f"prediction failed: {e!r}")
