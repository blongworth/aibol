# Spec Delta

## ADDED Requirements

### Requirement: Tow end station
A row whose event maps to a tow activity MAY give an `end_station`, where the tow ends. An end station SHALL be resolved like `station`: a name on the station list, or `end_latitude` and `end_longitude` for a point that is not on it. A tow with no end station SHALL end at its start station. Rows for activities that are not tows SHALL NOT have an end station.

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

### Requirement: Tows end a station visit
A tow row SHALL be the last row of its station visit. It SHALL join the visit before it when it starts at that visit's station, and the next row SHALL start a new visit even when it names the same station.

#### Scenario: Station work, then a tow from the station
- **WHEN** the rows are `L11,CTD`, `L11,Bongo`, `L11,Stingray` (end L6), `L6,CTD`
- **THEN** the plan has a visit to L11 with CTD, Bongo and the tow, followed by a visit to L6 with CTD

#### Scenario: Same station after a tow
- **WHEN** the rows are `L8,Stingray` (no end station), `L8,CTD`
- **THEN** the plan has a visit to L8 with the tow, followed by a separate visit to L8 with CTD

### Requirement: Report tow rows
Checking the events list SHALL show each tow as start → end with the distance between them in nautical miles. When the row has a `duration_min`, the report SHALL show the implied tow speed in knots and warn when it is outside the configured plausible range. A tow with no end station and no `duration_min` SHALL be reported as having no estimate.

#### Scenario: Planned tow
- **WHEN** a tow from L1.5 to L4.5 (about 30 nm) has duration_min 480
- **THEN** the report shows the tow as L1.5 → L4.5, its distance, and an implied speed of about 3.8 kn

#### Scenario: Implausible planned speed
- **WHEN** a tow's distance and duration_min imply 12 kn
- **THEN** the report warns that the planned tow speed is outside the plausible range

#### Scenario: Adaptive tow with no length
- **WHEN** a tow has no end station and no duration_min
- **THEN** the report warns that the tow has no estimate and asks for a planned duration
