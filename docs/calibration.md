# Calibration

How well the predicted times and their P10–P90 ranges match what actually
happened, measured by replaying past cruises (`aibol backtest`).

## Method

- History: the 27 NES-LTER cruises in the API v3 cache (built 2026-11-19).
- Each cruise is replayed with **leave-one-out**: its own data is excluded from
  the history, and at each replay time only its events and track up to that
  time are used.
- The events list for the replay is the cruise's actual sequence of station
  visits and blocking activities. The backtest therefore measures *timing*
  only. On a real cruise, plan changes add error that this does not capture.
- A prediction was made every 3 h (2000 → 300 Monte Carlo runs for speed). Each
  not-yet-started activity was scored against its actual start time:
  - error = predicted − actual (negative = predicted too early);
  - coverage = share of actual starts inside P10–P90, among predictions that
    showed a range. The target is 80%.

Reproduce: `uv run aibol backtest en727 ar99 hrs2609` (per cruise, every 2 h).

## Results (default settings: min_samples 5, current_weight 3)

Pooled over 27 cruises:

| lead time | n | median abs. error | median bias | P10–P90 coverage |
|---|---:|---:|---:|---:|
| all | 19,838 | 296 min | −97 min | **79%** |
| 0–2 h | 723 | 16 min | +3 min | 65% |
| 2–6 h | 1,284 | 71 min | +7 min | 70% |
| 6–12 h | 1,913 | 153 min | +1 min | 74% |
| 12–24 h | 3,461 | 217 min | −94 min | 80% |
| > 24 h | 12,457 | 467 min | −224 min | 81% |

Per cruise, overall coverage ranges from 47% to 97%. It is worst on cruises
with long, unplanned delays, which no model of past durations can foresee:

- hrs2303: predicted times at > 24 h ran about 25 h early (bias −1486 min).
- ae2426, at46, en706: biases of −8 to −11 h.
- ar77 and en627: the opposite; the cruise ran faster than history suggests
  (+9 h).

## Changes made during calibration

1. **Station time split into approach and remaining overhead.** All time on
   station that was not an activity (median 30 min) had been placed before the
   first activity, which made next-activity predictions 20–40 min late. The
   history shows a median of 18 min from arrival (entering the 1 nm circle) to
   the first activity, and almost none after the last one. The model now
   samples the two separately. Short-term bias fell to +3 min.
2. **Leg distance measured circle to circle.** Departure and arrival are
   observed at the 1 nm station radius, so leg speeds are now computed over
   (distance − 2 nm). Before this they were about 20% too fast.
3. **Current speed used only when the ship is in steady transit.** Right after
   recovering towed gear, the 30-minute mean speed can be 3–4 kn even though
   the ship then steams at 10 kn. The current speed now steers the leg in
   progress only when it is at or above the 25th percentile of past leg speeds.
   This raised coverage at 0–12 h by 3–4 points.

Settings tried with no meaningful effect:

| current_weight | coverage all | 0–2 h | 2–6 h | 6–12 h |
|---|---:|---:|---:|---:|
| 1 | 79% | 64% | 70% | 74% |
| 3 (default) | 79% | 65% | 70% | 74% |
| 6 | 79% | 65% | 69% | 74% |

`min_samples` has no effect at these sample sizes. Every common activity has
hundreds of past examples (CTD 660, Bongo 289, IKMT 63, legs 540+), so it only
matters for rare activities.

## What this means for the page

- Overall the ranges are about right (79% vs 80%), and the median predictions
  are unbiased up to 12 h ahead.
- **Ranges for the next ~12 hours are too narrow:** they behave more like
  P20–P80 than P10–P90 (65–74% coverage).
- Beyond 24 h the pooled coverage is right, but individual cruises can be far
  off when weather or other cruise-wide delays occur. The range does not
  include those.

Options to improve short-term ranges (not implemented; each would need a
spec change):

- widen ranges by an empirical, lead-time-dependent factor learned from these
  backtests (a simple conformal-style correction);
- model correlation between activities within a cruise, for example a
  cruise-level pace factor, instead of independent draws.
