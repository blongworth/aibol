# duration-model Specification

## Purpose

Estimates how long each activity and each transit between stations will take, as distributions with known sample sizes, so predictions can carry honest uncertainty.

## Requirements

### Requirement: Activity duration distributions
The system SHALL estimate the duration of each canonical activity type as an empirical distribution in minutes. It SHALL record the sample size and the cruises the samples came from. Activities with an inferred end SHALL be counted separately from those with a logged end.

#### Scenario: Enough history
- **WHEN** 40 past Bongo Net activities with logged ends exist
- **THEN** the Bongo Net distribution has sample size 40 and reports its median, P10, and P90 in minutes

### Requirement: Current cruise weighting
The system SHALL combine the current cruise's completed activities with the historical samples, giving current-cruise samples a set extra weight. The effect of that weight SHALL be reported.

#### Scenario: Current cruise runs long
- **WHEN** the current cruise's CTD casts are consistently longer than the historical median
- **THEN** the combined CTD median moves toward the current cruise values, and the current-cruise sample count is reported

### Requirement: Outlier handling
The system SHALL flag durations outside physical limits (zero, negative, or longer than a set maximum per activity type) and leave them out of distributions. Each excluded sample SHALL be listed with its reason.

#### Scenario: Negative duration
- **WHEN** a logged recover time is earlier than its deploy time
- **THEN** that sample is left out and listed as invalid with both times

### Requirement: Planned duration fallback
The system SHALL use the planned duration given in the upcoming events list for an activity type whose sample size is below a set minimum (default 5). Such estimates SHALL be marked plan-based. If there is no planned duration either, the activity SHALL be marked as having no estimate.

#### Scenario: New activity type
- **WHEN** an activity type has 2 samples and the events list gives 90 minutes
- **THEN** the estimate is 90 minutes and is marked plan-based

#### Scenario: No information
- **WHEN** an activity type has no samples and no planned duration
- **THEN** the activity is marked as having no estimate and is listed in the output

### Requirement: Transit time
The system SHALL estimate transit time between two points as great-circle distance in nautical miles divided by speed in knots. The speed distribution SHALL come from transit legs in the current and past cruises, and the current smoothed speed SHALL be used for the leg in progress.

#### Scenario: Next leg
- **WHEN** the ship is 24 nm from the next station and the smoothed speed is 10 kn
- **THEN** the median transit estimate is 144 minutes

#### Scenario: Ship stopped
- **WHEN** the ship is between stations and its smoothed speed is below a set threshold
- **THEN** the transit estimate uses the transit speed distribution, not the current speed, and the output notes that the ship is stopped

### Requirement: Tow speed distribution
The system SHALL estimate tow speed in knots as an empirical distribution: each complete past or current tow's start-to-end distance divided by its time in the water, with current-cruise tows weighted like other current samples. It SHALL record the sample size.

#### Scenario: Enough tows
- **WHEN** 90 usable past tows exist with a median of 25.6 nm over 5.8 hours
- **THEN** the tow speed distribution has sample size 90 and a median near 4.4 kn

### Requirement: Excluded tows
A tow SHALL be left out of the tow speed distribution when it has no start or end position, lasts less than a set minimum time, covers less than a set minimum distance, or implies a speed outside the plausible range. Each excluded tow SHALL be listed with its reason.

#### Scenario: Tow that went nowhere
- **WHEN** a past tow lasted 98 hours and ended 1.3 nm from where it started
- **THEN** it is left out of the tow speed distribution and listed as too short a distance for a transect tow

#### Scenario: Missing position
- **WHEN** a past tow's recover event has no position
- **THEN** it is left out and listed as missing an end position

### Requirement: Tow time in the water
The system SHALL estimate a tow's time in the water as the time to its first end condition: the start-to-end distance at a tow speed drawn from the tow speed distribution, `end_time` minus deployment (never below zero), and `duration_min`. Its basis SHALL be the weakest of the conditions given: history for distance (with enough samples), manual for an end time, plan-based for a planned length.

#### Scenario: Ends at a station
- **WHEN** a tow from L11 to L6 (about 35 nm) has no end time or planned length and the tow speed median is 4.4 kn
- **THEN** its median time in the water is about 480 minutes and is marked history

#### Scenario: Time limit reached first
- **WHEN** a tow from L8 toward L1 (about 63 nm) is deployed at 06:00 with end_time 20:00 and the tow speed median is 4.4 kn
- **THEN** its median time in the water is 840 minutes, because at that speed the time limit comes before reaching L1, and it is marked manual

#### Scenario: Station reached first
- **WHEN** a tow from L11 to L6 (about 35 nm) has duration_min 600 and the tow speed median is 4.4 kn
- **THEN** its median time in the water is about 480 minutes, because it reaches L6 before its planned length, and it is marked plan-based

#### Scenario: Deployed after its end time
- **WHEN** a tow with end_time 20:00 is predicted to deploy at 21:00
- **THEN** its time in the water is 0 minutes and the output notes that deployment comes after the planned end time

#### Scenario: No end condition
- **WHEN** a tow has no end station, no end_time and no duration_min
- **THEN** its time in the water has no estimate

### Requirement: Deployment and recovery allowances
Each tow activity in the mapping table SHALL have a deployment allowance and a recovery allowance in minutes, added before and after its time in the water. The allowances SHALL be reported with the estimate and SHALL NOT change its basis.

#### Scenario: Default allowances
- **WHEN** Sting Ray has a 30-minute deployment and a 30-minute recovery allowance and a tow's time in the water is 480 minutes
- **THEN** the tow is budgeted 540 minutes of ship time

### Requirement: Transit legs exclude tows
A station-to-station leg during which a tow took place SHALL NOT be used as a transit speed sample. The number of legs left out for this reason SHALL be reported.

#### Scenario: Leg containing a tow
- **WHEN** the ship left L11, towed to L6 and then started work at L6
- **THEN** the L11 to L6 leg is not a transit sample, and it is counted among legs left out for containing a tow

### Requirement: Tows are not activity-duration samples
Tows SHALL NOT be used as samples in the activity duration distributions, and the maximum-duration outlier limit SHALL NOT apply to them.

#### Scenario: Long tow
- **WHEN** a past Sting Ray tow lasted 13.4 hours
- **THEN** it is not listed as an activity-duration outlier, and it is used in the tow speed distribution if it passes the tow checks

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

### Requirement: Station-aware duration weighting
When predicting an activity at a known station, the system SHALL multiply the weight of each duration sample logged at that same station by `station_weight` (a `[model]` setting, default 1, at least 1). Other samples, the sample count and the history/plan-based/no-estimate basis SHALL be unchanged. Summaries not tied to a station SHALL use the unmultiplied weights.

#### Scenario: Default leaves predictions unchanged
- **WHEN** `station_weight` is 1
- **THEN** every predicted time is identical to a prediction made without station weighting, for the same inputs and seed

#### Scenario: Same-station samples count more
- **WHEN** `station_weight` is 20 and the CTD history has 10 casts at L11 and 100 elsewhere
- **THEN** a CTD predicted at L11 draws an L11 cast with probability 200/300, and a CTD at a station with no history draws from all 110 casts equally

### Requirement: Leg-aware transit weighting
When predicting a transit leg whose start and end stations are known, the system SHALL multiply the weight of each past or current leg between the same two stations, in the same direction, by `leg_weight` (a `[model]` setting, default 1, at least 1). For the leg in progress, the current speed SHALL scale draws relative to the median of this weighted distribution.

#### Scenario: Default leaves predictions unchanged
- **WHEN** `leg_weight` is 1
- **THEN** every predicted time is identical to a prediction made without leg weighting, for the same inputs and seed

#### Scenario: Same leg counts more
- **WHEN** `leg_weight` is 20 and history has 4 legs from L4 to L5 among 400 legs
- **THEN** a predicted L4-to-L5 leg draws one of those 4 legs with probability 80/476

#### Scenario: Leg start unknown
- **WHEN** the ship is in transit and not at a station, so the leg's start station is unknown
- **THEN** the leg uses the unmultiplied distribution

### Requirement: Reporting station and leg weighting
`schedule.json` (`model`) and `aibol run --once` SHALL show `station_weight` and `leg_weight` when either is not 1.

#### Scenario: Weighting on
- **WHEN** `station_weight` is 20
- **THEN** the model summary in `schedule.json` includes `station_weight: 20`
