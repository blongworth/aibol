# Tasks

## 1. Vessel and pool selection

- [x] 1.1 Add `vessel_of(cruise_id)` and the shared pool helper (same-vessel when at least `min_samples`, else all ships weighted `vessel_weight` / 1 / `current_weight`), and `[model] vessel_weight` (default 2, > 0) in `config.py`; verify unit tests for `vessel_of` (`ar104`, `EN727`, `hrs2303`, an id without letters), for the "Enough Armstrong transits", "Current cruise counts toward the minimum" and "Few same-vessel samples" scenarios on the helper, and a config test for the default
- [x] 1.2 Use the helper in `DurationModel.estimate()` (activities, approach, overhead), `TransitModel` and `TowSpeedModel`, with `vessel` and `vessel_weight` arguments defaulting to no vessel; verify that with no vessel every existing test passes unchanged, and new tests show a same-vessel duration, transit and tow distribution and an all-ships one with weights
- [x] 1.3 Report `history_pool` and `n_same_vessel` in each distribution's summary and on the `run --once` model lines; verify a test on the summary for "Summary in the schedule data file"

## 2. Wiring

- [x] 2.1 Pass `cfg.vessel or vessel_of(cfg.cruise)` from `Runner.snapshot()` and the replayed cruise's vessel from `backtest_cruise()`; verify a runner test that `vessel = "ar"` gives a same-vessel transit pool, and a backtest test for "Replaying an Endeavor cruise from an Armstrong folder"
- [x] 2.2 Document `vessel` and `vessel_weight` in `aibol.example.toml` and the README ("What the times mean"); verify the example settings load and `aibol -C <AR106 folder> run --once` prints the pools

## 3. Integration

- [ ] 3.1 Run `aibol backtest en727` and `aibol backtest ar104` (or the latest AR cruise in the cache) before and after, and the AR106 list with `run --once`; verify EN727 changes little, record the AR backtest error by horizon before and after, and the AR106 predicted cruise end before and after, in the PR description
- [x] 3.2 Run `uv run ruff check src tests`, `uv run ruff format --check src tests` and `uv run pytest -m "not network"`; verify all pass

## Workflow follow-up

- Implement on a new branch off `main`.
- Archive after `add-cruise-schedule-predictor`, so the capability specs these deltas extend exist.
