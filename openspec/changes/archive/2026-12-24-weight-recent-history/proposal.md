# Proposal

## Why

Transit speed and tow speed come mostly from older cruises, so predictions run late. A leave-one-out backtest of all 27 cached cruises gives a median error of 232 min with a late bias of +40 min. Cruises from 2022–25 are hit hardest: 256 min, +65 min.

Same-vessel pooling (`weight-same-vessel-history`) looked like a fix because each ship's same-vessel samples were mostly its recent ones. Weighting by age directly does better:
- 1-year half-life, all ships pooled: 195 min, bias −2 min
- with the current cruise weighted 10 for these two models: 192 min, 17 of 27 cruises better than with weight 3

Same-vessel pooling also hurts ships with little history: Sharp is 501 min with it and 290 min without.

## What Changes

- Each past cruise's transit legs and tows are weighted `0.5 ** (age_y / recency_half_life_y)`, where age is the time from the cruise's start to the prediction time. `recency_half_life_y` is a new `[model]` setting, default 1.
- **BREAKING (model behaviour):** transit speed and tow speed use all ships again. The same-vessel pool and `vessel_weight` are removed. A settings file that still has `vessel_weight` loads, with a warning that it is ignored.
- The current cruise's transit legs and tows are weighted `current_transit_weight` (new `[model]` setting, default 10). Activity durations, station approach and overhead keep `current_weight` (3) and get no recency weighting. Both backtested worse or no better.
- The model summary in `schedule.json` and `run --once` reports, for transit and tow speed: the half-life, the effective number of past samples, and the share of weight from the current cruise. This replaces `history_pool` and `n_same_vessel`.
- `aibol backtest <cruise>` measures each past cruise's age from the replay time, so a replay uses the weights it would have had then.
- The `vessel` setting stays and is still shown in the summary, but no longer changes predictions.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

These capabilities are defined by `add-cruise-schedule-predictor` and extended by `weight-same-vessel-history`, neither archived yet.

- `duration-model`:
  - removes the same-vessel requirements from `weight-same-vessel-history`
  - adds recency weighting and the separate current-cruise weight for transit and tow speed, and how they are reported
- `schedule-prediction`:
  - removes "Backtest on the replayed cruise's vessel"
  - adds age measured from the replay time

## Impact

- Code:
  - `model/transit.py`, `model/tows.py`: per-cruise weights instead of `pool()`
  - `model/vessel.py`: `pool()` removed; `vessel_of()` kept for the summary
  - `config.py`: `recency_half_life_y` and `current_transit_weight` added; `vessel_weight` dropped, with a warning
  - `predict/runner.py`, `predict/backtest.py`: cruise start dates and the prediction time passed in
  - `cli.py` (`model_lines`), README "What the times mean", `aibol.example.toml`
- Tests:
  - `tests/test_vessel.py`: the pool tests are replaced by recency-weight tests
- Predictions: overall about 40 min less median error. Recent Endeavor cruises improve most (206 → 165 min), and so do small-history ships. Cruises from 2018–21 get about 10 min worse, because they had little recent history.
- No new dependencies and no history rebuild: cruise start times come from the cached event logs.
- Archive order: `add-cruise-schedule-predictor`, then `weight-same-vessel-history`, then this change, so the REMOVED requirements exist when it is applied.
