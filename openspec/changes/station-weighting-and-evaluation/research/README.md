# Research scripts (2026-12-24)

These scripts produced the numbers in `../proposal.md`. They are throwaway research code that tasks 2–4 replace with `aibol evaluate` and `aibol model-diagnostics`. They are kept only so the numbers can be reproduced until then.

- `common.py` loads the AR106 cruise config and the history cache.
- `diag.py` and `diag2.py` compute the variance components: by cruise, by station and by leg.
- `bt2.py` is the replay harness with full-distribution scores.
  - Usage: `uv run python bt2.py VARIANT OUT.parquet`
  - `STRETCH=1.3` widens the ranges.
  - Variant `harness` must equal `prod`; it was verified identical.
- `models_x.py` holds the candidate models: station/leg weighting, the learned cruise effect, and the length kernel.
- `sim_ctx.py` is a copy of `aibol.predict.simulate` that passes station names. Task 3.1 makes it unnecessary.

Run them from the aibol repo root with `uv run python openspec/changes/station-weighting-and-evaluation/research/<script>`.
