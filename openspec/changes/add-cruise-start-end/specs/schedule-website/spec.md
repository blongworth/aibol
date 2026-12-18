# Spec Delta

## ADDED Requirements

### Requirement: Cruise start and end in the schedule data file
The schedule data file SHALL carry the cruise start (port, planned departure, actual departure when known, and whether the ship has left) and the cruise end (port, planned arrival, predicted arrival with its range and label, lateness and late share) when the list has those rows. Depart and Arrive SHALL also appear in the event list as cruise-start and cruise-end events.

#### Scenario: Cruise block
- **WHEN** the list has Depart and Arrive rows at WHOI and the ship has sailed
- **THEN** the data file gives the planned and actual departure, and the planned and predicted arrival with its P10–P90 range and whether it is late

#### Scenario: No cruise rows
- **WHEN** the list has no Depart or Arrive row
- **THEN** the data file's cruise start and end are empty and the event list has no cruise-start or cruise-end events

### Requirement: Cruise start and end on the full schedule
The full schedule view SHALL show the cruise start and the cruise end in its header block, with the planned and predicted end and a late flag when the prediction is later than planned. Depart and Arrive SHALL be the first and last rows of its table.

#### Scenario: Header and table
- **WHEN** the cruise end is predicted at 14:30 on 10 January against a planned 12:00
- **THEN** the header shows "Cruise end" as about 14:30 with the planned 12:00, marked as 2.5 h late, and the last table row is "Arrive WHOI"

### Requirement: Cruise start and end on the large-print display
The large-print display SHALL show the predicted cruise end, and the planned end when one is given, in its footer, marked when it is later than planned. Before sailing, its status line SHALL show the planned departure in place of the ship's status.

#### Scenario: At sea
- **WHEN** the cruise end is predicted at 14:30 on Sunday 10 January against a planned 12:00
- **THEN** the footer shows the cruise ending about Sun 10 Jan 14:30, planned 12:00, marked late

#### Scenario: In port
- **WHEN** the Depart row is pending with a planned departure of 08:00 on 3 January
- **THEN** the status line says the ship departs WHOI at 08:00 on 3 January

### Requirement: Planned times for cruise rows in the edit view
The edit view SHALL label the time field of Depart and Arrive rows as the planned departure or planned arrival, and SHALL NOT offer duration or tow fields for them.

#### Scenario: Editing the Arrive row
- **WHEN** a user edits the Arrive row
- **THEN** its time field is labelled as the planned arrival and saving writes it to the row's expected_start column
