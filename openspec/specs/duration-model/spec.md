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

### Requirement: Vessel of each cruise
The system SHALL take a past cruise's vessel from the letters that start its cruise id, ignoring case (`ar104` is `ar`, `EN727` is `en`, `hrs2303` is `hrs`). The current cruise's vessel SHALL be the `vessel` setting, or, when that is empty, the letters that start the `cruise` setting.

#### Scenario: Vessel from the settings
- **WHEN** the settings give `cruise = "ar106"` and `vessel = "ar"`
- **THEN** the current vessel is `ar`, and past cruises ar88 and ar104 are on the same vessel while en727 is not

#### Scenario: Vessel from the cruise id
- **WHEN** the settings give `cruise = "en760"` and no vessel
- **THEN** the current vessel is `en`

#### Scenario: No vessel known
- **WHEN** neither `vessel` nor `cruise` is set
- **THEN** every distribution uses all ships with equal weight, as before this change

### Requirement: Durations not weighted by vessel
Activity durations, station approach and station overhead SHALL use samples from all ships, unweighted by vessel.

#### Scenario: Ring Net from all ships
- **WHEN** the current vessel is `ar`, and past cruises give 5 Armstrong and 7 Endeavor Ring Net samples
- **THEN** the Ring Net distribution uses all 12 samples, each weighted 1

### Requirement: Same-vessel history
The transit speed distribution and the tow speed distribution SHALL use only past cruises on the current vessel, plus the current cruise, when those give at least `min_samples` usable samples.

#### Scenario: Enough Armstrong transits
- **WHEN** the current vessel is `ar` and past Armstrong cruises give 90 usable transit legs
- **THEN** the transit speed distribution uses only those legs and the current cruise's legs, and no Endeavor legs

#### Scenario: Current cruise counts toward the minimum
- **WHEN** past Armstrong cruises give 3 usable tows, the current cruise gives 2, and `min_samples` is 5
- **THEN** the tow speed distribution uses those 5 tows only

### Requirement: Vessel weighting when all ships are needed
When the current vessel's samples are fewer than `min_samples`, the distribution SHALL use samples from all ships. Each sample SHALL be weighted `vessel_weight` (setting, default 2) when from a past cruise on the current vessel, 1 when from another ship, and `current_weight` when from the current cruise.

#### Scenario: Few same-vessel samples
- **WHEN** past Armstrong cruises give 2 usable tows, Endeavor cruises give 7, there are no current tows, and `min_samples` is 5
- **THEN** the tow speed distribution uses all 9 tows, with the 2 Armstrong tows weighted 2 and the Endeavor tows weighted 1

### Requirement: Reporting the history used
The model summary SHALL report, for the transit and tow speed distributions, whether it used the same vessel or all ships, and how many of its samples are from past cruises on the current vessel.

#### Scenario: Summary in the schedule data file
- **WHEN** transit speed uses Armstrong legs only and tow speed uses all ships
- **THEN** the model summary shows transit as "same vessel" with its Armstrong count, and tow speed as "all ships" with its Armstrong count
