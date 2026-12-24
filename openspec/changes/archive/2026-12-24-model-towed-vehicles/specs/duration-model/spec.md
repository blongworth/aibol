# Spec Delta

## ADDED Requirements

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
