# Spec Delta

## ADDED Requirements

### Requirement: Deadline in the schedule data file
When a deadline prediction is made, the schedule data file SHALL give each upcoming event its share of deadline runs in which it is done. It SHALL also give a deadline summary with: the planned arrival, the leave-for-port time, the predicted arrival, the on-time share, the likely-dropped events, and whether the deadline can be met. Without a deadline prediction, these SHALL be empty.

#### Scenario: Deadline data
- **WHEN** the list has an Arrive row with a planned arrival
- **THEN** every upcoming event has a done share and the cruise times include the deadline summary

### Requirement: Deadline on the full schedule
The full schedule view SHALL show each upcoming event's share of runs in which it is done. It SHALL mark likely-dropped events, and show in its header the leave-for-port time and the number of likely-dropped events.

#### Scenario: Header and rows
- **WHEN** 4 events are likely dropped and the leave-for-port time is 12:10 on 9 January
- **THEN** the header says to leave for port by Sat 9 Jan 12:10 with 4 events likely dropped, and those 4 rows are marked

### Requirement: Deadline on the large-print display
The large-print display SHALL mark a shown station as likely dropped when all of its events are, and SHALL add the leave-for-port time to its footer.

#### Scenario: Station that will not fit
- **WHEN** MVCO is among the stations shown and all of its events are likely dropped
- **THEN** MVCO is marked as likely dropped, with its share of runs

### Requirement: Deadline in the edit view
The edit view's draft predictions SHALL mark rows that are likely dropped under the draft, so the effect of an edit on what fits is visible before publishing.

#### Scenario: Removing a station makes room
- **WHEN** a user deletes L3 from the draft and MVCO then fits in most runs
- **THEN** MVCO's row is no longer marked likely dropped in the draft predictions
