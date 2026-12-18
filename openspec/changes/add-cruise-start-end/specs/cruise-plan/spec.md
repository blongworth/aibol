# Spec Delta

## ADDED Requirements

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
