# Notes

Baseline, recorded on b6d4e1b before any refactor.

- `aibol --config aibol.toml run --once` on AR106 (ship and elog unavailable), 3 runs: 2.83, 2.63, 2.58 s; median 2.63 s.
- Fixed-time schedule (Runner.step at 2026-12-20T12:00Z on a scratch copy of the AR106 folder): 112 events, identical across two runs. Saved as the before-file for 5.2.
- Full backtest dump (every history cruise, every 4 h, 200 runs): 16,560 outcome rows, median |error| 191.9 min, 33 s. Saved as the baseline parquet for 5.1.

After the refactor:

- Backtest dump: 16,560 rows, identical to the baseline (polars `DataFrame.equals`).
- `run --once` on AR106: 2.66, 2.62, 2.59 s; median 2.62 s (baseline 2.63 s). Printed output identical.
- Fixed-time schedule: identical keys and values to the baseline (112 events).
- `tests/test_recency.py::test_backtest_ages_history_from_the_replay_time` now patches `TransitModel` in `aibol.model.factory`, where the models are built; its assertions are unchanged.
