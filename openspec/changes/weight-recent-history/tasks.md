# Tasks

## 1. Recency weights and settings

- [x] 1.1 Add `model/recency.py` with `cruise_starts(history)` and `recency_weights(starts, now, half_life_y)` (age clamped at 0, years of 365.25 days). Verify unit tests for "Older cruise counts less" (weights about 0.5 and 0.125), a cruise after `now` getting 1, and a cruise with no times left out of the starts.
- [x] 1.2 In `config.py`, add `[model] recency_half_life_y` (default 1, > 0) and `current_transit_weight` (default 10, > 0). Replace `vessel_weight` with an ignored, excluded field that logs a warning when set (design decision 6). Verify config tests for the defaults, rejection of 0, and "Old settings file" (loads, warns, value unused).

## 2. Models

- [x] 2.1 In `TransitModel` and `TowSpeedModel`, replace `vessel` / `vessel_weight` and the `pool()` call with `cruise_weights`. Past sample weight is `cruise_weights.get(cruise, 1.0)` and current samples get `current_weight`; `has_history` still counts samples. Verify that existing transit and tow tests pass unchanged, and add new tests for "All ships pooled", "Minimum samples counts samples, not weight" and "Current legs outweigh old ones".
- [x] 2.2 Remove `pool()`, `Pool`, `SAME_VESSEL` and `ALL_SHIPS` from `model/vessel.py`, keeping `vessel_of()`. Rewrite `tests/test_vessel.py`: keep the `vessel_of` and current-vessel tests, drop the pool tests, and keep a durations test for "Ring Net unchanged by age". Verify `uv run pytest tests/test_vessel.py`.
- [x] 2.3 Add `half_life_y`, `n_eff_past` and `current_share` to the transit and tow speed summaries, and remove `history_pool` and `n_same_vessel`. Verify a test for "Summary in the schedule data file", including the Kish effective size on a small hand-computed example.

## 3. Wiring and docs

- [x] 3.1 In `Runner`, compute `cruise_starts` once in `__init__`. In `snapshot(now)`, pass `recency_weights(starts, now, half_life)` and `current_transit_weight` to the transit and tow models; `DurationModel` keeps `current_weight`. Verify a runner test that an older past cruise gets less weight in the transit summary's `n_eff_past`.
- [x] 3.2 In `backtest_cruise()`, compute the weights at each replay time `t` and drop the vessel. Verify a backtest test for "Replaying a 2024 cruise" and "Later cruise in a replay".
- [x] 3.3 Update `model_lines()` in `cli.py` to print the half-life, effective past sample count and current share. Verify a CLI test for "Run once prints the weighting", and that `uv run aibol -C ~/Projects/lter/aibol-data/cruises/ar106 run --once` prints them.
- [x] 3.4 Update `aibol.example.toml` (add the two settings, remove `vessel_weight`) and README "What the times mean" (recency weighting over all ships, current cruise weighted 10 for speeds and 3 for durations, `vessel` shown only). Verify that the example settings load in the existing config test.

## 4. Integration

- [x] 4.1 Re-run the all-cruise backtest with the committed code, recording median error, bias and P10–P90 coverage, and compare with design.md's "Half-life 1 y, all ships, cw 10" row (192 min, +1, 65%). Verify the numbers are within a few minutes of that row, and record them in the PR description. Done: 16,560 outcomes, median 191.9 min (prototype 191.8), bias +0.8 (+0.7), P10–P90 coverage on history-based predictions 67.3% (67.2%).
- [x] 4.2 Run `uv run ruff check src tests`, `uv run ruff format --check src tests` and `uv run pytest -m "not network"`, and verify all pass.

## Workflow follow-up

- Implement on a new branch off `main`.
- Archive in order: `add-cruise-schedule-predictor`, `weight-same-vessel-history`, then this change, so the REMOVED requirements exist when its deltas are applied.
