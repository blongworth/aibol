# Design

## Context

The simulator (`predict/simulate.py`) walks the events list once per run. It currently draws from the three model objects directly:

| Call | Where |
|---|---|
| `transit.leg(rng, d, sog, active)` | every transit, including the final leg home (`home()`, on `rng_end` / `rng_dl`) |
| `durations.approach().draw(rng)`, `durations.overhead().draw(rng)` | arriving at and leaving each station |
| `est.draw(rng)`, `est.draw_remaining(rng, elapsed)` | activities (the `Estimate` objects are built once per visit, in the skeleton) |
| `tows.draw(rng)` | tows, in `_tow_run` |

The random streams are:
- `rng = Random(seed)` for the as-written runs;
- `rng_end = Random(seed + 1)` for the leg home;
- `rng_dl = Random(seed + 2)` for the deadline pass.

Reproducibility at a fixed seed is a promised behaviour: a re-prediction with nothing new gives the same times.

Two places build the models, with the same arguments: `runner.py` `snapshot()` (lines ~151-182) and `backtest.py` `backtest_cruise()` (lines ~153-181). Tests construct the classes directly, with positional arguments.

## Goals / Non-Goals

**Goals:**
- Identical output: every number the simulator produces is the same, for the same inputs and seed. In practice the same draws, in the same order, from the same streams.
- A model can hold state for one run (a cruise effect, an AR(1) tempo), and every draw in that run sees it, including the leg home and the deadline runs.
- One place that decides which models are built and how.

**Non-Goals:**
- No new model. The hierarchical transit model is the next change.
- No plugin registry and no config switch for choosing a model. Add those when there is a second model to choose.
- No change to model constructors, so tests that build models directly keep working.
- The simulator arguments differ between live and backtest: the backtest passes no `manual_full_h` / `manual_zero_h`, so it uses the function defaults. That is left as it is: it doesn't involve the models, and changing it could move backtest numbers.

## Decisions

### 1. Protocols, not base classes

`model/base.py` defines `DurationModelLike`, `TransitModelLike` and `TowModelLike` as `typing.Protocol`s, plus the per-run sampler Protocols.

- Structural typing means the existing classes satisfy the Protocols without inheriting from anything, and test stubs need no base class.
- Considered: abstract base classes. They add an inheritance requirement and catch nothing more without a type checker, and the repo has none configured.
- The Protocols are `@runtime_checkable` so that one test can check that each class satisfies its Protocol.

### 2. Per-run hook: `start_run(rng) -> sampler`

Each model gets `start_run(rng)`, which returns a per-run sampler. The simulator calls it once per run and does every draw of that run through the samplers:

```python
run = RunModels(durations.start_run(rng), transit.start_run(rng), tows.start_run(rng) if tows else None)
```

The samplers have these methods:
- **Transit:** `leg(rng, distance_nm, current_sog_kn, active) -> LegDraw`.
- **Durations:** `draw(est, rng)` and `draw_remaining(est, rng, elapsed_min)`, where `est` is the `Estimate` from the skeleton.
- **Tows:** `draw(rng) -> float`.

**The default samplers consume no random numbers.** They delegate to today's methods (`TransitModel.leg`, `Estimate.draw`, `TowSpeedModel.draw`), so the stream, and every prediction, is unchanged. A model with per-run state draws it in `start_run` from the run's main stream. That shifts the stream, which is acceptable for a new model: its predictions differ anyway.

**Order is fixed:** durations, then transit, then tows. With the defaults, the order doesn't matter. For a stateful model, a fixed order keeps its results reproducible.

**The leg home uses the run's transit sampler** but keeps drawing from `rng_end`. A cruise effect therefore applies to the leg home too, while its own draws stay on their own stream. This keeps the property that adding an Arrive row leaves every other prediction the same.

**Deadline runs call `start_run(rng_dl)`** at the start of each run, so their per-run state is drawn independently of the as-written runs, like everything else in that pass.

Alternatives considered:
- *Pass a `run_id` into every draw and let the model cache its state.* Hidden mutable state, and easy to get wrong with three random streams.
- *A context object passed to every draw.* It makes every call site carry an extra argument that most models ignore.
- *Make the existing classes mutable and reset them each run.* The models aren't safe to share between the live runner and a draft prediction if they hold run state.

The sampler is the smallest change that keeps the models immutable.

### 3. Durations sampler takes the `Estimate`

`Estimate` objects are built once per visit in the skeleton, and they also carry the basis, which isn't drawn. The sampler receives the estimate rather than the activity name, so the skeleton stays unchanged. A future duration model with a per-run effect can scale `est.draw(rng)` or draw from its own distribution keyed on `est.activity`.

### 4. One factory: `model/factory.py`

- **Inputs:** `build_models(cfg, inputs: ModelInputs, now) -> Models`, where `ModelInputs` holds:
  - history activities, visits and transit legs;
  - the cruise start times, for recency;
  - this cruise's activities, visits and transit legs.
- **Output:** `Models(durations, transit, tows)`.
- **It owns the argument wiring now repeated twice:** thresholds, `current_weight` versus `current_transit_weight`, recency weights aged from `now`.
- **Callers keep their own data loading.** `snapshot()` passes `now`; the backtest passes the replay time `t`, exactly as now.

`ModelInputs` is a dataclass rather than a dozen keyword arguments, so the next model can add an input (for example fitted variance components) without editing both callers.

### 5. `TransitModel.summary()`

`TransitModel.summary()` returns the dict `runner._model_summary` builds today, with the same keys and rounding. The runner adds `half_life_y` from the config, as it does for tows. Then the runner uses only Protocol members.

### 6. Proving "no change"

- **A golden regression test.** In `tests/test_model_interfaces.py`, a deterministic fixture plan runs through `simulate()`. The fixture contains transit, an activity in progress, a tow, an expected start and a deadline. The test compares every event's starts, ends, notes, bases and `fits_share` with values recorded on the parent commit, before any refactor. The values are stored as a small JSON file in `tests/data/`.
- **A full backtest comparison.** Run `aibol backtest` on all 27 history cruises before and after. The outcome rows must be identical, not merely the medians. This is done once during the change; it isn't a test, because it needs the cruise data.
- **A stub stateful model.** A test transit model whose `start_run` draws a per-run speed factor shows that legs within one run share it: their times correlate perfectly across runs. This exercises the hook end to end, including the leg home and the deadline runs.

## Risks / Trade-offs

- **[Risk] A refactor subtly reorders draws**, for example by calling `start_run` in a different place in the loop, and moves predictions by a few minutes. → Mitigation: the golden test and the exact backtest comparison. Both are recorded *before* the code changes.
- **[Risk] Sampler objects allocated per run** (2000 runs × 3 objects, plus the deadline pass) cost time. → Mitigation: the default samplers can be one shared stateless instance per model, created once, so they allocate nothing per run. Time one `run --once` on AR106 before and after.
- **[Trade-off] Two ways to draw.** `TransitModel.leg` stays public, for tests and for direct use, alongside the sampler. The simulator uses only the sampler. This is accepted to avoid churning the tests.
- **[Risk] Conflicts with PR #6**, which touches the same constructors. → Mitigation: this branch is based on `weight-recent-history`. Rebase onto main once PR #6 merges.

## Migration Plan

Nothing to migrate: no config, data or output format changes. Rollback is a revert.
