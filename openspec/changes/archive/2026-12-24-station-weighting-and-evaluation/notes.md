# Notes

## Baselines (before any code change)

- `tests/data/backtest_en727_golden.json`: 258 outcomes from `backtest_cruise` on the EN727 fixture (every 6 h, 50 runs, no history).
- 27-cruise backtest dump (every 4 h, 200 runs): 16,560 rows, median |error| 191.9 min. Identical to the research baseline.

## 5.2: `aibol evaluate` reproduces the research table

`aibol evaluate --variant station=model.station_weight=20,model.leg_weight=20` (AR106 folder, all 27 cruises, 19 s on 10 cores):

| Variant | n | Median error | CRPS | Coverage | PIT < 0.1 | PIT > 0.9 |
|---|---|---|---|---|---|---|
| base | 16,560 | 191.9 | 309.8 | 0.67 | 0.20 | 0.14 |
| station | 16,560 | 186.7 | 307.0 | 0.66 | 0.21 | 0.14 |

- **Station against base:** −2.8 CRPS (90% interval −5.2 to −0.6), better on 18 of 27 cruises.
- **Match with the research:** these numbers equal the research harness's (191.9 / 309.8 / 0.673 and 186.7 / 307.0). The bootstrap interval differs a little from the research script's (−5.9 to −0.1) because the resampling differs; the conclusion is the same.

## 5.3: Held-out decision run

`aibol evaluate --holdout-since 2025-01-01` with both weights set to 5, 20 and 50.

**Tuning block (19 cruises before 2025):**

| Variant | Median error | CRPS | Coverage | Change in CRPS vs base, 90% interval | Cruises better |
|---|---|---|---|---|---|
| base | 217.4 | 345.4 | 0.65 | — | — |
| ×5 | 215.4 | 343.8 | 0.65 | −1.5 (−2.7 to −0.4) | 13/19 |
| ×20 | 214.5 | 341.7 | 0.65 | −3.6 (−6.6 to −0.8) | 14/19 |
| ×50 | 210.9 | 340.8 | 0.63 | −4.5 (−8.0 to −1.2) | 14/19 |

Tuning picks ×50: the gain grows with the weight.

**Held-out block (8 cruises from 2025):**

| Variant | Median error | Median signed error | CRPS | Coverage | Change in CRPS vs base, 90% interval | Cruises better |
|---|---|---|---|---|---|---|
| base | 151.6 | +33.6 | 239.7 | 0.72 | — | — |
| ×5 | 149.9 | +37.0 | 239.3 | 0.71 | −0.4 (−2.6 to +1.5) | 6/8 |
| ×20 | 147.5 | +38.1 | 238.5 | 0.70 | −1.2 (−5.7 to +2.3) | 4/8 |
| ×50 | 142.1 | +41.7 | 236.1 | 0.70 | −3.6 (−9.7 to +1.0) | 5/8 |

**Does the held-out interval exclude zero? No.** For the chosen ×50 the interval is −9.7 to +1.0.

**Reading it:**
- **Same direction in both blocks:** median error and CRPS improve at every weight, more with a higher weight. Median error on held-out cruises falls by 6% at ×50.
- **Too few cruises to confirm:** with 8 held-out cruises the interval is wide and includes zero.
- **Costs:** coverage dips slightly (0.72 → 0.70), because same-station draws narrow the ranges. The positive bias grows slightly (+34 → +42 min).

**Recommendation:** leave both defaults at 1, as the change's rule requires; the held-out interval does not exclude zero.
- On the next cruise, set both weights to 20 or 50 in that cruise's `aibol.toml`, as an opt-in trial.
- After it, re-run `aibol evaluate --holdout-since 2025-01-01` with the new cruise added. Flip the defaults if the held-out interval then excludes zero.
- Pair it with the calibration change, which counters the coverage dip.
