# Proposal

## Why

Research backtests (2026-12-24, scratchpad harness, all 27 history cruises) found that activity durations and transit legs depend strongly on **where** they happen:

| Effect | Share of variance (ICC) |
|---|---|
| CTD duration, by station | 0.21 (MVCO ~23 min, L11 ~58 min) |
| Bongo Net duration, by station | 0.57 |
| Transit leg time, by from → to pair | 0.28 |
| Transit leg time, by cruise | 0.09 |

The model pools every station. Weighting same-station and same-leg samples ×20 was the only variant whose gain held up statistically (below).

Every such experiment needed throwaway code:
- a copy of the replay loop that kept every run's times;
- a hand-written CRPS;
- a cruise bootstrap;
- a copied simulator, to pass station names the model interfaces cannot carry.

The next model decisions (calibration, cruise effects) need the same apparatus. This change makes it a reusable tool.

## What Changes

- **Station context in the model interfaces.** Duration estimates can receive the station. Transit legs receive the stations they run from and to. The simulator always passes both; models may ignore them.
- **Station- and leg-aware weighting**, as two new `[model]` settings, both default 1 (off). Predictions are unchanged until they are set:
  - `station_weight`: the multiplier on duration samples from the same station.
  - `leg_weight`: the multiplier on transit legs between the same two stations.
- **`aibol evaluate`**, a reusable model-evaluation command:
  - It replays history cruises like `aibol backtest`, through the same code, and keeps each prediction's full distribution.
  - It scores median error, bias, CRPS, PIT and P10–P90 coverage, by lead time.
  - It compares named variants given as setting overrides (e.g. `--variant station=model.station_weight=20`) against the base config. The comparison is a paired, cruise-level bootstrap interval on the CRPS difference, plus a count of cruises improved.
  - It reports a held-out split: tune on cruises before a date, test on the cruises after it.
  - It writes every scored prediction to parquet for further analysis.
- **`aibol model-diagnostics`** reports how variation in log transit speed and log activity duration splits between cruises, stations or legs, and within them, plus leg-to-leg correlation. This is the analysis that found the station effect; it's for re-checking as history grows.
- **`aibol backtest`** and `aibol evaluate` share one replay loop. `backtest`'s output is unchanged.

## Is it worth changing the production model?

**Evidence** (27 cruises, every 4 h, 200 runs; CRPS in minutes, lower is better):

| Variant | Median error | CRPS | P10–P90 coverage | Change in CRPS vs production, 90% CI | Cruises better |
|---|---|---|---|---|---|
| Production | 191.9 | 309.8 | 67% | — | — |
| Station and leg weighted ×20 | 186.7 | 307.0 | 67% | −5.9 to −0.1 | 18/27 |
| + learned cruise effect | 190.2 | 302.1 | 71% | −20.3 to +2.1 | 15/27 |
| + ranges widened ×1.3 | 190.2 | 300.4 | 81% | −27.7 to +4.6 | 15/27 |
| Production, ranges widened ×1.3 | 191.9 | 305.6 | 78% | −12.5 to +2.2 | 13/27 |

The learned cruise effect is a factor learned from the cruise's completed legs and activities.

No help, or worse:
- a random cruise factor that learns nothing: median error 195.5;
- weighting legs by similar length: coverage 62%.

**Assessment:**

1. **Station and leg weighting: a real but small gain.**
   - It is the only change whose CRPS gain excludes zero, and it holds on the 2025–26 cruises (median error 151.6 → 147.5 min).
   - But 5 minutes on a ~3-hour median error is not something a user will notice.
   - The ×20 was chosen on the same cruises it was scored on.
   - **Verdict:** worth building, because it is cheap once the interfaces carry stations, and per-station duration summaries are useful in their own right. Ship it **off by default**. Turn it on only if a held-out test with `aibol evaluate` confirms it: tune on cruises before 2025, test on 2025 on. Turning it on is then a one-line config change, or flipping the default in a small follow-up.
2. **Calibration matters more to users.**
   - The README promises "in about 8 of 10 cases the event should start inside" the range; today it is 67%.
   - A learned cruise effect plus modest widening reaches 81% at equal or slightly better CRPS.
   - **Verdict:** that is the production change most worth making next, as its own change, evaluated with this tool.
3. **Point accuracy has little headroom from this data.**
   - The largest errors are one-off holds: one 79-hour stop in HRS2303 explains its 9-hour bias, and only two such holds exist in history.
   - No model change here will remove those; plan edits and expected start times are the right tool.
4. **The evaluation tooling is worth it regardless.**
   - Every result above came from one-off scripts.
   - With `aibol evaluate`, the next proposal (calibration) and any future one can be judged on the same footing, reproducibly, and re-judged after each cruise.

## Capabilities

### New Capabilities
- `model-evaluation`: replaying history to score full predictive distributions, comparing model variants with uncertainty, held-out splits, and history diagnostics.

### Modified Capabilities
- `duration-model`: adds station-aware duration weighting and leg-aware transit weighting (both off by default), and station context for models.

## Impact

- **Code:**
  - `src/aibol/model/base.py`: Protocols with station arguments.
  - `durations.py`: `Sample.station`, `station_weight`.
  - `transit.py`: leg keys, `leg_weight`.
  - `factory.py` and `config.py`: two settings.
  - `predict/simulate.py`: passes station context.
  - `predict/backtest.py`: a shared replay loop.
  - New `predict/evaluate.py` (scores, variants, bootstrap, report) and `model/diagnostics.py`.
  - `cli.py`: the `evaluate` and `model-diagnostics` commands.
- **Tests:**
  - New tests for the scoring functions, variant parsing, the bootstrap, the shared replay, and the weighting.
  - The golden simulator test must pass unchanged with the default weights.
- **No new runtime dependency.** `evaluate` uses the standard library's `multiprocessing` and polars, which is already a dependency.
- **Docs:** README sections on evaluating models and on the two settings.
