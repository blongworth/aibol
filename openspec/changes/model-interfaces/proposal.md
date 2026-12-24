# Proposal

## Why

The next model improvement is a hierarchical transit model with a cruise random effect. Each simulated run draws one value for "how fast this cruise is going" and applies it to every remaining leg; that is the likely fix for intervals that hold 60-65% of actual starts instead of 80%. The model layer cannot hold that today, for three reasons:

- Every draw is independent. The simulator calls `transit.leg(rng, ...)`, `est.draw(rng)` and `tows.draw(rng)` with nothing that ties the draws of one run together.
- The simulator depends on three concrete classes, not on a stated interface. `runner.py` also reaches into `TransitModel` internals (`speeds`, `n_current`, `n_tow_legs`) to build the model summary.
- The models are built in two places: `PredictionRunner.snapshot()` and `backtest_cruise()`. A new model must be wired into both, and the backtest can quietly test something other than what runs live.

This change prepares the layer without changing a single prediction, so that the hierarchical model, and any later one, can be compared with the current model on equal terms.

## What Changes

- Interfaces (`typing.Protocol`) for the three component models: durations (including approach and station overhead), transit legs and tow speed. They cover what the simulator and the schedule summary use: draws, `has_history`, quantiles and summaries, and excluded samples.
- A per-run sampling hook. Each model gets `start_run(rng)`, called once at the start of every simulated run (as-written runs and deadline runs alike). It returns the sampler that run uses for all its draws. The current models return a stateless sampler that consumes no random numbers, so the random stream and every prediction stay the same.
- The simulator draws through the per-run samplers. The final transit home uses the same run's transit sampler, though it keeps its own random stream (`seed + 1`).
- One model factory builds all three models from the config, the history, the current cruise's log and the time "now". `snapshot()` and `backtest_cruise()` both call it.
- `TransitModel.summary()` returns the transit part of the model summary, and `runner.py` stops reading its internals. The `schedule.json` output keeps the same keys and values; within the `transit` object, `half_life_y` moves to the end, as in `tow_speed`.
- No user-visible change: same predictions, intervals, notes, bases, `schedule.json`, CLI output and backtest numbers for the same inputs and seed. No config change and no new dependency.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

None. This is a pure refactor with no spec-level behaviour change, so the change sets `skip_specs: true`.

## Impact

- New: `src/aibol/model/base.py` (the Protocols and the default stateless samplers) and `src/aibol/model/factory.py` (`build_models`).
- Changed:
  - `src/aibol/model/durations.py`, `transit.py` and `tows.py` gain `start_run`; transit gains `summary()`.
  - `src/aibol/predict/simulate.py` draws through the per-run samplers and types its arguments with the Protocols.
  - `src/aibol/predict/runner.py` uses the factory, types `Snapshot` with the Protocols and uses `transit.summary()`.
  - `src/aibol/predict/backtest.py` uses the factory.
- Tests: the existing suites must pass unchanged. New tests cover:
  - prediction equality before and after the refactor;
  - a stub model whose per-run state demonstrably correlates draws within a run;
  - the factory.
- Based on branch `weight-recent-history` (PR #6), which changes the same constructors (cruise weights, `current_transit_weight`). This change lands after it.
