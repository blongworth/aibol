# Design

## Context

See proposal.md for why. The current code:

- **The models.** `TransitModel` and `TowSpeedModel` call `pool()` (`model/vessel.py`). It picks the same-vessel or all-ships samples and returns one weight per kept sample: `current_weight` for current samples, and 1 or `vessel_weight` for past ones. Both models already draw with weights and use weighted quantiles for the median and the transit floor. The weights are the only thing that changes.
- **The samples.** `Leg` and `TowSample` carry `cruise`, but no date. `CruiseLog` has the cruise's activities and visits, each with UTC times.
- **Where the models are built.**
  - `Runner.__init__` loads history once, and `Runner.snapshot(now)` builds the models at each prediction.
  - `backtest_cruise()` builds them at each replay time `t`.
- **Settings.** Settings sections are pydantic models with `extra="forbid"`, so an unknown key fails to load.

## Goals / Non-Goals

**Goals:**
- Transit and tow speed weighted by cruise age and pooled over all ships, with the weighting visible in the summary.
- Backtests that weight history as a live run would have at the replay time.

**Non-Goals:**
- Recency for durations, approach or overhead. It backtested no better (196 vs 195 min).
- Length-matched transit speeds, or a fixed start-up time per leg. Both were backtested; neither is worth it (see Backtest).
- Interval recalibration. Coverage is 65%, not 80%, and needs separate work.
- Seasonal weighting.

## Decisions

**1. Callers pass per-cruise weights; the models stay free of dates.**
A new `model/recency.py` has:

```python
def cruise_starts(history: dict[str, CruiseLog]) -> dict[str, datetime]
def recency_weights(starts: dict[str, datetime], now: datetime, half_life_y: float) -> dict[str, float]
```

`TransitModel` and `TowSpeedModel` take `cruise_weights: dict[str, float] | None` in place of `vessel` and `vessel_weight`.
- A past sample's weight is `cruise_weights.get(sample.cruise, 1.0)`. A current sample's weight is the model's `current_weight` argument.
- With `cruise_weights=None`, every past sample is weighted 1, which matches today's behaviour with no vessel. Existing tests that build models directly stay valid.

*Alternative:* give `Leg` and `TowSample` a date and pass `now` and the half-life into the models. Rejected: it widens two data classes and the history cache's in-memory shape for something only the weights need.

**2. A cruise's start is its earliest activity start or station arrival.**
`cruise_starts()` is computed once from the loaded history, in `Runner.__init__` and at the top of `backtest_cruise()`. Age is `max(now − start, 0)` in years of 365.25 days. A cruise with no timed activity or visit contributes no samples anyway, so it needs no start.

**3. Separate current weight for transit and tow speed.**
`[model] current_transit_weight` (default 10, > 0) is passed as `current_weight` to `TransitModel` and `TowSpeedModel`. `current_weight` (3) still goes to `DurationModel`. Two settings, because the backtest favoured 10 for speeds and found no gain for durations (193 vs 192 min).

**4. `min_samples` counts samples, not weight.**
`has_history` stays `len(samples) >= min_samples`. Old history still beats the plan-based fallback (9 kn default), and the weights only shape the distribution.

**5. Remove `pool()`; keep `vessel_of()`.**
- `pool()`, `Pool`, `SAME_VESSEL`, `ALL_SHIPS`, `history_pool`, `n_same_vessel` and `Model.vessel_weight` are deleted.
- `vessel_of()` and `Config.current_vessel` stay, for the summary's `vessel` field.
- `backtest_cruise()` no longer computes a vessel.

**6. `vessel_weight` tolerated with a warning.**
`Model` keeps `vessel_weight: float | None = Field(None, exclude=True)`. A model validator logs `"[model] vessel_weight is no longer used; history is weighted by age (recency_half_life_y)"` when it is set. A ship box with an old `aibol.toml` must not fail to start at sea. The field can go in a later release.

**7. Summary fields.**
The transit and `tow_speed` summaries replace `history_pool` and `n_same_vessel` with:
- `half_life_y`
- `n_eff_past`: Kish effective sample size `(Σw)² / Σw²` over past samples, rounded to 0.1
- `current_share`: current weight over total weight, rounded to 0.01

`model_lines()` prints them as `…, n 448, eff. past 61.3, current 21%`.

**8. Backtest ages from the replay time.**
`backtest_cruise()` calls `recency_weights(starts, t, half_life)` at each replay step `t`.
- Cruises after the replayed one stay in history with age 0, so weight 1. This matches the prototype backtest these numbers came from.
- Excluding later cruises would be stricter and is left as an option to try (Open Questions).

## Backtest

Leave-one-out over the 27 cached NES-LTER cruises, a prediction every 4 h, 200 runs each, 16,560 outcomes per variant. The scratch scripts were not committed; the numbers are recorded here.

| Variant | Median abs error | Bias | P10–P90 coverage |
|---|---|---|---|
| Current: same-vessel pool, cw 3 | 232 min | +40 | 60% |
| Half-life 2 y, same-vessel | 215 | +28 | 62% |
| Half-life 1 y, same-vessel | 199 | +13 | 63% |
| Half-life 1 y, all ships, cw 3 | 195 | −2 | 65% |
| **Half-life 1 y, all ships, cw 10** | **192** | **+1** | **65%** |
| Half-life 1 y, all ships, cw 30 | 198 | +6 | 63% |
| Fixed current share n/(n+k), k = 10 | 195 | +12 | 64% |
| Half-life 1 y + durations also aged | 196 | −3 | 65% |
| Fixed start-up time per leg (no recency) | 233 | +40 | 60% |

By ship (current → chosen):
- Endeavor 206 → 165 min
- Armstrong 188 → 191 min
- Sharp 501 → 290 min
- Atlantis 466 → 380 min
- Atlantic Explorer (ae) 457 → 360 min

## Risks / Trade-offs

- **The half-life and weight were tuned on the same 27 cruises they are judged on.** → The trend across 4, 2, 1 and 0.5 years and across weights 3, 10 and 30 is smooth, not a single lucky point. Both are settings, and the backtest can be re-run as cruises are added.
- **Cruises with little recent history (2018–21) get about 10 min worse.** → New cruises always have recent history, so this affects replays, not live use.
- **After a long gap between cruises, all past weights shrink together, so the current cruise's share rises faster.** → The share is reported in the summary, and the backtest included cruises after gaps.
- **Old cruises with odd data still count, just less.** → The effective sample size in the summary shows how much history is really in use.

## Migration Plan

- Add `recency_half_life_y = 1` and `current_transit_weight = 10` under `[model]` in `aibol.example.toml`, and remove `vessel_weight`. Existing `aibol.toml` files get the defaults; one that still sets `vessel_weight` loads with a warning.
- No cache rebuild. On the box: pull, `sudo deploy/install.sh`, restart.
- Rollback: revert the code. `vessel_weight` in a settings file works again.

## Open Questions

- Whether to exclude cruises that started after the replay time from backtest history. It is stricter and would show live-like performance for early cruises. It changes no live prediction, and can be tried with the backtest after this lands.
