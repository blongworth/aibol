# Tasks

## 1. Vessel and pool selection

- [x] 1.1 Add `vessel_of(cruise_id)` and the shared pool helper (same-vessel when at least `min_samples`, else all ships weighted `vessel_weight` / 1 / `current_weight`), and `[model] vessel_weight` (default 2, > 0) in `config.py`; verify unit tests for `vessel_of` (`ar104`, `EN727`, `hrs2303`, an id without letters), for the "Enough Armstrong transits", "Current cruise counts toward the minimum" and "Few same-vessel samples" scenarios on the helper, and a config test for the default
- [x] 1.2 Use the helper in `TransitModel` and `TowSpeedModel` (not in `DurationModel`: durations stay unweighted, design decision 6), with `vessel` and `vessel_weight` arguments defaulting to no vessel; verify that with no vessel every existing test passes unchanged, and new tests show a same-vessel duration, transit and tow distribution and an all-ships one with weights
- [x] 1.3 Report `history_pool` and `n_same_vessel` in each distribution's summary and on the `run --once` model lines; verify a test on the summary for "Summary in the schedule data file"

## 2. Wiring

- [x] 2.1 Pass `cfg.vessel or vessel_of(cfg.cruise)` from `Runner.snapshot()` and the replayed cruise's vessel from `backtest_cruise()`; verify a runner test that `vessel = "ar"` gives a same-vessel transit pool, and a backtest test for "Replaying an Endeavor cruise from an Armstrong folder"
- [x] 2.2 Document `vessel` and `vessel_weight` in `aibol.example.toml` and the README ("What the times mean"); verify the example settings load and `aibol -C <AR106 folder> run --once` prints the pools

## 3. Integration

- [x] 3.1 Backtest all cached cruises with no vessel weighting, transit/tow only, and all models, and run the AR106 list with `run --once`; record the results (design decision 6, PR description). Done: transit/tow only gives the lowest overall error (238 → 225 min), Armstrong 276 → 182 min; Endeavor 196 → 207 min; AR106 cruise end 10.9 h → 4.1 h late
- [x] 3.2 Run `uv run ruff check src tests`, `uv run ruff format --check src tests` and `uv run pytest -m "not network"`; verify all pass

## Workflow follow-up

- Implement on a new branch off `main`.
- Archive after `add-cruise-schedule-predictor`, so the capability specs these deltas extend exist.
