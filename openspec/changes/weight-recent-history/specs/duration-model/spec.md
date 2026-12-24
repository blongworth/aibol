# Spec Delta

## ADDED Requirements

### Requirement: Recency weighting of transit and tow speed
Each past cruise's transit legs and tows SHALL be weighted `0.5 ** (age / recency_half_life_y)`. Age is the time in years from that cruise's start (its first logged activity or station arrival) to the prediction time. `recency_half_life_y` is a setting, default 1, and must be greater than 0. Samples from every ship SHALL be pooled.

#### Scenario: Older cruise counts less
- **WHEN** a prediction is made on 2026-12-01, with one past cruise starting 2025-12-01 and another starting 2023-12-01, and the half-life is 1 year
- **THEN** each leg of the 2025 cruise is weighted about 0.5 and each leg of the 2023 cruise about 0.125

#### Scenario: All ships pooled
- **WHEN** the current vessel is `ar`, and past cruises give 90 Armstrong and 270 Endeavor transit legs
- **THEN** the transit speed distribution uses all 360 legs, each weighted by its cruise's age only

#### Scenario: Minimum samples counts samples, not weight
- **WHEN** past cruises give 6 usable tows, all from cruises over 4 years old, and `min_samples` is 5
- **THEN** the tow speed distribution is history-based, even though its total past weight is under 1

### Requirement: Current-cruise weight for transit and tow speed
The current cruise's transit legs and tows SHALL be weighted `current_transit_weight` (setting, default 10, greater than 0). They SHALL NOT be reduced for age.

#### Scenario: Current legs outweigh old ones
- **WHEN** the current cruise has 4 transit legs and `current_transit_weight` is 10
- **THEN** each of those legs is weighted 10

### Requirement: Durations not weighted by age or vessel
Activity durations, station approach and station overhead SHALL use samples from all ships and all past cruises with weight 1, and current-cruise samples with weight `current_weight` (default 3).

#### Scenario: Ring Net unchanged by age
- **WHEN** past cruises from 2018 and 2025 each give 6 Ring Net samples, and the current cruise gives 2
- **THEN** the Ring Net distribution weights the 12 past samples 1 each and the 2 current samples 3 each

### Requirement: Reporting recency weighting
For the transit and tow speed distributions, the model summary SHALL report:
- the half-life used
- the effective number of past samples, `(Σw)² / Σw²` over past samples
- the share of total weight from the current cruise

The summary SHALL also show the current vessel, when known, as information only.

#### Scenario: Summary in the schedule data file
- **WHEN** transit speed uses 440 past legs and 8 current legs, with a 1-year half-life
- **THEN** the model summary's transit entry shows half-life 1, the effective past sample count, the current cruise's share of weight, and the legs counts as before

#### Scenario: Run once prints the weighting
- **WHEN** `aibol run --once` runs
- **THEN** the transit and tow speed model lines show the half-life, the effective past sample count and the current cruise's share

### Requirement: Retired vessel weight setting
A settings file that sets `[model] vessel_weight` SHALL still load. The value SHALL be ignored, and a warning SHALL say it is no longer used.

#### Scenario: Old settings file
- **WHEN** `aibol.toml` contains `vessel_weight = 2` under `[model]`
- **THEN** the settings load, predictions do not depend on the value, and the log warns that `vessel_weight` is ignored

## REMOVED Requirements

### Requirement: Vessel of each cruise
**Reason**: Vessel no longer selects or weights history. Recency weighting with all ships pooled backtested better (median error 225 → 192 min, Sharp 501 → 290 min).
**Migration**: None needed. The `vessel` setting is still accepted and shown in the model summary ("Reporting recency weighting").

### Requirement: Durations not weighted by vessel
**Reason**: Replaced by "Durations not weighted by age or vessel", which also states that durations get no recency weighting.
**Migration**: None. Duration behaviour is unchanged.

### Requirement: Same-vessel history
**Reason**: Same-vessel samples were mostly the recent ones; weighting by age captures that directly and doesn't starve ships with little history.
**Migration**: Transit and tow speed use all ships with recency weights ("Recency weighting of transit and tow speed").

### Requirement: Vessel weighting when all ships are needed
**Reason**: There is no same-vessel pool to fall back from.
**Migration**: Remove `vessel_weight` from settings files. It is ignored with a warning ("Retired vessel weight setting").

### Requirement: Reporting the history used
**Reason**: `history_pool` and `n_same_vessel` describe the removed pool.
**Migration**: Read the half-life, effective past sample count and current share from the summary instead ("Reporting recency weighting").
