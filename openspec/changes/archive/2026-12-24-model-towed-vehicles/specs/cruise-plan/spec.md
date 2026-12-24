# Spec Delta

## ADDED Requirements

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
