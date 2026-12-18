# Spec Delta

## ADDED Requirements

### Requirement: Tows in the schedule data file
Each predicted tow in the schedule data file SHALL carry its start station, its end station (or end position), its predicted deployment time and its predicted end of recovery.

#### Scenario: Tow entry
- **WHEN** the schedule includes a Sting Ray tow from L1.5 to L4.5
- **THEN** its entry names L1.5 as the start, L4.5 as the end, and gives predicted deployment and recovery times

### Requirement: Tows on the schedule pages
The full schedule view and the large-print display view SHALL show a tow as its activity with start → end stations, its predicted deployment time and its predicted recovery time. A tow in progress SHALL be shown as under way with its predicted recovery time.

#### Scenario: Upcoming tow
- **WHEN** a Sting Ray tow from L11 to L6 is the next event
- **THEN** the page shows "Sting Ray L11 → L6" with its deployment and recovery times

#### Scenario: Tow under way
- **WHEN** a tow is in progress
- **THEN** the page shows the tow as under way and its predicted recovery time

### Requirement: End station in the edit view
The edit view SHALL let users set the end station of a tow row, suggesting known station names, and set end coordinates for an end point that is not on the station list. The end station field SHALL be available only for rows whose event is a tow.

#### Scenario: Setting a tow's end
- **WHEN** a user edits a Stingray row and enters L4.5 as its end station
- **THEN** the draft saves `L4.5` in the row's end_station column

#### Scenario: Non-tow row
- **WHEN** a user edits a CTD row
- **THEN** no end station field is offered for that row
