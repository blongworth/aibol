"""Command-line entry point: `aibol <command>`."""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
from pathlib import Path

from aibol.config import Config, load_config


def cmd_build_history(cfg: Config, args: argparse.Namespace) -> int:
    from aibol.sources.nes_api import HistoryCache, NesApi, history_cruises

    api = NesApi(cfg.sources.nes_api_url)
    cruises = history_cruises(
        api, cfg.model.history_cruise_types, args.cruise or cfg.model.history_cruises
    )
    print(f"Building history cache in {cfg.paths.history} from {len(cruises)} cruises")
    meta = HistoryCache(cfg.paths.history).build(api, cruises)
    print(f"Rows: {meta['rows']}")
    for problem in meta["problems"]:
        print(f"  problem: {problem}")
    return 1 if meta["problems"] and not any(meta["rows"].values()) else 0


def _stations_and_names(cfg: Config):
    from aibol.events.normalize import Normalizer
    from aibol.sources.stations import StationTable

    return StationTable.load(cfg.paths.history), Normalizer.from_yaml(cfg.paths.instruments)


def cmd_check_plan(cfg: Config, args: argparse.Namespace) -> int:
    from aibol.events.visits import process_cruise
    from aibol.plan.load import apply_status, load_plan
    from aibol.plan.models import PlanError
    from aibol.sources.elog import make_event_source

    stations, names = _stations_and_names(cfg)
    path = args.plan or cfg.paths.plan
    try:
        plan = load_plan(
            path, stations, names, cfg.thresholds.coord_conflict_nm, cfg.display.timezone
        )
    except PlanError as e:
        print(f"{path}: {len(e.errors)} problem(s)")
        for err in e.errors:
            print(f"  {err}")
        return 1
    note = "statuses from the status column only (no event log configured)"
    src = make_event_source(cfg.sources, cfg.cruise)
    if src is not None:
        src.poll()
        if src.error:
            note = f"event log not read: {src.error}"
        else:
            log = process_cruise(
                src.events, names, stations, None, cfg.thresholds.station_radius_nm
            )
            apply_status(plan, log, cfg.thresholds.station_radius_nm)
            note = f"statuses matched against {len(src.events)} logged events"
    print(f"{path}: {len(plan.rows)} rows in {len(plan.visits)} station visits; {note}")
    print(f"{'row':>4}  {'station':<10} {'event':<28} {'duration':>9}  state")
    for r in plan.rows:
        event = r.activity if r.mapped else f"{r.event} (unmapped)"
        dur = f"{r.duration_min:g} min" if r.duration_min else ""
        print(f"{r.row:>4}  {r.station:<10} {event:<28} {dur:>9}  {r.state}")
        if r.cruise:
            print(f"{'':>6}{cruise_line(r, cfg)}")
        if r.tow:
            line, warning = tow_line(r, cfg)
            print(f"{'':>6}{line}")
            if warning:
                plan.warnings.append(warning)
    for w in plan.warnings:
        print(f"  warning: {w}")
    return 0


def cmd_elog_probe(cfg: Config, args: argparse.Namespace) -> int:
    """Read the configured event log once and show what came back. Writes nothing."""
    from aibol.sources.elog import PsiElogSource, make_event_source

    src = make_event_source(cfg.sources, cfg.cruise)
    if src is None:
        print("no event log configured: add [sources.elog] to the settings")
        return 1
    if isinstance(src, PsiElogSource):
        print(f"URL: {src.request_url}")
        src.poll(force=True)
        print(f"format: {src.detected_format or 'none'}")
        print(f"entries listed: {src.entries}")
    else:
        print(f"source: {getattr(src, 'url', None) or getattr(src, 'path', '')}")
        src.poll()
    print(f"events read: {len(src.events)}")
    if src.events:
        print(f"  first: {_event_line(src.events[0])}")
        print(f"  last:  {_event_line(src.events[-1])}")
    if isinstance(src, PsiElogSource) and src.attributes:
        print(f"attributes: {', '.join(src.attributes)}")
        unused = [a for a in src.attributes if a not in src.used_attributes]
        print(f"not used by the field map: {', '.join(unused) or 'none'}")
    if src.error:
        print(f"error: {src.error}")
    for problem in getattr(src, "problems", []):
        print(f"  problem: {problem}")
    return 0 if src.events else 1


def _event_line(e) -> str:
    where = f" at {e.station}" if e.station else ""
    cast = f" cast {e.cast}" if e.cast else ""
    return f"{e.time:%Y-%m-%dT%H:%M:%SZ} {e.instrument} {e.action}{where}{cast}"


def cruise_line(r, cfg: Config) -> str:
    """A Depart or Arrive row as the cruise's planned start or end."""
    from zoneinfo import ZoneInfo

    what = "cruise start: depart" if r.cruise == "start" else "cruise end: arrive"
    where = "from" if r.cruise == "start" else "at"
    if r.expected_start is None:
        return f"{what} {where} {r.station}, no planned time"
    local = r.expected_start.astimezone(ZoneInfo(cfg.display.timezone))
    return f"{what} {where} {r.station}, planned {local:%Y-%m-%d %H:%M} ({cfg.display.timezone})"


def tow_line(r, cfg: Config) -> tuple[str, str | None]:
    """A tow row as start → end with distance and end conditions, and a speed warning."""
    from zoneinfo import ZoneInfo

    from aibol.geo import distance_nm

    th = cfg.thresholds
    ends, warning, parts = [], None, []
    if r.end_station:
        d = distance_nm(r.lat, r.lon, r.end_lat, r.end_lon)
        parts.append(f"tow {r.station} → {r.end_station}, {d:.1f} nm")
        ends.append(r.end_station)
    else:
        parts.append(f"tow at {r.station} (no end station: ends where it started)")
    if r.end_time:
        local = r.end_time.astimezone(ZoneInfo(cfg.display.timezone))
        ends.append(f"{local:%Y-%m-%d %H:%M}")
    if r.duration_min:
        ends.append(f"after {r.duration_min:g} min")
    if not ends:
        parts.append("no end condition: no estimate")
    elif len(ends) == 1:
        parts.append(f"ends at {ends[0]}" if not ends[0].startswith("after") else f"ends {ends[0]}")
    else:
        parts.append("ends at " + " or ".join(ends) + ", whichever comes first")
    if r.end_station and r.duration_min:
        speed = d / (r.duration_min / 60)
        parts.append(f"planned speed {speed:.1f} kn")
        if not th.tow_speed_min_kn <= speed <= th.tow_speed_max_kn:
            warning = (
                f"row {r.row}: planned tow speed {speed:.1f} kn ({d:.1f} nm in "
                f"{r.duration_min:g} min) is outside the plausible "
                f"{th.tow_speed_min_kn:g}-{th.tow_speed_max_kn:g} kn"
            )
    return "; ".join(parts), warning


def _urls(cfg: Config, edits: str) -> None:
    host = "localhost" if cfg.run.host in ("0.0.0.0", "") else cfg.run.host
    print(f"Serving the schedule at http://{host}:{cfg.run.port}/ ({edits})")
    print(f"  wall screen:   http://{host}:{cfg.run.port}/#display")
    print(f"  full schedule: http://{host}:{cfg.run.port}/#schedule")
    print(f"  edit events:   http://{host}:{cfg.run.port}/#edit")


def model_lines(model: dict) -> list[str]:
    """Each distribution's basis, samples and recency weighting, for `run --once`."""
    if not model:
        return []

    def detail(d: dict) -> str:
        n = f"{d.get('basis')}, n {d.get('n', d.get('legs'))}"
        if d.get("half_life_y") is None:
            return n
        return (
            f"{n}, half-life {d['half_life_y']:g} y, eff. past {d.get('n_eff_past', 0):g}, "
            f"current {d.get('current_share', 0):.0%}"
        )

    out = [f"model: vessel {model.get('vessel') or 'unknown'}"]
    if "station_weight" in model:
        out.append(
            f"  same station x{model['station_weight']:g} (durations), "
            f"same leg x{model['leg_weight']:g} (transit)"
        )
    t = model.get("transit")
    if t:
        out.append(f"  transit {t['median_kn']} kn ({detail(t)})")
    if model.get("tow_speed"):
        out.append(f"  tow speed ({detail(model['tow_speed'])})")
    for d in [model.get("approach"), model.get("overhead"), *model.get("activities", [])]:
        if d:
            out.append(f"  {d['activity']} ({detail(d)})")
    return out


def cmd_run(cfg: Config, args: argparse.Namespace) -> int:
    import threading

    from aibol.predict.runner import Runner
    from aibol.web.editor import EditApi
    from aibol.web.lock import EditLock
    from aibol.web.serve import make_server

    runner = Runner(cfg)
    if args.once:
        runner.step()
        sched = runner.schedule
        upcoming = [e for e in sched["events"] if e["state"] in ("pending", "in_progress")]
        print(f"wrote {cfg.paths.out}/schedule.json: {len(upcoming)} upcoming events")
        for k, v in sched["sources"].items():
            print(f"  {k}: {v['status']}" + (f" ({v['detail']})" if v["detail"] else ""))
        for line in model_lines(sched.get("model") or {}):
            print(f"  {line}")
        return 0
    api = EditApi(
        runner.store,
        EditLock(cfg.run.lock_timeout_s),
        runner.predict_draft,
        runner.check_plan,
        cfg.run.allow_edits,
        (cfg.model.manual_full_h, cfg.model.manual_zero_h),
    )
    srv = make_server(cfg.run.host, cfg.run.port, cfg.paths.out, api)
    threading.Thread(target=srv.serve_forever, name="web", daemon=True).start()
    _urls(cfg, f"editing {cfg.paths.plan}" if cfg.run.allow_edits else "editing turned off")
    try:
        runner.loop()
    except KeyboardInterrupt:
        pass
    finally:
        srv.shutdown()
    return 0


def cmd_accuracy(cfg: Config, args: argparse.Namespace) -> int:
    import polars as pl

    from aibol.predict.record import accuracy, format_report
    from aibol.predict.runner import Runner

    path = cfg.paths.out / "predictions.parquet"
    if not path.exists():
        print(f"no saved predictions at {path}; run `aibol run` first")
        return 1
    runner = Runner(cfg, history={})
    runner.poll(datetime.now(UTC))
    runner.predict(datetime.now(UTC))  # marks rows done with their actual start times
    plan = runner.plan.plan
    actual = {r.id: r.actual_start for r in plan.rows if r.actual_start} if plan else {}
    report = accuracy(pl.read_parquet(path), actual)
    print(format_report(report, f"Predicted vs actual start times ({len(actual)} events done)"))
    return 0


def cmd_serve(cfg: Config, args: argparse.Namespace) -> int:
    """A read-only mirror of out/schedule.json (`aibol run` serves the page itself)."""
    from aibol.web.serve import make_server

    srv = make_server(cfg.run.host, cfg.run.port, cfg.paths.out)
    _urls(cfg, "read-only: no editing; `aibol run` serves the editable page")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


def cmd_evaluate(cfg: Config, args: argparse.Namespace) -> int:
    import os

    from aibol.predict.evaluate import (
        BASE,
        apply_overrides,
        evaluate,
        full_report,
        load_data,
        parse_variant,
        write,
    )

    try:
        variants = {BASE: cfg}
        for spec in args.variant:
            name, overrides = parse_variant(spec)
            if name in variants:
                raise ValueError(f"variant {name} given twice (base is always included)")
            variants[name] = apply_overrides(cfg, overrides)
        since = None
        if args.holdout_since:
            since = datetime.fromisoformat(args.holdout_since)
            since = since if since.tzinfo else since.replace(tzinfo=UTC)
    except ValueError as e:
        print(f"error: {e}")
        return 2
    data = load_data(cfg)
    cruises = [c.lower() for c in args.cruise] or sorted(data.events)
    missing = [c for c in cruises if c not in data.events]
    if missing:
        print(f"not in the history cache: {', '.join(missing)}")
        return 1
    jobs = args.jobs or os.cpu_count() or 1
    results = evaluate(variants, data, cruises, args.every_h, args.runs, jobs)
    print(full_report(results, data.history, since))
    if args.out:
        for p in write(results, Path(args.out)):
            print(f"wrote {p}")
    return 0


def cmd_model_diagnostics(cfg: Config, args: argparse.Namespace) -> int:
    from aibol.history import load_history
    from aibol.model.diagnostics import diagnose, format_rows
    from aibol.sources.nes_api import HistoryCache

    stations, names = _stations_and_names(cfg)
    th = cfg.thresholds
    history = load_history(HistoryCache(cfg.paths.history), names, stations, th.station_radius_nm)
    rows = diagnose(
        history, stations, th.station_radius_nm, th.max_speed_kn, cfg.model.max_duration_min
    )
    print(f"{len(history)} past cruises in the history cache\n")
    print(format_rows(rows))
    return 0


def cmd_backtest(cfg: Config, args: argparse.Namespace) -> int:
    import polars as pl

    from aibol.history import events_from_frame, load_history, track_from_frame
    from aibol.predict.backtest import backtest_cruise, report
    from aibol.predict.record import format_report
    from aibol.sources.nes_api import HistoryCache

    stations, names = _stations_and_names(cfg)
    cache = HistoryCache(cfg.paths.history)
    history = load_history(cache, names, stations, cfg.thresholds.station_radius_nm)
    events, track = cache.load("events"), cache.load("track")
    status = 0
    for cruise in args.cruise:
        cruise = cruise.lower()
        ev = events.filter(pl.col("cruise") == cruise)
        if ev.is_empty():
            print(f"{cruise}: not in the history cache")
            status = 1
            continue
        outcomes = backtest_cruise(
            cruise,
            events_from_frame(ev),
            track_from_frame(track.filter(pl.col("cruise") == cruise)),
            history,
            stations,
            names,
            cfg,
            args.every_h,
            args.runs,
        )
        title = f"{cruise}: predicted vs actual activity starts, every {args.every_h:g} h"
        print(format_report(report(outcomes), title))
        tows = [o for o in outcomes if (rule := names.rules.get(o.activity)) and rule.tow]
        if tows:
            kinds = ", ".join(sorted({o.activity for o in tows}))
            print()
            print(format_report(report(tows), f"{cruise}: tows only ({kinds})"))
        print()
    return status


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="aibol", description=__doc__)
    parser.add_argument(
        "-C",
        "--cruise-dir",
        type=Path,
        default=None,
        metavar="DIR",
        help="run in this cruise folder: its aibol.toml is required, and relative paths in "
        "it (events list, outputs, event log) resolve there",
    )
    parser.add_argument(
        "-c",
        "--config",
        type=Path,
        default=None,
        help="settings file (default: ./aibol.toml if present)",
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="command")

    p = sub.add_parser(
        "check-plan", help="validate the upcoming events list and show each row's status"
    )
    p.add_argument("plan", nargs="?", type=Path, help="events list CSV (default: paths.plan)")
    p.set_defaults(func=cmd_check_plan)

    p = sub.add_parser(
        "elog-probe",
        help="read the event log once and show the URL, format, events and any problems "
        "(for setting up a ship's ELOG; writes nothing)",
    )
    p.set_defaults(func=cmd_elog_probe)

    p = sub.add_parser(
        "build-history", help="download past cruise event logs and tracks into the local cache"
    )
    p.add_argument(
        "--cruise", action="append", help="cruise id to include (repeatable; default: from config)"
    )
    p.set_defaults(func=cmd_build_history)

    p = sub.add_parser(
        "run",
        help="poll the data sources, keep the predicted schedule up to date, and serve the "
        "schedule web page and its edit view",
    )
    p.add_argument("--once", action="store_true", help="make one schedule and exit")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser(
        "serve", help="serve a read-only copy of the schedule page (from out/schedule.json)"
    )
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser(
        "backtest", help="replay a past cruise and report prediction error and interval coverage"
    )
    p.add_argument("cruise", nargs="+", help="cruise id(s) in the history cache, e.g. en727")
    p.add_argument("--every-h", type=float, default=2.0, help="hours between replayed predictions")
    p.add_argument("--runs", type=int, default=500, help="simulated runs per prediction")
    p.set_defaults(func=cmd_backtest)

    p = sub.add_parser(
        "evaluate",
        help="replay history cruises and score model variants (CRPS, PIT, coverage)",
    )
    p.add_argument("cruise", nargs="*", help="cruise id(s) to replay; default: every cached cruise")
    p.add_argument(
        "--variant",
        action="append",
        default=[],
        metavar="NAME=SETTING=VALUE,...",
        help="a variant to compare with the base settings, e.g. "
        "station=model.station_weight=20,model.leg_weight=20 (repeatable)",
    )
    p.add_argument("--every-h", type=float, default=4.0, help="hours between replayed predictions")
    p.add_argument("--runs", type=int, default=200, help="simulated runs per prediction")
    p.add_argument(
        "--holdout-since",
        metavar="DATE",
        help="report cruises starting before DATE (tuning) and from DATE (held out) apart",
    )
    p.add_argument("--jobs", type=int, default=0, help="parallel replays (default: all cores)")
    p.add_argument("--out", help="write one parquet file of scored predictions per variant here")
    p.set_defaults(func=cmd_evaluate)

    p = sub.add_parser(
        "model-diagnostics",
        help="how transit speed and durations vary between cruises, stations and legs",
    )
    p.set_defaults(func=cmd_model_diagnostics)

    p = sub.add_parser("accuracy", help="compare saved predictions with what actually happened")
    p.set_defaults(func=cmd_accuracy)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.cruise_dir is not None:
        enter_cruise_dir(parser, args)
    cfg = load_config(args.config)
    return args.func(cfg, args) or 0


def enter_cruise_dir(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """Change into the cruise folder, as `git -C` does. Paths given on the command line
    (a plan to check, a settings file) are read from there too."""
    import os

    d = args.cruise_dir
    if not d.is_dir():
        parser.error(f"-C {d}: no such cruise folder")
    if not (d / "aibol.toml").is_file():
        parser.error(f"-C {d}: the cruise folder has no aibol.toml")
    os.chdir(d)
    if args.config is None:
        args.config = Path("aibol.toml")
