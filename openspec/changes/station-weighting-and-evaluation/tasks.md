# Tasks

## 1. Baseline

- [ ] 1.1 Before any code change, record the `backtest_cruise` outcomes for the EN727 fixture (every 6 h, 50 runs, no history) to `tests/data/backtest_en727_golden.json`. Add a test asserting equality. Verify the test passes on the current code.
- [ ] 1.2 Re-run the 27-cruise backtest dump (every 4 h, 200 runs) on the current code and keep it as the baseline. Verify it matches the stored research baseline (16,560 rows, median |error| 191.9 min).

## 2. Shared replay loop

- [ ] 2.1 Turn the body of `backtest_cruise()` into `replay(..., build=build_models)`, yielding `Scored` records with every run's start time. Rebuild `backtest_cruise()` on top of it. Verify the EN727 golden test (1.1), `tests/test_backtest.py` and `tests/test_recency.py` pass unchanged.
- [ ] 2.2 Add a test that `replay()` with an injected `build` uses the injected models. For example, a stub transit model that makes every leg take 0 minutes changes the scored starts. Verify the test passes.

## 3. Station context and weighting

- [ ] 3.1 Add the `station` argument to `DurationModelLike.estimate`, and `from_station`/`to_station` to `TransitRun.leg`, in `model/base.py`. Make the simulator pass them, working out each leg's start station from the previous visit (or its tow's end station) and the current station, and the leg home's from the last visit. Update the test stub transit model to accept the new arguments. Verify the golden simulator test passes unchanged.
- [ ] 3.2 Add `station` to `Sample` and `station_weight` (default 1, ≥ 1) to `[model]`, and apply it in `DurationModel.estimate`. Wire it through `build_models`. Verify with tests: the 10/100 scenario gives 200/300, and weight 1 or station `None` returns weights identical to today's.
- [ ] 3.3 Add leg keys and `leg_weight` (default 1, ≥ 1) to `TransitModel`, with a per-key cache, the weighted median for active-leg scaling, and the unchanged path at weight 1 or with an unknown station. Wire it through `build_models`. Verify with tests: the 4-of-400 scenario gives 80/476, and the golden simulator test passes with the defaults.
- [ ] 3.4 Show `station_weight` and `leg_weight` in the `schedule.json` model summary and in `run --once` when either is not 1. Verify with a runner test.
- [ ] 3.5 Document both settings in `aibol.example.toml` and the README's "What the times mean" section, saying they are off by default and how to evaluate them. Verify the example config loads in `tests/test_config.py`.

## 4. Evaluation tooling

- [ ] 4.1 Add the pure functions in `predict/evaluate.py`: `crps`, `pit`, `quantile`, the summary by lead time, and the bootstrap comparison. Verify with tests:
  - CRPS of a single sample is the absolute error;
  - CRPS of 0..99 against 50 matches a hand-computed value;
  - PIT ties count half;
  - the bootstrap is identical across two calls and its interval contains the mean difference.
- [ ] 4.2 Add `apply_overrides` for `model.*`/`thresholds.*` dotted keys with TOML scalar values. Verify with tests: valid overrides apply, an unknown key and an out-of-range value raise errors that name them, and other sections are rejected.
- [ ] 4.3 Add `evaluate()`: parallel replay over (variant, cruise) pairs, deterministic row order, parquet output per variant, the held-out split by cruise start, and a plain-text report. Add the `aibol evaluate` CLI. Verify with a CLI test on the EN727 fixture: two variants, `--jobs 1`, `--out` under a temp dir, files written, same rows in the same order, `--holdout-since` giving two blocks.
- [ ] 4.4 Add a test that `aibol evaluate`'s base P50 errors equal `aibol backtest`'s outcomes for the EN727 fixture. Verify it passes.
- [ ] 4.5 Add `model/diagnostics.py` (`var_components`, `icc`, `lag1`) and the `aibol model-diagnostics` CLI. Verify with tests: synthetic groups with known between/within variance recover it within tolerance, and a CLI smoke test runs on a small history.
- [ ] 4.6 Add a README "Evaluating model changes" section under Development: commands, what CRPS, PIT and coverage mean, how to read the bootstrap interval, and the held-out workflow. Verify the documented commands run as written on the AR106 cruise folder.

## 5. Integration checks and the held-out decision run

- [ ] 5.1 Re-run the 27-cruise backtest dump and compare it with the 1.2 baseline. Verify that every row is identical with the default settings.
- [ ] 5.2 Run `aibol evaluate` on all history cruises with variants `base` and `station=model.station_weight=20,model.leg_weight=20`. Verify the numbers reproduce the research table: base median error 191.9 min, CRPS 309.8, coverage 0.673; station median error 186.7 min, CRPS 307.0.
- [ ] 5.3 Choose the weights on cruises before 2025 only (try 5, 20, 50), then evaluate the chosen weights with `--holdout-since 2025-01-01`. Record the tables and the recommendation in `notes.md` in this change. Verify the notes state whether the held-out interval excludes zero.
- [ ] 5.4 Delete `research/` from this change now that `aibol evaluate` reproduces its numbers (5.2). Run `uv run ruff check src tests`, `uv run ruff format --check src tests` (as CI does), `uv run pytest` and `openspec validate station-weighting-and-evaluation --strict`. Verify all are clean.

## Workflow follow-up

- If 5.3 supports it, propose flipping the defaults in a small follow-up change; otherwise, leave them at 1.
- Next change: calibration (a learned cruise effect and range widening), judged with `aibol evaluate`.
- Open the PR after review, then archive this change.
