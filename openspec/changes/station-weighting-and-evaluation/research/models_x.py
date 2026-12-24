"""Research models (scratch only): station-aware durations, leg-aware transit, cruise effect."""

import math
import random

from aibol.model.durations import DurationModel, Estimate
from aibol.model.transit import LegDraw, TransitModel, transit_minutes
from aibol.model.durations import weighted_quantile


class StationDurations(DurationModel):
    """Same distributions, but samples from the same station weigh `k` times more."""

    by_station = True

    def __init__(self, *a, k=5.0, **kw):
        self.k = k
        self.sample_station: dict[str, list[str | None]] = {}
        super().__init__(*a, **kw)

    def _add_activity(self, a, current):
        n = len(self.samples.get(a.activity, []))
        super()._add_activity(a, current)
        if len(self.samples.get(a.activity, [])) > n:
            self.sample_station.setdefault(a.activity, []).append(a.station)

    def estimate(self, activity, planned_min=None, station=None):
        e = super().estimate(activity, planned_min)
        sts = self.sample_station.get(activity)
        if station is None or e.basis != "history" or not sts or len(sts) != len(e.samples):
            return e
        w = [wt * (self.k if s == station else 1.0) for wt, s in zip(e.weights, sts, strict=True)]
        return Estimate(
            e.activity, e.basis, e.samples, w, n=e.n, n_current=e.n_current, n_logged=e.n_logged,
            n_inferred=e.n_inferred, planned_min=e.planned_min,
            median_history_only=e.median_history_only,
        )


class LegTransit(TransitModel):
    """Legs between the same two stations weigh `k` times more; optional length kernel."""

    by_leg = True

    def __init__(self, history, current, *a, k=5.0, h=None, cruise_sd=0.0, **kw):
        super().__init__(history, current, *a, **kw)
        self.k, self.h, self.cruise_sd = k, h, cruise_sd
        hist = [lg for lg in history if not lg.during_tow]
        cur = [lg for lg in current if not lg.during_tow]
        mx = kw.get("max_speed_kn", a[4] if len(a) > 4 else 20.0)
        legs = [lg for lg in hist + cur if 0.5 <= lg.speed_kn <= mx]
        assert len(legs) == len(self.speeds)
        self.keys = [(lg.from_station, lg.to_station) for lg in legs]
        self.logd = [math.log(max(lg.distance_nm, 0.1)) for lg in legs]
        self._cache = {}

    def start_run(self, rng):
        if self.cruise_sd <= 0:
            return self._run
        f = math.exp(rng.gauss(0.0, self.cruise_sd))
        model = self

        class Run:
            def leg(self, rng, distance_nm, current_sog_kn=None, active=False, **kw):
                return model.leg(rng, distance_nm, current_sog_kn, active, factor=f, **kw)

        return Run()

    def _weights(self, distance_nm, from_station, to_station):
        key = (from_station, to_station, round(distance_nm, 1) if self.h else None)
        w = self._cache.get(key)
        if w is None:
            w = list(self.weights)
            if self.k != 1.0 and from_station is not None:
                w = [x * (self.k if kk == (from_station, to_station) else 1.0)
                     for x, kk in zip(w, self.keys, strict=True)]
            if self.h:
                ld = math.log(max(distance_nm, 0.1))
                w = [x * math.exp(-((d - ld) ** 2) / (2 * self.h**2)) + 1e-12
                     for x, d in zip(w, self.logd, strict=True)]
            med = weighted_quantile(self.speeds, w, 0.5)
            w = (w, med)
            self._cache[key] = w
        return w

    def leg(self, rng, distance_nm, current_sog_kn=None, active=False,
            from_station=None, to_station=None, factor=1.0):
        if distance_nm <= 0 or not self.has_history:
            return super().leg(rng, distance_nm, current_sog_kn, active)
        w, med = self._weights(distance_nm, from_station, to_station)
        moving = current_sog_kn is not None and current_sog_kn >= self.transit_floor_kn
        speed = rng.choices(self.speeds, w)[0]
        if active and moving:
            speed *= current_sog_kn / med
        else:
            speed *= factor
        return LegDraw(transit_minutes(distance_nm, speed), "history", "")


# --- learned cruise effects (normal-normal shrinkage on the log scale) ----------------

def var_components(groups):
    """(between sd^2, within sd^2) from lists of log values per cruise (one-way REML-ish)."""
    groups = [g for g in groups if len(g) >= 3]
    n = sum(len(g) for g in groups)
    k = len(groups)
    if k < 3:
        return 0.0, 1.0
    gm = sum(sum(g) for g in groups) / n
    means = [sum(g) / len(g) for g in groups]
    ssb = sum(len(g) * (m - gm) ** 2 for g, m in zip(groups, means))
    ssw = sum(sum((x - m) ** 2 for x in g) for g, m in zip(groups, means))
    msb, msw = ssb / (k - 1), ssw / (n - k)
    n0 = (n - sum(len(g) ** 2 for g in groups) / n) / (k - 1)
    return max(0.0, (msb - msw) / n0), msw


def posterior(resids, vb, vw):
    """Posterior mean and sd of the cruise effect given this cruise's residuals."""
    n = len(resids)
    if n == 0 or vb == 0:
        return 0.0, math.sqrt(vb)
    prec = 1 / vb + n / vw
    return (sum(resids) / vw) / prec, math.sqrt(1 / prec)


class HierTransit(LegTransit):
    """Past legs give the shape; this cruise's legs move a per-run speed factor."""

    def __init__(self, history, current, *a, scale_b=1.0, **kw):
        kw.setdefault("k", 1.0)
        # current legs enter only through the cruise effect, not as samples
        super().__init__(history, [], *a, **kw)
        legs = [lg for lg in history if not lg.during_tow and 0.5 <= lg.speed_kn <= 20]
        g = {}
        for lg in legs:
            g.setdefault(lg.cruise, []).append(math.log(lg.speed_kn))
        vb, vw = var_components(g.values())
        vb *= scale_b
        tot = sum(self.weights)
        mu = sum(w * math.log(s) for w, s in zip(self.weights, self.speeds)) / tot
        cur = [math.log(lg.speed_kn) - mu for lg in current
               if not lg.during_tow and 0.5 <= lg.speed_kn <= 20]
        self.b_mean, self.b_sd = posterior(cur, vb, vw)
        self.n_current = len(cur)

    def start_run(self, rng):
        f = math.exp(rng.gauss(self.b_mean, self.b_sd))
        model = self

        class Run:
            def leg(self, rng, distance_nm, current_sog_kn=None, active=False, **kw):
                return model.leg(rng, distance_nm, current_sog_kn, active, factor=f, **kw)

        return Run()


class HierDurations(StationDurations):
    """Past samples give each activity's shape; this cruise's activities move a factor."""

    def __init__(self, history, current, min_samples, current_weight, *a, scale_b=1.0, k=1.0, **kw):
        super().__init__(history, [], min_samples, 1.0, *a, k=k, **kw)
        logs = {}
        for name, ss in self.samples.items():
            if name in ("station overhead", "station approach"):
                continue
            logs[name] = [math.log(s.minutes) for s in ss if s.minutes > 0]
        mu = {n: sum(v) / len(v) for n, v in logs.items() if len(v) >= min_samples}
        g = {}
        for name, ss in self.samples.items():
            if name in mu:
                for s in ss:
                    if s.minutes > 0:
                        g.setdefault(s.cruise, []).append(math.log(s.minutes) - mu[name])
        vb, vw = var_components(g.values())
        vb *= scale_b
        cur = [math.log(a.duration_min) - mu[a.activity] for a in current
               if a.activity in mu and not a.tow and a.blocking and a.status == "complete"
               and a.duration_min and 0 < a.duration_min <= self.max_duration_min]
        self.b_mean, self.b_sd = posterior(cur, vb, vw)

    def start_run(self, rng):
        f = math.exp(rng.gauss(self.b_mean, self.b_sd))

        class Run:
            def draw(self, est, rng):
                return est.draw(rng) * f

            def draw_remaining(self, est, rng, elapsed_min):
                if est.basis != "history":
                    return max(0.0, est.draw(rng) - elapsed_min)
                longer = [(s * f, w) for s, w in zip(est.samples, est.weights) if s * f > elapsed_min]
                if not longer:
                    return 0.0
                x = rng.random() * sum(w for _, w in longer)
                for s, w in longer:
                    x -= w
                    if x <= 0:
                        return s - elapsed_min
                return longer[-1][0] - elapsed_min

        return Run()
