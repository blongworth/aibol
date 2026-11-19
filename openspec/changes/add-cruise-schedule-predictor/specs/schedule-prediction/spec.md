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

#### Scenario: Stale inputs
- **WHEN** the ship state is stale
- **THEN** intervals are left out and each time is labelled as based on stale data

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
