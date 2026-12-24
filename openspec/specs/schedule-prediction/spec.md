# schedule-prediction Specification

## Purpose

Produces the predicted schedule of remaining cruise events from the current state, the upcoming events list, and the duration models, with uncertainty shown only when the data support it.

## Requirements

### Requirement: Predicted schedule
The system SHALL predict a start and end time in UTC for each remaining station arrival, activity, and departure in list order, skipping events marked done or skipped. Predictions SHALL start from the current state: either the activity in progress or the transit to the next station.

#### Scenario: Mid-transit
- **WHEN** the ship is in transit to L6 with two more stations planned after it
- **THEN** the schedule gives arrival, activity, and departure times for L6 and both later stations, in list order

#### Scenario: Activity running long
- **WHEN** a CTD cast has been in progress longer than its median duration
- **THEN** its predicted end is no earlier than the current time, and all later events shift to match

### Requirement: Point estimate
Each predicted time SHALL have a point estimate equal to the median of the simulated times.

#### Scenario: Point estimate
- **WHEN** a schedule is produced
- **THEN** every predicted event has a point estimate for its start and end

### Requirement: Gated uncertainty interval
The system SHALL report a P10–P90 interval for a predicted time only when every duration it depends on comes from history with at least the set minimum sample size, and the ship state and event log are not stale. Otherwise the interval SHALL be left out and the time labelled with the reason.

#### Scenario: Interval shown
- **WHEN** every activity and transit before an event has enough history and the inputs are fresh
- **THEN** the event shows P10 and P90 times around its point estimate

#### Scenario: Interval suppressed
- **WHEN** an earlier activity in the sequence uses a planned duration from the events list
- **THEN** that event and every later event show only point estimates, labelled "plan-based"

#### Scenario: Manual time upstream
- **WHEN** an earlier activity's time was moved by a manual expected start
- **THEN** that event and every later event show only point estimates, labelled "manual"

#### Scenario: Stale inputs
- **WHEN** the ship state is stale
- **THEN** intervals are left out and each time is labelled as based on stale data

### Requirement: Manual expected start times
When a pending row has an `expected_start`, the system SHALL blend it with the model's time for that activity. The user's weight SHALL be 1 at a lead time of at least 12 h (configurable) and fall linearly to 0 at 2 h (configurable); lead time is the later of the two times. An activity SHALL NOT start before the end of the work before it. Later events SHALL follow from the blended time.

#### Scenario: Far ahead
- **WHEN** the user expects an activity in 20 h and the model predicts 15 h
- **THEN** the predicted start is 20 h from now, labelled "manual", and later events move with it

#### Scenario: Closer
- **WHEN** the user expects an activity in 7 h and the model predicts 5 h
- **THEN** the predicted start is 6 h from now (weight 0.5)

#### Scenario: Close
- **WHEN** the user's time and the model's time are both less than 2 h away
- **THEN** the model's time is used with its interval, as if no time had been entered

#### Scenario: Earlier than possible
- **WHEN** the user's time is before the model's earliest possible start for that activity
- **THEN** the model's time is used and a note says the entered time is earlier than the model allows

### Requirement: Manual time labelling
An event whose time depends on a manual time with weight above 0 SHALL show no interval and SHALL be labelled "manual". The activity with the manual time SHALL report the weight used and the time the user entered.

#### Scenario: Weight reported
- **WHEN** an activity's expected start was used with weight 0.5
- **THEN** its entry in the schedule data has the entered time, weight 0.5 and label "manual"

### Requirement: Refresh on new data
The system SHALL produce a new schedule when a new event is logged, and at a set interval (default 5 minutes) otherwise. Each schedule SHALL record the time it was made and the time of each input it used.

#### Scenario: New event logged
- **WHEN** a "recover" event is logged
- **THEN** a new schedule is produced within one refresh interval, and it reflects the completed activity

### Requirement: Prediction record and accuracy check
The system SHALL save each schedule it publishes. It SHALL compare saved predictions with actual event times and report the median absolute error and the share of actual times that fell inside the P10–P90 interval.

#### Scenario: Accuracy report
- **WHEN** an event that was predicted earlier has actually happened
- **THEN** the accuracy report includes its prediction error and whether it fell inside the interval

### Requirement: Backtest
The system SHALL replay a past cruise from its event log and track. At set times it SHALL predict the rest of the schedule using only data available up to that time, and report error and interval coverage.

#### Scenario: Interval calibration
- **WHEN** a backtest is run on a past cruise
- **THEN** it reports how often actual times fell inside the P10–P90 interval, by how far ahead the prediction was made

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

### Requirement: Backtest ages history from the replay time
`aibol backtest <cruise>` SHALL measure each past cruise's age from the replay time, not from the current date, when it weights transit and tow speed history. Cruises other than the replayed one SHALL be used as history whether they started before or after it. A cruise starting after the replay time SHALL get age 0.

#### Scenario: Replaying a 2024 cruise
- **WHEN** `aibol backtest en712` replays February 2024 with a 1-year half-life
- **THEN** a cruise from February 2023 is weighted about 0.5, the same as a live prediction would have weighted it then

#### Scenario: Later cruise in a replay
- **WHEN** the replay time is before a past cruise's start
- **THEN** that cruise's samples are weighted 1
