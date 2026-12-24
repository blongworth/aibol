# Spec Delta

## ADDED Requirements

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
