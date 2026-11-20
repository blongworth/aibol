# Spec Delta

## Purpose

Produces the predicted schedule of remaining cruise events from the current state, the upcoming events list, and the duration models, with uncertainty shown only when the data support it.

## ADDED Requirements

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
