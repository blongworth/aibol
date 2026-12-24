"""Do durations cluster by station, and leg times by leg (from -> to) / length?"""

import math
import statistics as st

from common import legs_by_cruise, load
from diag_util import icc

cfg, stations, names, cache, history = load()
r = cfg.thresholds.station_radius_nm

print("DURATIONS by station (log minutes)")
for name in ("CTD", "Bongo Net", "Isaacs-Kidd Midwater Trawl"):
    g, gc = {}, {}
    for c, log in history.items():
        for a in log.activities:
            if a.activity != name or a.tow or not a.blocking or a.status != "complete":
                continue
            if a.duration_min and 0 < a.duration_min <= 600 and a.station:
                g.setdefault(a.station, []).append(math.log(a.duration_min))
                gc.setdefault((a.station, c), []).append(math.log(a.duration_min))
    vb, vw, rho, k, n = icc(g.values())
    print(f"  {name:28s} stations {k:3d} n {n:4d}: sd between {math.sqrt(vb):.3f} within {math.sqrt(vw):.3f} ICC {rho:.2f}")
    if name == "CTD":
        top = sorted(g.items(), key=lambda kv: -len(kv[1]))[:14]
        print("   ", ", ".join(f"{s} {math.exp(st.median(v)):.0f}m(n{len(v)})" for s, v in top))

print("\nTRANSIT")
legs = legs_by_cruise(history, stations, r)
rows = [lg for ls in legs.values() for lg in ls if not lg.during_tow and 0.5 <= lg.speed_kn <= 20]
g = {}
for lg in rows:
    g.setdefault((lg.from_station, lg.to_station), []).append(math.log(lg.speed_kn))
vb, vw, rho, k, n = icc(g.values())
print(f"  by leg (from,to): legs-types {k} n {n}: sd between {math.sqrt(vb):.3f} within {math.sqrt(vw):.3f} ICC {rho:.2f}")
for lo, hi in ((2, 5), (5, 10), (10, 20), (20, 400)):
    v = [lg.speed_kn for lg in rows if lo <= lg.distance_nm < hi]
    q = st.quantiles(v, n=10)
    print(f"  {lo:3d}-{hi:3d} nm: n {len(v):3d}  P10 {q[0]:5.2f}  P50 {st.median(v):5.2f}  P90 {q[-1]:5.2f} kn")
# where does the slow tail come from: minutes lost vs 10 kn
slow = [lg for lg in rows if lg.speed_kn < 4]
print(f"  legs < 4 kn: {len(slow)} of {len(rows)}; median distance {st.median(l.distance_nm for l in slow):.1f} nm, median minutes {st.median(l.minutes for l in slow):.0f}")
