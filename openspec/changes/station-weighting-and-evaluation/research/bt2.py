"""Research backtest: production replay loop, swappable models, full-distribution scores.

usage: bt2.py VARIANT OUT.parquet   (see VARIANTS)
"""

import copy
import multiprocessing as mp
import sys
from datetime import timedelta

import polars as pl

from common import load
from aibol.events.track import Track
from aibol.events.visits import current_status, process_cruise, transit_legs
from aibol.history import events_from_frame, track_from_frame
from aibol.model.factory import ModelInputs, Models, build_models
from aibol.model.recency import cruise_starts, recency_weights
from aibol.model.tows import TowSpeedModel
from aibol.plan.load import apply_status
from aibol.predict import simulate as prod_sim
from aibol.predict.backtest import _sog, plan_from_log
from aibol.predict.simulate import StartState
import sim_ctx
from models_x import HierDurations, HierTransit, LegTransit, StationDurations

import os
EVERY_H, N_RUNS = 4.0, 200
STRETCH = float(os.environ.get('STRETCH', '1'))


def custom(dk=None, tk=None, h=None, csd=0.0, ht=False, hd=False, sb=1.0):
    def build(cfg, inp, now):
        th, m = cfg.thresholds, cfg.model
        dargs = (inp.hist_activities, inp.activities, th.min_samples, m.current_weight,
                 m.max_duration_min, inp.hist_visits, inp.visits)
        if hd:
            d = HierDurations(*dargs, k=dk or 1.0, scale_b=sb)
        elif dk is None:
            base = build_models(cfg, inp, now)
            d = base.durations
        else:
            d = StationDurations(*dargs, k=dk)
        w = recency_weights(inp.cruise_starts, now, m.recency_half_life_y)
        T = HierTransit if ht else LegTransit
        extra = dict(scale_b=sb) if ht else dict(cruise_sd=csd)
        t = T(inp.hist_legs, inp.legs, th.min_samples, m.current_transit_weight,
                       m.default_transit_kn, th.stopped_kn, th.max_speed_kn, w,
                       k=tk if tk is not None else 1.0, h=h, **extra)
        tows = TowSpeedModel.build(inp.hist_activities, inp.activities, th.min_samples,
                                   m.current_transit_weight, th.tow_speed_min_kn,
                                   th.tow_speed_max_kn, w)
        return Models(d, t, tows)
    return build


VARIANTS = {
    "prod": (build_models, prod_sim.simulate),
    "harness": (custom(), sim_ctx.simulate),  # must equal prod
    "dur_k5": (custom(dk=5), sim_ctx.simulate),
    "dur_k20": (custom(dk=20), sim_ctx.simulate),
    "leg_k5": (custom(tk=5), sim_ctx.simulate),
    "leg_k20": (custom(tk=20), sim_ctx.simulate),
    "len_h05": (custom(h=0.5), sim_ctx.simulate),
    "cruise_sd18": (custom(csd=0.18), sim_ctx.simulate),
    "both_k5": (custom(dk=5, tk=5), sim_ctx.simulate),
    "both_k20": (custom(dk=20, tk=20), sim_ctx.simulate),
    "hier_t": (custom(ht=True), sim_ctx.simulate),
    "hier_d": (custom(hd=True), sim_ctx.simulate),
    "hier_td": (custom(ht=True, hd=True), sim_ctx.simulate),
    "hier_td_k20": (custom(ht=True, hd=True, tk=20, dk=20), sim_ctx.simulate),
}


def crps(samples, y):
    xs = sorted(samples)
    n = len(xs)
    a = sum(abs(x - y) for x in xs) / n
    b = sum((2 * i - n + 1) * x for i, x in enumerate(xs)) / (n * n)
    return a - b


def q(xs, p):
    return xs[min(len(xs) - 1, max(0, round(p * (len(xs) - 1))))]


def run_cruise(args):
    variant, cruise = args
    build, simulate = VARIANTS[variant]
    cfg, stations, names, cache, history = G
    events, track = cache.load("events"), cache.load("track")
    ev = events_from_frame(events.filter(pl.col("cruise") == cruise))
    tr_all = track_from_frame(track.filter(pl.col("cruise") == cruise))
    th = cfg.thresholds
    r = th.station_radius_nm
    full = process_cruise(ev, names, stations, tr_all, r)
    plan_full = plan_from_log(full, stations, names)
    apply_status(plan_full, full, r)
    actual = {row.row: row.actual_start for row in plan_full.rows}
    others = {k: v for k, v in history.items() if k != cruise}
    starts = cruise_starts(others)
    ha = [a for lg in others.values() for a in lg.activities]
    hv = [v for lg in others.values() for v in lg.visits]
    hl = [x for lg in others.values() for x in transit_legs(lg.visits, stations, r, activities=lg.activities)]
    out = []
    if not full.visits:
        return out
    t = full.visits[0].arrival
    end = max(a.start for a in full.activities)
    while t < end:
        evs = [e for e in ev if e.time <= t]
        tr = Track([f for f in tr_all.fixes if f.time <= t])
        log = process_cruise(evs, names, stations, tr, r)
        plan = copy.deepcopy(plan_full)
        apply_status(plan, log, r)
        last = tr.fixes[-1] if tr.fixes else None
        cur = current_status(log, stations, last.lat if last else None, last.lon if last else None, r)
        m = build(cfg, ModelInputs(ha, hv, hl, starts, log.activities, log.visits,
                                   transit_legs(log.visits, stations, r, activities=log.activities)), t)
        start = StartState(t, cur.station, last.lat if last else None, last.lon if last else None,
                           _sog(tr, t, th.sog_window_min))
        for e in simulate(plan, start, m.durations, m.transit, r, N_RUNS, cfg.model.seed, tows=m.tows):
            if e.kind != "activity" or e.row.state != "pending":
                continue
            a = actual.get(e.row.row)
            if a is None or a <= t:
                continue
            y = (a - t).total_seconds() / 60
            xs = sorted(e.starts)
            if STRETCH != 1.0:
                m50 = q(xs, 0.5)
                xs = [m50 + STRETCH * (x - m50) for x in xs]
            p10, p50, p90 = q(xs, 0.1), q(xs, 0.5), q(xs, 0.9)
            out.append(dict(
                cruise=cruise, at=t, row=e.row.row, activity=e.row.activity, station=e.row.station,
                basis=e.start_basis, lead_h=y / 60, err=p50 - y,
                p10=p10, p50=p50, p90=p90, inside=p10 <= y <= p90,
                pit=(sum(x < y for x in xs) + 0.5 * sum(x == y for x in xs)) / len(xs),
                crps=crps(xs, y),
            ))
        t += timedelta(hours=EVERY_H)
    return out


def init():
    global G
    G = load()


if __name__ == "__main__":
    variant, outp = sys.argv[1], sys.argv[2]
    init()
    cruises = sorted(G[4])
    with mp.Pool(8, initializer=init) as pool:
        rows = [r for part in pool.map(run_cruise, [(variant, c) for c in cruises]) for r in part]
    df = pl.DataFrame(rows)
    df.write_parquet(outp)
    print(variant, df.height, "median|err|", round(df["err"].abs().median(), 1),
          "crps", round(df["crps"].mean(), 1),
          "cov", round(df.filter(pl.col("basis") == "history")["inside"].mean(), 3))
