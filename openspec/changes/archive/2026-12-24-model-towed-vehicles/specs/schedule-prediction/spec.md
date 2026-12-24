# Spec Delta

## ADDED Requirements

### Requirement: Tows take ship time
The system SHALL predict a tow as blocking work: no other event SHALL start between its deployment and the end of its recovery. The tow's predicted start SHALL be its deployment time and its predicted end the end of its recovery allowance.

#### Scenario: Station after a tow
- **WHEN** the plan has a tow of 480 minutes in the water with 30-minute allowances, deployed at 13:00, then a CTD at L2
- **THEN** the tow is predicted to end at 22:00 and the transit to L2 starts no earlier than 22:00

### Requirement: Ship position after a tow
After a tow, the next transit SHALL be measured from the tow's end position: the end station when the tow reaches it; otherwise the point along the line from start to end station at the distance covered (tow speed × time in the water); the start station when the tow has no end station.

#### Scenario: Transit after a transect tow
- **WHEN** a tow runs from L1.5 to L4.5 and the next row is at L2
- **THEN** the transit to L2 is measured from L4.5, not from L1.5

#### Scenario: Tow stopped on time short of its end station
- **WHEN** a tow from L8 toward L1 stops at its end time after covering 40 nm of the 63 nm line, and the next row is at L3
- **THEN** the transit to L3 is measured from the point 40 nm from L8 toward L1

#### Scenario: Next station is the end station
- **WHEN** a tow runs from L11 to L6 and the next row is at L6
- **THEN** no transit time is added before the L6 work

### Requirement: Tow handling time
A visit that ends with a tow SHALL use the tow's deployment and recovery allowances in place of the station overhead after its last activity. A visit that is only a tow SHALL use the deployment allowance in place of the station approach.

#### Scenario: Tow-only visit
- **WHEN** a visit consists of one tow with a 30-minute deployment allowance
- **THEN** deployment starts on arrival at the start station and the tow starts 30 minutes later, with no separate approach time

### Requirement: Tow in progress prediction
For a tow in progress, the system SHALL predict the remaining time in the water as the time to its first end condition from now: the distance from the ship's current position to the end station at a drawn tow speed, `end_time` minus now, and `duration_min` minus the time elapsed; never less than zero. The recovery allowance SHALL follow.

#### Scenario: Planned tow running
- **WHEN** a tow with duration_min 480 was deployed 300 minutes ago and has a 30-minute recovery allowance
- **THEN** its predicted end is 210 minutes from now, and later events follow it

#### Scenario: End time comes first
- **WHEN** a tow toward L1 with end_time 20:00 is under way at 17:00, the ship is 30 nm from L1 and the tow speed median is 4.4 kn
- **THEN** its predicted end of time in the water is 20:00, before it would reach L1, and recovery follows

#### Scenario: Tow past its planned length
- **WHEN** a tow with duration_min 480 was deployed 500 minutes ago
- **THEN** its predicted end is the recovery allowance from now, never in the past
