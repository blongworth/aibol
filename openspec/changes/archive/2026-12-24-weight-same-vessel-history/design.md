# Design

## Context

See proposal.md for why. What shapes the approach:

- **Duration model.** `DurationModel` keeps `Sample(minutes, current, end_kind, cruise)` per activity, plus `APPROACH` and `OVERHEAD` samples built from visits. `estimate()` uses all samples once there are `min_samples`, weighted `current_weight` for the current cruise and 1 otherwise.
- **Transit model.** `TransitModel` takes `Leg`s (each carries `cruise`) and builds (speed, weight) pairs the same way.
- **Tow speed model.** `TowSpeedModel.build()` makes `TowSample`s that carry `cruise`.
- **History.** Cruise ids in the history cache are lowercase letters followed by digits: `en727`, `ar104`, `at46`, `hrs2303`, `ae2426`. Of 569 past transit legs (before the tow and speed filters), 127 are Armstrong.
- **Where models are built.** `Runner.snapshot()` and `backtest_cruise()` build the three models. `Config.vessel` exists but is unused.

## Goals / Non-Goals

**Goals:**
- Predictions use the ship's own history when there is enough of it, and lean toward it otherwise.
- The choice is visible in the model summary, so a surprising estimate can be traced.

**Non-Goals:**
- Per-vessel default transit speed. `default_transit_kn` applies only when there is no history at all.
- Weighting by season, crew or chief scientist.
- A vessel table or mapping file. Ids already carry the vessel.

## Decisions

**1. Vessel = the leading letters of the cruise id.**
`vessel_of("AR104") == "ar"`, using the regex `^[a-z]+` on the lowercased id. An id with no letters gives `None`, which never matches.

The current vessel is `cfg.vessel or vessel_of(cfg.cruise)`.

*Alternative:* read the vessel from the NES-LTER API cruise metadata during `build-history`. Rejected: it needs a cache rebuild, and the ids are already consistent.

**2. One helper picks the pool and the weights, used by the transit and tow speed models.**

```python
def pool(samples, vessel_of_sample, is_current, vessel, min_samples, vessel_weight, current_weight)
    -> (kept_indices, weights, label)
```

- If `vessel` is set and the same-vessel samples (past same-vessel plus current) number at least `min_samples`: keep only those. Weights are `current_weight` for current samples, 1 for the rest. The label is `"same vessel"`.
- Otherwise: keep all samples. Weights are `current_weight` for current, `vessel_weight` for past same-vessel, and 1 for other ships. The label is `"all ships"`.

With `vessel` unset, `vessel_weight` never applies, so the result equals today's.

Each model calls it per distribution:
- `TransitModel.__init__` once
- `TowSpeedModel.__post_init__` once

The `min_samples` check that decides basis (`history` vs plan-based) stays on the pool actually used. Under "all ships" that is all samples, so the basis is unchanged from today.

*Alternative:* always pool, with a large same-vessel weight. Rejected: the user asked for same-vessel only when it is enough, and a weight never fully removes a systematic difference between ships.

**3. Current-cruise samples count as same vessel.**
The current cruise is on the current vessel by definition. This lets a new ship's own cruise switch to same-vessel history once it has `min_samples`.

**4. The models take `vessel` and `vessel_weight` as arguments.**
They don't read config. `Runner` passes `cfg.vessel or vessel_of(cfg.cruise)`. `backtest_cruise()` passes `vessel_of(replayed cruise)`. Tests construct the models directly.

**5. Summary fields.**
Each distribution's summary gains:
- `history_pool`: `"same vessel"` or `"all ships"`, or null when no vessel is known
- `n_same_vessel`: past same-vessel samples

`run --once` prints the pool on the existing model lines.

**6. Transit and tow speed only.**
The first version also weighted activity durations, approach and overhead. A leave-one-out backtest of all 27 cached cruises (every 4 h, 200 runs) compared no weighting, transit and tow only, and all models:

| | none | transit/tow | all models |
|---|---|---|---|
| median error, all predictions | 238 min | 225 | 234 |
| Armstrong (7 cruises) | 276, bias +207 | 182, +20 | 190, −14 |
| Endeavor (16) | 196, +28 | 207, +81 | 207, +83 |
| Sharp (3) | 363 | 409 | 557 |

Duration weighting added nothing for Armstrong and hurt ships with thin history, so durations stay unweighted. Transit weighting helps Armstrong a lot but is mixed elsewhere: recent Endeavor cruises (EN687–EN727) all got worse, which suggests that how recent a cruise is matters more than which ship. Recency weighting is left for a later change.

## Risks / Trade-offs

- **Same-vessel history can be small and old** (e.g. one Armstrong cruise of IKMT tows). With `min_samples` at 5 it can switch to same-vessel on a thin sample. Mitigation: the summary shows the count. `min_samples` can be raised, and current-cruise samples quickly dominate at 3×.
- **Faster Armstrong speeds may make the model optimistic on weather-bound cruises.** Mitigation: the P10–P90 range still comes from the same-vessel spread, and the backtest of an AR cruise checks bias.
- **A future cruise id scheme without a vessel prefix** would give no matches and fall back to all ships. That is the safe default.

## Migration Plan

- Add `vessel_weight = 2` under `[model]` in `aibol.example.toml` and document it. Existing `aibol.toml` files get the default.
- AR106's `aibol.toml` already sets `vessel = "ar"`.
- No cache rebuild is needed. Rollback is reverting the code.

## Open Questions

- Whether `vessel_weight = 2` is right. Tune it after comparing backtests of an AR cruise with weights 1, 2 and 3.
