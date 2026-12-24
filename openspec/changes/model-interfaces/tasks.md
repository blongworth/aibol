# Tasks

## 1. Baseline, before any refactor

- [ ] 1.1 Add `tests/test_model_interfaces.py` with a deterministic fixture `simulate()` call that covers: a transit leg (active and not), an activity in progress, a history-based activity, a tow with an end station, an `expected_start` and a cruise end with a deadline. Record every event's starts, ends, notes, bases, manual weight and `fits_share` to `tests/data/simulate_golden.json` on the current code, and assert equality. Verify that `uv run pytest tests/test_model_interfaces.py` passes on the unrefactored code.
- [ ] 1.2 Write a scratchpad script that runs `backtest_cruise()` for every NES-LTER cruise in the history cache (every 4 h, 200 runs, the settings from the earlier backtests) and saves every `Outcome` row to parquet. Run it on the unrefactored code, keep the file as the baseline, and verify that the row count is about 16,560.
- [ ] 1.3 Time `uv run aibol run --once` on AR106 three times and note the median. Verify that the timing is recorded in the change notes for comparison in 5.2.

## 2. Interfaces and per-run samplers

- [ ] 2.1 Add `src/aibol/model/base.py` with the `@runtime_checkable` Protocols:
  - `DurationModelLike`: `estimate`, `approach`, `overhead`, `excluded`, `start_run`.
  - `TransitModelLike`: `has_history`, `median_kn`, `summary`, `start_run`.
  - `TowModelLike`: `has_history`, `draw`, `summary`, `excluded`, `start_run`.
  - The sampler Protocols: `DurationRun`, `TransitRun`, `TowRun`.
  - A `RunModels` dataclass.

  Verify with a test asserting that `DurationModel`, `TransitModel` and `TowSpeedModel` instances satisfy their Protocols.
- [ ] 2.2 Add `start_run(rng)` to `DurationModel`, `TransitModel` and `TowSpeedModel`. Each returns one stateless sampler instance per model, made once, that delegates to `Estimate.draw` / `draw_remaining`, `TransitModel.leg` and `TowSpeedModel.draw`, and that never touches `rng`. Verify with a test that `rng.getstate()` is unchanged after `start_run`.
- [ ] 2.3 Add `TransitModel.summary()` returning the keys and rounding `runner._model_summary` builds today (without `half_life_y`). Switch the runner to `{**transit.summary(), "half_life_y": ...}`. Verify that `uv run pytest tests/test_runner.py` passes and that a test compares the summary dict with the old literal.

## 3. Simulator draws through the samplers

- [ ] 3.1 In `simulate()`, call `start_run` (durations, transit, tows, in that order) at the top of each as-written run on `rng`, and pass the `RunModels` into `walk()`, `home()` and `_step_tow()` / `_tow_run()`. Replace each direct draw with the sampler's. Type the model arguments with the Protocols. Verify that the golden test (1.1) and `uv run pytest` pass unchanged.
- [ ] 3.2 In the deadline pass, call `start_run(rng_dl)` at the top of each deadline run and use those samplers, including for `home()`. The leg home in the as-written runs uses the run's transit sampler with `rng_end`. Verify that the golden test still passes.
- [ ] 3.3 Add a test with a stub transit model whose `start_run` draws a per-run speed factor. Assert that, across runs, the times of two later legs and of the leg home correlate (r > 0.95), and that deadline runs draw their own factor. Verify that the test passes and fails if `start_run` is moved inside `walk()`.
- [ ] 3.4 Update the `simulate.py` module docstring to describe the per-run samplers and the order `start_run` is called in. Verify by reading it back.

## 4. One model factory

- [ ] 4.1 Add `src/aibol/model/factory.py` with `ModelInputs` and `Models` dataclasses and `build_models(cfg, inputs, now)`, moving the construction now in `runner.snapshot()`, including the recency weights aged from `now`. Verify with a test that it returns models equal in summary to ones built by hand with the same arguments.
- [ ] 4.2 Switch `PredictionRunner.snapshot()` to `build_models` and type `Snapshot` with the Protocols. Verify that `uv run pytest tests/test_runner.py tests/test_serve.py` passes.
- [ ] 4.3 Switch `backtest_cruise()` to `build_models`, passing the replay time `t` as `now`. Verify that `uv run pytest tests/test_backtest.py` passes.
- [ ] 4.4 Add a short "Model layer" note to the README's development or architecture section: the Protocols, `start_run`, and the factory as the one place to add a model. Verify that the note names the files that exist.

## 5. Integration checks

- [ ] 5.1 Re-run the scratchpad backtest from 1.2 on the refactored code and compare it with the baseline parquet. Verify that every row is identical: same rows, same `error_min`, same `inside`.
- [ ] 5.2 Re-time `uv run aibol run --once` on AR106 (as in 1.3). Verify that the median is within 10% of the baseline, and that the printed schedule is identical to a run on the parent commit.
- [ ] 5.3 Run `uv run ruff check`, `uv run ruff format --check`, `uv run pytest` and `openspec validate model-interfaces --strict`. Verify that all are clean.

## Workflow follow-up

- Rebase onto main after PR #6 (`weight-recent-history`) merges, then re-run 5.1 and 5.3.
- Open the PR, then archive the change after review.
