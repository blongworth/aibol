# Proposal

## Why

Every model learns from all NES-LTER cruises pooled together, and most of those are Endeavor cruises. Ships differ: in the cached history, Armstrong legs run a median of about 8.6 kn and Endeavor legs about 6.4 kn. So AR106 is predicted at mostly Endeavor speeds and runs about 11 hours behind its plan by the last day.

`vessel = "ar"` is already a setting in `aibol.toml`, but nothing reads it.

## What Changes

- Each past cruise's vessel is taken from its cruise id prefix (`ar104` → `ar`, `en727` → `en`, `hrs2303` → `hrs`). The current cruise's vessel is the `vessel` setting, or the prefix of `cruise` when `vessel` is empty.
- Transit speed and tow speed are built from past cruises on the same vessel (plus the current cruise) when that gives at least `min_samples` samples.
- Activity durations, station approach and overhead keep using all ships, unweighted. A backtest of all 27 cached cruises found that weighting them by vessel made predictions worse (design.md, "Backtest").
- Otherwise the distribution uses all ships. Same-vessel past samples are then weighted `vessel_weight` (default 2), other ships' samples 1, and the current cruise `current_weight` (3) as now.
- The model summary in `schedule.json` and `run --once` reports, for each distribution, which pool it used ("same vessel" or "all ships") and its same-vessel sample count.
- `aibol backtest <cruise>` uses the replayed cruise's own vessel, from its id.
- With no vessel known (no `vessel` setting and no `cruise`), the models pool all ships with equal weight, as now.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

These capabilities are defined by `add-cruise-schedule-predictor` (not yet archived), so the deltas only add requirements.

- `duration-model`: same-vessel history, the fallback to all ships with vessel weighting, and reporting which was used. This covers transit speed and tow speed; durations stay unweighted.
- `schedule-prediction`: the backtest uses the replayed cruise's vessel.

## Impact

- Code:
  - `model/vessel.py` (new), `model/transit.py`, `model/tows.py`: a sample's vessel and the pool choice
  - `config.py`: `[model] vessel_weight`, and resolving the current vessel
  - `predict/runner.py`, `predict/backtest.py`: pass the vessel
  - the model summary
  - `aibol.example.toml` and README
- Predictions for AR cruises get faster (Armstrong history is faster). EN cruises are mostly unchanged, because their history is mostly Endeavor already. The EN727 backtest, plus a backtest of an AR cruise, show the effect.
- No new dependencies. No history rebuild: the vessel comes from cruise ids already in the cache.
