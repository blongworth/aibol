# Spec Delta

## ADDED Requirements

### Requirement: Tows take ship time
The system SHALL predict a tow as blocking work: no other event SHALL start between its deployment and the end of its recovery. The tow's predicted start SHALL be its deployment time and its predicted end the end of its recovery allowance.

#### Scenario: Station after a tow
- **WHEN** the plan has a tow of 480 minutes in the water with 30-minute allowances, deployed at 13:00, then a CTD at L2
- **THEN** the tow is predicted to end at 22:00 and the transit to L2 starts no earlier than 22:00

### Requirement: Ship position after a tow
After a tow, the prediction SHALL continue from the tow's end position: the next transit SHALL be measured from the end station, or from the start station when the tow has none.

#### Scenario: Transit after a transect tow
- **WHEN** a tow runs from L1.5 to L4.5 and the next row is at L2
- **THEN** the transit to L2 is measured from L4.5, not from L1.5

#### Scenario: Next station is the end station
- **WHEN** a tow runs from L11 to L6 and the next row is at L6
- **THEN** no transit time is added before the L6 work

### Requirement: Tow handling time
A visit that ends with a tow SHALL use the tow's deployment and recovery allowances in place of the station overhead after its last activity. A visit that is only a tow SHALL use the deployment allowance in place of the station approach.

#### Scenario: Tow-only visit
- **WHEN** a visit consists of one tow with a 30-minute deployment allowance
- **THEN** deployment starts on arrival at the start station and the tow starts 30 minutes later, with no separate approach time

### Requirement: Tow in progress prediction
For a tow in progress, the system SHALL predict the remaining time in the water as its `duration_min` minus the time elapsed when a duration is planned, otherwise as the distance from the ship's current position to the end station at a tow speed drawn from the distribution, never less than zero, followed by the recovery allowance.

#### Scenario: Planned tow running
- **WHEN** a tow with duration_min 480 was deployed 300 minutes ago and has a 30-minute recovery allowance
- **THEN** its predicted end is 210 minutes from now, and later events follow it

#### Scenario: Tow past its planned length
- **WHEN** a tow with duration_min 480 was deployed 500 minutes ago
- **THEN** its predicted end is the recovery allowance from now, never in the past
