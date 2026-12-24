# Design

## Context

The model layer now has Protocols and per-run samplers (`model/base.py`), and one factory (`model/factory.py`). The interfaces carry no location:
- `DurationModelLike.estimate(activity, planned_min)`;
- `TransitRun.leg(rng, distance_nm, current_sog_kn, active)`.

`Sample` (durations) records the cruise but not the station. `TransitModel` keeps only speeds and weights, not which stations each leg ran between.

`backtest_cruise()` replays a cruise and reduces each prediction to an `Outcome` (P50 error, inside or not). The individual runs are thrown away, so CRPS and PIT can't be computed from it.

The research harness behind the proposal's numbers (scratchpad, `bt2.py`, `models_x.py`, `sim_ctx.py`) showed what is needed. It reproduced `backtest_cruise` exactly, and it required a copied simulator only to pass station names.

## Goals / Non-Goals

**Goals:**
- Station context reaches the models without changing any prediction at default settings.
- One replay loop serves `backtest` and `evaluate`, so the evaluation tool cannot drift from what the backtest measures.
- `evaluate` reproduces the research numbers for the same variants:
  - base: median error 191.9 min, CRPS 309.8, coverage 0.673;
  - weights 20/20: median error 186.7, CRPS 307.0.

**Non-Goals:**
- **No default change.** Both weights stay 1. Turning them on is decided after a held-out run; see the proposal's assessment.
- **No calibration or cruise-effect model.** They are the next change, and will be evaluated with this tool.
- **No per-station approach or overhead.** `evaluate` makes it easy to test later.
- **No model variants that need new code.** `evaluate` compares setting overrides. A new model class is compared by adding a setting that selects it in the factory, the way the next change will.

## Decisions

### 1. Station context as optional keyword arguments

- `DurationModelLike.estimate(activity, planned_min=None, station=None)`.
- `TransitRun.leg(rng, distance_nm, current_sog_kn=None, active=False, from_station=None, to_station=None)`.

**What the simulator passes:**
- The visit's station to `estimate`.
- For each leg, the stations it runs between. The start is:
  - the previous visit's station;
  - or, after a tow with an end station, that end station;
  - or, for the first leg, `StartState.at_station`, which is `None` when the ship is in transit.
- The leg home runs from the last visit's station, or its tow's end station, to the port.

**Why this way:** keyword arguments with `None` defaults keep every existing caller and test stub working. The alternative, a context object, was rejected for the same reason as in the `model-interfaces` design: every model would carry an argument most ignore.

### 2. Weighting inside the existing classes

**Durations:**
- `Sample` gains `station: str | None`, filled from `Activity.station`.
- `estimate(..., station)` multiplies the weights of matching samples by `station_weight` and builds the `Estimate` from those. Basis and sample counts don't change.
- Approach and overhead samples come from visits. They also get the visit's station, but `approach()`/`overhead()` don't use it yet (non-goal).

**Transit:**
- `TransitModel` keeps `keys: list[tuple[str, str]]`, parallel to `speeds`, built with the same filters.
- `leg(..., from_station, to_station)` uses weights multiplied by `leg_weight` for matching keys, and that distribution's weighted median for the active-leg scaling. The result is cached per key.

**Identical output at weight 1:** when the weight is 1, or a station is `None`, the code takes the existing path: the same `rng.choices(self.speeds, self.weights)` and the same `median_kn`. The random stream is unchanged, so the golden test proves "no change" at the defaults.

**Alternative considered:** separate station-aware model classes selected in the factory. That would duplicate the sample filtering, and two weights don't justify a class split.

### 3. One replay loop: `replay()` in `predict/backtest.py`

The body of `backtest_cruise()` becomes a generator:

```python
def replay(cruise, events, track, history, stations, names, cfg, every_h, n_runs, build=build_models)
    -> Iterator[Scored]
```

`Scored` is a dataclass with these fields: `at`, `row`, `activity`, `station`, `basis`, `actual_min`, `starts` (the run times in minutes after `at`).

`backtest_cruise()` maps each `Scored` to the same `Outcome` as today.

`build` exists so tests and future research can inject a model builder without copying the loop.

The research harness's loop was a verbatim copy, and keeping two copies is what this change removes.

### 4. `predict/evaluate.py`

This module holds:
- **Pure scoring:**
  - `crps(samples, y)`: the sorted-sample form `mean|x−y| − Σ(2i−n+1)x₍ᵢ₎/n²`, exact for the empirical distribution;
  - `pit(samples, y)`: ties count half;
  - `quantile`: the same index rule as `simulate.summarize`.
- **`apply_overrides(cfg, overrides) -> Config`:**
  - dotted keys, restricted to `model.*` and `thresholds.*`;
  - values parsed as TOML scalars;
  - re-validated with pydantic, so unknown keys (the sections forbid extras) and invalid values fail before any replay.
- **`evaluate(cfg, history, …, variants, jobs)`:** runs `multiprocessing.Pool` over (variant, cruise) pairs. Each worker loads history once, in the pool initializer. Results are sorted by (cruise, at, row), so every variant has the same rows in the same order, and the code asserts the keys match before comparing.
- **`summarize()`** (overall and by lead-time bucket) and **`compare()`:**
  - paired per-cruise mean CRPS difference;
  - a bootstrap over cruises (2000 resamples, `random.Random(0)`, each cruise weighted by its number of predictions) for the 90% interval;
  - the count of cruises improved.
- **The held-out split** uses `cruise_starts(history)`.

**Why not numpy or scipy:** the work is small (about 16k predictions × 200 runs), the standard library is fast enough (the research harness ran about 8 s per variant on 10 cores), and the ship box needs no new dependency.

### 5. `model/diagnostics.py`

Pure functions moved from the research scripts:
- `var_components(groups) -> (between_var, within_var)`, a one-way ANOVA estimator with unequal group sizes (n₀);
- `icc`;
- `lag1(groups)`.

`aibol model-diagnostics` prints the tables. Rows and legs follow the same filters as the models (0.5–20 kn, no tow legs, complete blocking non-tow activities, 0–600 min), so the numbers describe what the models actually see.

### 6. CLI

- `aibol evaluate [CRUISE ...] [--variant NAME=k=v,...] [--every-h 4] [--runs 200] [--holdout-since DATE] [--jobs N] [--out DIR]`. With no cruise given, it replays every cruise in the history cache.
- `aibol model-diagnostics`.

Both read the same config file and history cache as `aibol backtest`.

## Risks / Trade-offs

- **[Risk] Refactoring the backtest into `replay()` changes its numbers.** → A test runs `backtest_cruise` on the EN727 fixture before and after and compares the outcomes exactly. Record the result first, as `model-interfaces` did. Also re-run the 27-cruise dump and compare it with the stored baseline.
- **[Risk] Station names differ between plan rows and history,** e.g. a tow's "recover position" or unlisted stations. → Matching is exact on resolved station names. A non-match is no worse than today: it just uses the unmultiplied weights. Diagnostics show how many samples have a station.
- **[Trade-off] Variants are only setting overrides.** Comparing a new model class means adding a setting that selects it. → This is accepted: it is also how a model would be switched on in production.
- **[Risk] Tuning on the same cruises that are scored.** → `--holdout-since` makes the honest test one flag. The proposal's decision to change defaults depends on it.

## Migration Plan

None: both settings default to 1, so outputs are unchanged. Rollback is a revert.
