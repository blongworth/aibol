# Spec Delta

## Purpose

Estimates how long each activity and each transit between stations will take, as distributions with known sample sizes, so predictions can carry honest uncertainty.

## ADDED Requirements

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
