# Spec Delta

## ADDED Requirements

### Requirement: Start from the planned departure
While the Depart row is pending, the predicted schedule SHALL start at the planned departure, or at the current time if the planned departure has passed, with the first transit measured from the port. The planned departure SHALL be used as given and SHALL NOT change the basis of later events.

#### Scenario: Before sailing
- **WHEN** it is 2 January, the Depart row is pending with a planned departure of 08:00 on 3 January, and the first station is L1
- **THEN** the predicted arrival at L1 is 08:00 on 3 January plus the transit from WHOI to L1

#### Scenario: Departure delayed
- **WHEN** the planned departure was an hour ago and the ship is still in port
- **THEN** the schedule starts from now and a note says departure is later than planned

### Requirement: Predicted cruise end
When the list has an Arrive row, the system SHALL predict the cruise end in each simulation run as the end of the last pending event (or now, if none is left) plus the transit from the ship's position after it to the arrival port. It SHALL report the median and, under the gated-interval rules, the P10–P90 range, with the basis of the last event combined with the transit basis.

#### Scenario: Return after the last station
- **WHEN** the last event is a CTD at d1a predicted to end at 11:30 and the transit from d1a to WHOI takes a median of 3 hours
- **THEN** the predicted cruise end is about 14:30

#### Scenario: Last event is a tow
- **WHEN** the last event is a tow predicted to stop part-way toward its end station
- **THEN** the transit to port is measured from where the tow stops in each run

#### Scenario: Interval gated
- **WHEN** an event before the end has basis plan-based
- **THEN** the cruise end has no P10–P90 range and is labelled plan-based

### Requirement: Late cruise end
When the Arrive row has a planned arrival, the system SHALL report whether the predicted cruise end is later than planned, by how many minutes (median), and the share of simulation runs that end later than planned.

#### Scenario: Running late
- **WHEN** the planned arrival is 12:00 on 10 January and the predicted cruise end is 14:30 with 80% of runs after 12:00
- **THEN** the cruise end is flagged late by 150 minutes with a late share of 0.8

#### Scenario: On time
- **WHEN** the predicted cruise end is 10:00 with 5% of runs after the planned 12:00
- **THEN** the cruise end is not flagged late, and the late share 0.05 is still reported
