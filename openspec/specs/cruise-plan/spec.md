# cruise-plan Specification

## Purpose

Holds the ordered list of upcoming events (station and activity) that the predictor works through, supplied and kept up to date by the user.

## Requirements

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

### Requirement: Tow end station
A row whose event maps to a tow activity MAY give an `end_station`: where the tow line ends, and the direction the tow runs. It SHALL be resolved like `station`: a name on the station list, or `end_latitude` and `end_longitude` for a point that is not on it. A tow with no end station SHALL stay at its start station. Rows that are not tows SHALL NOT have an end station.

#### Scenario: Tow along the transect
- **WHEN** a row has station `L1.5`, event `Stingray` and end_station `L4.5`
- **THEN** the row is a tow from L1.5 to L4.5, using the station list positions of both

#### Scenario: Tow ending at an unlisted point
- **WHEN** a tow row has end_station `T1` with end_latitude 40.5 and end_longitude -70.9, and T1 is not on the station list
- **THEN** the tow ends at 40.5, -70.9

#### Scenario: Adaptive tow
- **WHEN** a tow row at L8 has no end station
- **THEN** the tow starts and ends at L8

#### Scenario: End station on a non-tow row
- **WHEN** a CTD row has an end_station
- **THEN** loading reports an error naming that row and the last valid list stays in use

#### Scenario: Unknown end station without coordinates
- **WHEN** a tow row's end_station is not on the station list and has no end coordinates
- **THEN** loading reports an error naming that row and the end station

### Requirement: Tow end time
A tow row MAY give an `end_time`: the clock time the tow is planned to stop, read like `expected_start` (ISO 8601; no UTC offset means the display time zone). An `end_time` that cannot be read, or one on a row that is not a tow, SHALL be a validation error for that row.

#### Scenario: Tow until a set time
- **WHEN** a tow row has end_time `2027-01-04 21:00` and the display time zone is America/New_York
- **THEN** the tow is planned to stop at 2027-01-05 02:00 UTC

#### Scenario: End time on a non-tow row
- **WHEN** a Bongo row has an end_time
- **THEN** loading reports an error naming that row and the last valid list stays in use

### Requirement: Tow end conditions
A tow SHALL end at the first of its end conditions to be reached: arriving at its end station, its `end_time`, or its planned length (`duration_min` after deployment). A tow with no end condition SHALL be accepted and reported as having no estimate.

#### Scenario: Station and time both given
- **WHEN** a tow row has end_station `L1` and end_time `21:00`
- **THEN** the tow ends at L1 or at 21:00, whichever comes first

#### Scenario: Length only
- **WHEN** a tow row at L8 has duration_min 480 and no end station or end time
- **THEN** the tow ends 480 minutes after deployment

### Requirement: Tows end a station visit
A tow row SHALL be the last row of its station visit. It SHALL join the visit before it when it starts at that visit's station, and the next row SHALL start a new visit even when it names the same station.

#### Scenario: Station work, then a tow from the station
- **WHEN** the rows are `L11,CTD`, `L11,Bongo`, `L11,Stingray` (end L6), `L6,CTD`
- **THEN** the plan has a visit to L11 with CTD, Bongo and the tow, followed by a visit to L6 with CTD

#### Scenario: Same station after a tow
- **WHEN** the rows are `L8,Stingray` (no end station), `L8,CTD`
- **THEN** the plan has a visit to L8 with the tow, followed by a separate visit to L8 with CTD

### Requirement: Report tow rows
Checking the events list SHALL show each tow as start → end with the distance in nautical miles and its end conditions. When a tow has both an end station and a `duration_min`, the report SHALL show the implied tow speed and warn when it is outside the configured plausible range. A tow with no end condition SHALL be reported as having no estimate.

#### Scenario: Planned tow
- **WHEN** a tow from L1.5 to L4.5 (about 30 nm) has duration_min 480
- **THEN** the report shows the tow as L1.5 → L4.5, its distance, both end conditions, and an implied speed of about 3.8 kn

#### Scenario: Tow until a set time
- **WHEN** a tow from L8 toward L1 has end_time `2027-01-08 20:00`
- **THEN** the report shows the tow as L8 → L1, its distance, and that it ends at L1 or at 20:00, whichever comes first

#### Scenario: Implausible planned speed
- **WHEN** a tow's distance and duration_min imply 12 kn
- **THEN** the report warns that the planned tow speed is outside the plausible range

#### Scenario: Adaptive tow with no end condition
- **WHEN** a tow has no end station, no end_time and no duration_min
- **THEN** the report warns that the tow has no estimate and asks for an end time or a planned length

### Requirement: Cruise start and end rows
The events list SHALL accept a Depart row (the cruise start) and an Arrive row (the cruise end), each at a port station named like any other station. A row's `expected_start` SHALL be read as its planned departure or planned arrival. Depart and Arrive rows SHALL NOT be station visits and SHALL take no ship time of their own.

#### Scenario: Cruise with both rows
- **WHEN** the list starts with "WHOI, Depart, expected_start 2027-01-03 08:00" and ends with "WHOI, Arrive, expected_start 2027-01-10 12:00"
- **THEN** the cruise's planned start is 08:00 on 3 January and its planned end is 12:00 on 10 January (display time zone), and neither row counts as a station visit

#### Scenario: Port not in the station list
- **WHEN** a Depart row names "WHOI" with no coordinates and WHOI is not in the station list
- **THEN** loading reports that the station is not in the station list and asks for latitude and longitude, as for any other unknown station

#### Scenario: List without cruise rows
- **WHEN** the list has no Depart or Arrive row
- **THEN** it loads and is predicted exactly as before, with no cruise start or end

### Requirement: Cruise row placement
Loading SHALL reject more than one Depart or Arrive row, a Depart row that is not the first row, an Arrive row that is not the last row, and a planned arrival that is not after the planned departure. Neither row SHALL accept `duration_min` or tow columns. A Depart or Arrive row without `expected_start` SHALL load with a warning that the cruise has no planned start or end.

#### Scenario: Arrive in the middle
- **WHEN** an Arrive row is followed by a CTD row
- **THEN** loading fails with an error naming the Arrive row and saying it must be the last row

#### Scenario: Arrival before departure
- **WHEN** the planned arrival is earlier than the planned departure
- **THEN** loading fails with an error giving both times

#### Scenario: Arrive with no planned time
- **WHEN** the Arrive row has no expected_start
- **THEN** the list loads, its end is still predicted, and a warning says the cruise has no planned end

### Requirement: Cruise start and end in check-plan
`aibol check-plan` SHALL print the cruise's port and planned start, and its port and planned end, when the list has Depart and Arrive rows.

#### Scenario: Printing the cruise times
- **WHEN** `aibol check-plan` reads a list with Depart at WHOI 2027-01-03 08:00 and Arrive at WHOI 2027-01-10 12:00
- **THEN** it prints the departure from WHOI and the arrival at WHOI with those times in the display time zone

### Requirement: Departure status
The Depart row SHALL be marked done when the ship has left port: the ship track shows it outside the port's station circle after being inside it, or the event log has an activity for this cruise, or the row's status is done. The departure time SHALL be the time the track last left the port circle when the track covers it, and otherwise unknown.

#### Scenario: Ship leaves the dock
- **WHEN** the track shows the ship inside the WHOI circle until 08:40 and outside it after
- **THEN** the Depart row is done with a departure time of 08:40

#### Scenario: Departure before the track window
- **WHEN** the event log has CTD casts this cruise and the track no longer covers the departure
- **THEN** the Depart row is done and its departure time is unknown

#### Scenario: Still in port
- **WHEN** the ship is inside the WHOI circle and no activity has been logged
- **THEN** the Depart row is pending
