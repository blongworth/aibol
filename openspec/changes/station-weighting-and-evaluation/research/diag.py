"""Variance components and leg-to-leg correlation of transit speed and activity durations."""

import math
import statistics as st

from common import cruise_starts, legs_by_cruise, load

cfg, stations, names, cache, history = load()
r = cfg.thresholds.station_radius_nm
starts = cruise_starts(history)
legs = legs_by_cruise(history, stations, r)


def icc(groups):
    """One-way random-effects variance components on lists of values per group."""
    groups = [g for g in groups if len(g) >= 3]
    n = sum(len(g) for g in groups)
    k = len(groups)
    grand = sum(sum(g) for g in groups) / n
    ssb = sum(len(g) * (st.mean(g) - grand) ** 2 for g in groups)
    ssw = sum(sum((x - st.mean(g)) ** 2 for x in g) for g in groups)
    msb, msw = ssb / (k - 1), ssw / (n - k)
    n0 = (n - sum(len(g) ** 2 for g in groups) / n) / (k - 1)
    var_b = max(0.0, (msb - msw) / n0)
    return var_b, msw, var_b / (var_b + msw), k, n


def lag1(groups):
    """Lag-1 correlation of within-group deviations, pooled over groups."""
    xs, ys = [], []
    for g in groups:
        m = st.mean(g)
        d = [x - m for x in g]
        xs += d[:-1]
        ys += d[1:]
    return st.correlation(xs, ys), len(xs)


print("TRANSIT: log speed, legs 0.5-20 kn, no tows")
by = {}
for c, ls in legs.items():
    v = [math.log(lg.speed_kn) for lg in ls if not lg.during_tow and 0.5 <= lg.speed_kn <= 20]
    if v:
        by[c] = v
vb, vw, rho, k, n = icc(by.values())
print(f"  cruises {k}, legs {n}: sd between {math.sqrt(vb):.3f}, within {math.sqrt(vw):.3f}, ICC {rho:.2f}")
l1, m = lag1([v for v in by.values() if len(v) >= 3])
print(f"  lag-1 corr of within-cruise residuals: {l1:.2f} (pairs {m})")

# leg length effect: short legs slower?
allv = [(math.log(lg.distance_nm), math.log(lg.speed_kn)) for ls in legs.values() for lg in ls
        if not lg.during_tow and 0.5 <= lg.speed_kn <= 20]
print(f"  corr(log distance, log speed): {st.correlation(*zip(*allv)):.2f}")

print("\n  per cruise (start, n legs, median kn):")
for c in sorted(by, key=lambda c: starts.get(c)):
    print(f"   {c:8s} {starts[c]:%Y-%m} {len(by[c]):3d} {math.exp(st.median(by[c])):5.2f}")

print("\nDURATIONS: log minutes minus activity-type mean (complete, blocking, non-tow, 0-600 min)")
acts = {}
for c, log in history.items():
    for a in log.activities:
        if a.tow or not a.blocking or a.status != "complete" or not a.duration_min:
            continue
        if 0 < a.duration_min <= 600:
            acts.setdefault(a.activity, []).append((c, a.start, math.log(a.duration_min)))
for name, rows in sorted(acts.items(), key=lambda kv: -len(kv[1]))[:5]:
    mu = st.mean(x for _, _, x in rows)
    g = {}
    for c, t, x in sorted(rows, key=lambda r: r[1]):
        g.setdefault(c, []).append(x - mu)
    vb, vw, rho, k, n = icc(g.values())
    l1, m = lag1([v for v in g.values() if len(v) >= 3])
    print(f"  {name:28s} n {n:4d} cruises {k:2d}: sd between {math.sqrt(vb):.3f} within {math.sqrt(vw):.3f} ICC {rho:.2f} lag1 {l1:.2f}")
