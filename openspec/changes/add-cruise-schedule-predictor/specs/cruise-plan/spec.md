# Spec Delta

## Purpose

Holds the ordered list of upcoming events (station and activity) that the predictor works through, supplied and kept up to date by the user.

## ADDED Requirements

### Requirement: Upcoming events list
The system SHALL read upcoming events from a user-supplied CSV file in visit order. Each row SHALL have a `station` and an `event`. A row MAY also have `id`, `latitude`, `longitude`, `duration_min`, `status`, `expected_start`, and `notes`. A row's `id` SHALL identify it in predictions and accuracy records regardless of its position; rows without one SHALL be identified by row number, and two rows SHALL NOT share an id. Consecutive rows with the same station SHALL form one station visit.

#### Scenario: Minimal list
- **WHEN** the file has rows `L4,CTD`, `L4,Bongo`, `L5,CTD`
- **THEN** the plan has a visit to L4 with CTD then Bongo, followed by a visit to L5 with CTD

#### Scenario: Station revisited
- **WHEN** rows for L5 appear, then rows for L6, then rows for L5 again
- **THEN** the plan has two separate visits to L5, in that order

### Requirement: Expected start times
A row MAY give an `expected_start`: the user's own estimate of when that activity will start, as an ISO 8601 date and time. A time with no UTC offset SHALL be read in the display time zone. An `expected_start` that cannot be read SHALL be a validation error for that row.

#### Scenario: Local time
- **WHEN** a row has `expected_start` `2026-11-20 22:00` and the display time zone is America/New_York
- **THEN** the row's expected start is 2026-11-21 03:00 UTC

#### Scenario: Unreadable time
- **WHEN** a row has `expected_start` `tonight`
- **THEN** loading reports an error naming that row and the last valid list stays in use

### Requirement: Resolve station names
The system SHALL match station names to the NES-LTER station list (for example L1–L11, MVCO, u/d stations), ignoring case, and use its coordinates when the row gives none. A station not on the list SHALL have coordinates in the row. When given coordinates differ from the station list by more than a set distance, the system SHALL keep the given coordinates and report the difference.

#### Scenario: Known station
- **WHEN** a row names station "l5" without coordinates
- **THEN** the row is resolved to station L5 with the station list coordinates

#### Scenario: Unknown station without coordinates
- **WHEN** a row names a station that is not on the station list and gives no coordinates
- **THEN** loading the list fails with an error naming the row and the station

#### Scenario: Conflicting coordinates
- **WHEN** a row's coordinates for a known station are more than the set distance from the station list position
- **THEN** the row's coordinates are used and the difference is reported

### Requirement: Resolve event names
The system SHALL map each row's event to a canonical activity using the same name-mapping table as the event log. An event not in the table SHALL be kept unchanged, reported, and given a duration only from its own `duration_min`.

#### Scenario: Known event
- **WHEN** a row's event is "ring net"
- **THEN** it is mapped to the canonical Ring Net activity

#### Scenario: Unknown event
- **WHEN** a row's event is "Glider recovery" and it is not in the mapping table
- **THEN** the event is kept as written, reported as unmapped, and uses its `duration_min` if one is given

### Requirement: Validate on load
The system SHALL validate the list each time it is loaded and report every problem with its row number. It SHALL NOT guess values for invalid rows.

#### Scenario: Invalid duration
- **WHEN** a row has `duration_min` of -30
- **THEN** loading the list fails with a message naming the row number and the `duration_min` field

#### Scenario: Missing required field
- **WHEN** a row has a station but no event
- **THEN** loading the list fails with a message naming the row number and the missing field

### Requirement: Reload on change
The system SHALL detect when the list file changes and make a new prediction within a few seconds (`run.plan_check_s`, default 2 s), without waiting for the next poll of the other sources. If the new file is invalid, the system SHALL keep using the last valid list and show the errors in the output.

#### Scenario: Station added
- **WHEN** the user adds rows for a new station and saves the file
- **THEN** the next schedule includes that station in the new position

#### Scenario: Rows reordered
- **WHEN** rows with ids are moved to a different position and the file is saved
- **THEN** the next schedule has the same ids for those rows, in the new order

#### Scenario: Invalid edit
- **WHEN** the user saves the file with an invalid row
- **THEN** the previous valid list stays in use and the output shows the row errors

### Requirement: Completed and skipped events
The system SHALL mark a row done when it matches a logged activity at the same station, matching in list order. A `status` of `done` or `skip` SHALL take priority over matching. Prediction SHALL start at the first row that is neither done nor skipped.

#### Scenario: Matched from event log
- **WHEN** the event log has a completed CTD at L4 and the first row is `L4,CTD`
- **THEN** that row is marked done and prediction starts at the next row

#### Scenario: Skipped station
- **WHEN** the user sets `status` to `skip` for every row at L7
- **THEN** L7 and its activities are left out of the predicted schedule
