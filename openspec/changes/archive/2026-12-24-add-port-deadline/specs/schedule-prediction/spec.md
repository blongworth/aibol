# Spec Delta

## ADDED Requirements

### Requirement: Port arrival as a deadline
When the events list has a pending Arrive row with a planned arrival, the system SHALL also simulate the cruise with that arrival as a deadline. It SHALL do so without changing the events list or the predictions that assume the plan as written.

#### Scenario: Two predictions
- **WHEN** the full plan is predicted to reach port 11 hours after the planned arrival
- **THEN** the event times and the cruise end still assume every planned event is done, and a separate deadline prediction is reported

#### Scenario: No planned arrival
- **WHEN** the list has no Arrive row, or its Arrive row has no planned time
- **THEN** no deadline prediction is made

### Requirement: Skipping visits that do not fit
In each deadline run, a station visit SHALL be done only if, after its predicted work, the ship can still reach the arrival port by the planned arrival. A visit that does not fit SHALL be skipped, and the next visit tried from the same time and position. The visit the ship is on now, and any visit with an activity in progress, SHALL NOT be skipped.

#### Scenario: Late stations skipped, nearby one kept
- **WHEN** MVCO does not fit before the planned arrival but d1a, closer to port, still does
- **THEN** that run skips MVCO and does d1a

#### Scenario: Current visit kept
- **WHEN** the ship is on station at L2 and finishing its work there would already miss the planned arrival
- **THEN** the run finishes L2 and then skips the remaining visits

### Requirement: Chance each event is done
For each upcoming event, the deadline prediction SHALL report the share of runs in which it is done. Events done in fewer than half of the runs SHALL be reported as likely dropped.

#### Scenario: Event dropped in most runs
- **WHEN** the MVCO CTD is done in 30% of the deadline runs
- **THEN** its share is 0.3 and it is listed as likely dropped

### Requirement: Leaving for port and arriving on time
The deadline prediction SHALL report the median time the ship starts its final transit to port, the median arrival, and the share of runs arriving by the planned time. When going straight to port from now would already miss the planned arrival, it SHALL say so.

#### Scenario: Leave for port by
- **WHEN** in the deadline runs the ship leaves d1a for port at a median of 12:10 on 9 January and arrives at a median of 14:50
- **THEN** the deadline prediction gives leave for port by 12:10, arrival 14:50, and its on-time share

#### Scenario: Deadline cannot be met
- **WHEN** the transit straight to port from the ship's position would arrive after the planned arrival
- **THEN** the deadline prediction says the planned arrival cannot be met even by going straight to port
