# Spec Delta

## ADDED Requirements

### Requirement: Tows in the schedule data file
Each predicted tow in the schedule data file SHALL carry its start station, its end station (or end position), its planned end time and length when given, which end condition is predicted to come first, its predicted end position, its predicted deployment time and its predicted end of recovery.

#### Scenario: Tow entry
- **WHEN** the schedule includes a Sting Ray tow from L1.5 to L4.5
- **THEN** its entry names L1.5 as the start, L4.5 as the end, and gives predicted deployment and recovery times

#### Scenario: Tow predicted to stop on time
- **WHEN** a tow from L8 toward L1 with end_time 20:00 is predicted to stop before reaching L1
- **THEN** its entry says the end time comes first and gives the predicted end position along the line

### Requirement: Tows on the schedule pages
The full schedule and large-print views SHALL show a tow as its activity with start → end station, or "toward" the end station when it is predicted to stop on time, with predicted deployment and recovery times. A tow in progress SHALL be shown as under way with its predicted recovery time.

#### Scenario: Upcoming tow
- **WHEN** a Sting Ray tow from L11 to L6 is the next event
- **THEN** the page shows "Sting Ray L11 → L6" with its deployment and recovery times

#### Scenario: Tow stopping on time
- **WHEN** a tow from L8 with end station L1 is predicted to stop at its end time before reaching L1
- **THEN** the page shows "Sting Ray L8 toward L1" with its deployment and recovery times

#### Scenario: Tow under way
- **WHEN** a tow is in progress
- **THEN** the page shows the tow as under way and its predicted recovery time

### Requirement: Tow end fields in the edit view
The edit view SHALL let users set a tow row's end station (suggesting known station names, with end coordinates for a point not on the station list) and end time (in the display time zone). These fields SHALL be offered only for rows whose event is a tow.

#### Scenario: Setting a tow's end
- **WHEN** a user edits a Stingray row and enters L4.5 as its end station
- **THEN** the draft saves `L4.5` in the row's end_station column

#### Scenario: Setting a tow's end time
- **WHEN** a user enters 21:00 on 4 January as a Stingray row's end time
- **THEN** the draft saves that time in the row's end_time column

#### Scenario: Non-tow row
- **WHEN** a user edits a CTD row
- **THEN** no end station or end time field is offered for that row
