# model-evaluation Specification

## Purpose

Lets a developer judge a change to the prediction model before it reaches a cruise. It replays past cruises, scores the full predicted distribution of every activity start, compares variants with honest uncertainty, and reports how history varies.

## Requirements

### Requirement: Replay scoring of predicted distributions
`aibol evaluate` SHALL replay history cruises the same way `aibol backtest` does, using only data available at each replay time. For every predicted start of a not-yet-started activity, it SHALL record:
- the lead time;
- the actual start;
- P10, P50 and P90;
- the error of P50;
- whether the actual start fell inside P10–P90;
- the PIT, the share of simulated runs before the actual start;
- the CRPS of the simulated runs, in minutes.

#### Scenario: Scores for each prediction
- **WHEN** a replay predicts a CTD 6 h ahead, its 200 runs span 300-420 min, and the CTD starts at 330 min
- **THEN** the record has lead 6 h, error P50 - 330, PIT equal to the share of runs under 330, and the CRPS of those runs against 330

### Requirement: Same replay as the backtest
`aibol evaluate` and `aibol backtest` SHALL share one replay loop. With the base settings, the replay times, the predictions scored and their P50 errors SHALL be identical between the two commands.

#### Scenario: Matching numbers
- **WHEN** both commands replay the same cruise with the same settings, every 4 h and 200 runs
- **THEN** every P50 error `aibol evaluate` records equals the one `aibol backtest` scores

### Requirement: Summary report
For each variant, `aibol evaluate` SHALL report, overall and by lead time (0-6, 6-12, 12-24, 24-48, over 48 h):
- the number of predictions;
- the median absolute error and the median error;
- the mean CRPS;
- P10–P90 coverage of history-based predictions;
- the share of PIT below 0.1 and above 0.9.

#### Scenario: Calibration visible
- **WHEN** 20% of actual starts fall before P10
- **THEN** the report shows 0.20 under "PIT < 0.1", against the ideal 0.10

### Requirement: Variants as setting overrides
`aibol evaluate` SHALL accept named variants, each given as `[model]` and `[thresholds]` setting overrides (e.g. `--variant station=model.station_weight=20,model.leg_weight=20`), and SHALL always include the base settings as variant `base`. An unknown setting or an invalid value SHALL fail before any replay, naming it.

#### Scenario: Unknown setting
- **WHEN** a variant sets `model.station_wieght=20`
- **THEN** the command exits with an error naming `model.station_wieght`, before replaying anything

### Requirement: Paired comparison with uncertainty
For each variant other than `base`, `aibol evaluate` SHALL report against `base`:
- the mean CRPS difference, with a 90% interval from a bootstrap that resamples cruises (each cruise weighted by its number of predictions, fixed seed);
- the number of cruises whose mean CRPS improved.

#### Scenario: Reproducible interval
- **WHEN** the same evaluation is run twice
- **THEN** the bootstrap intervals are identical

### Requirement: Held-out split
With `--holdout-since DATE`, `aibol evaluate` SHALL report the summary and the paired comparison separately for cruises that started before DATE and for cruises that started on or after it.

#### Scenario: Tune early, test late
- **WHEN** `--holdout-since 2025-01-01` is given
- **THEN** the report has one block for cruises starting before 2025 and one for cruises starting in 2025 or later

### Requirement: Saved predictions
`aibol evaluate --out DIR` SHALL write one parquet file per variant to DIR, with one row per scored prediction. Each row SHALL carry the cruise, replay time, row, activity, station, basis, lead time and the recorded scores.

#### Scenario: Files per variant
- **WHEN** variants `base` and `station` are evaluated with `--out eval`
- **THEN** `eval/base.parquet` and `eval/station.parquet` exist with the same rows in the same order

### Requirement: History diagnostics
`aibol model-diagnostics` SHALL report, from the history cache:
- for log transit speed: the between-group and within-group standard deviations and the intraclass correlation, grouping by cruise and by leg (from, to);
- the same for log duration of each activity type with enough samples, grouping by cruise and by station;
- the lag-1 correlation of within-cruise residuals, in time order.

#### Scenario: Station effect visible
- **WHEN** CTD durations differ mostly between stations
- **THEN** the CTD row shows a larger intraclass correlation by station than by cruise
