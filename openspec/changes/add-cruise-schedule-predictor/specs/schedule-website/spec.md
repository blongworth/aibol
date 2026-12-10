# Spec Delta

## Purpose

Shows the predicted schedule to people aboard on a simple web page served on the ship LAN, with no need for internet access.

## ADDED Requirements

### Requirement: Schedule data file
The system SHALL write each schedule as a JSON file. The file SHALL contain the time it was made, the configured display count (station visits on the display view), the ship state, the current station and activity, the status and age of each data source, and each upcoming event with its station, activity, start and end point estimates, optional P10/P90 times, and the label for how the time was estimated.

#### Scenario: File written
- **WHEN** a schedule is produced
- **THEN** the JSON file is replaced in a single step, so a reader never sees a partly written file

### Requirement: Large-print display view
The site SHALL have a display view listing the next N upcoming station visits, where N is set in configuration (default 3) and can be overridden in the page address. Each visit SHALL show the station, its predicted local arrival time, time until arrival, the range when one is provided, and the events planned there (for example CTD, Bongo Net) with their predicted start times. Text SHALL be readable from about 6 ft (2 m) on a wall screen.

#### Scenario: Default count
- **WHEN** the display view is opened with no count in the address
- **THEN** it shows the next 3 upcoming station visits, or the configured count if one is set

#### Scenario: Count in address
- **WHEN** the display view is opened at `#display?n=5`
- **THEN** it shows the next 5 upcoming station visits

#### Scenario: Events at each station
- **WHEN** the next station visit is L4 with a CTD and a Bongo Net planned
- **THEN** the L4 row shows its arrival time and lists "CTD" and "Bongo Net" with their predicted start times

#### Scenario: Readable on a wall screen
- **WHEN** the display view shows 5 station visits on a 1920×1080 screen
- **THEN** all 5 fit without scrolling, each row is at least 5% of the screen height, and text has a contrast ratio of at least 7:1

#### Scenario: Interval in display view
- **WHEN** a station arrival has P10 and P90 times
- **THEN** the display view shows the arrival time with its range, for example "14:20 (13:50–15:05)", and the time until arrival, for example "in 1 h 20 min"

#### Scenario: On station now
- **WHEN** the ship is at the first upcoming station
- **THEN** that row shows "Now" instead of an arrival time, marks any event in progress, and gives the expected departure time

#### Scenario: Fewer events left
- **WHEN** fewer than N station visits remain
- **THEN** the display view shows only the remaining visits and no empty placeholders

### Requirement: Full schedule view
The site SHALL have a compact schedule view listing every predicted event in time order: station, activity, predicted start and end in UTC and in the set local time zone, and the P10–P90 range or the estimate label. Rows marked done or skipped in the events list SHALL be shown greyed out.

#### Scenario: Interval present
- **WHEN** an event has P10 and P90 times
- **THEN** the schedule view shows the point estimate with the range, for example "14:20 UTC (13:50–15:05)"

#### Scenario: Plan-based time
- **WHEN** an event has no interval
- **THEN** the schedule view shows the point estimate with its label, such as "plan-based" or "stale data"

#### Scenario: Completed events
- **WHEN** the events list has rows marked done
- **THEN** the schedule view shows them greyed out above the upcoming events

### Requirement: View addresses
Each view SHALL have its own page address (`#display` and `#schedule`), and each view SHALL link to the other. A wall screen left on the display view SHALL stay on it across refreshes.

#### Scenario: Wall screen
- **WHEN** a browser is opened at the `#display` address and left running
- **THEN** it keeps showing the display view as the data refreshes

### Requirement: Current status and data freshness
Both views SHALL show the ship's current station and activity and the age of the schedule; the schedule view SHALL also show position, speed, and the age of each data source. Any stale or unavailable source SHALL be highlighted, in large print on the display view.

#### Scenario: Stale feed shown
- **WHEN** the event log is marked stale
- **THEN** both views show a visible warning with the event log's age, readable from a distance on the display view

### Requirement: Auto-refresh
Both views SHALL reload the schedule data at a set interval without a full page reload, and SHALL warn when the data file itself is older than a set age.

#### Scenario: Predictor stopped
- **WHEN** the schedule file has not been updated for longer than the set age
- **THEN** the page shows a warning that predictions are not being updated

### Requirement: Offline operation
The page and everything it needs SHALL be served from the local server, with no requests to external hosts. The page SHALL work in current desktop and mobile browsers.

#### Scenario: No internet
- **WHEN** the ship has no internet connection
- **THEN** the page loads and displays fully from the local server

### Requirement: Edit view
The page SHALL have an edit view (`#edit`), linked from the schedule view, where users can change the upcoming events list: add, delete and reorder rows, and set each row's station, event, status, planned duration, expected start, position and notes. The view SHALL show each row's current predicted start beside the expected start, take times in the display time zone, and suggest known station and event names.

### Requirement: Drag and drop
The edit view SHALL group rows into station visits and let users move a whole visit, or one event within or between visits, by dragging a handle with mouse, touch or pen, and by keyboard. Moving an event into another visit SHALL change its station to that visit's. Rows that are done or in progress SHALL NOT move, and nothing SHALL be placed before them. When a move merges or splits visits to the same station, the view SHALL say so. Each visit SHALL show its predicted arrival.

#### Scenario: Move a station
- **WHEN** a user drags L5 (CTD, IKMT) above L4
- **THEN** both L5 rows are saved before the L4 rows, and the predicted starts beside them update within a few seconds

#### Scenario: Move into another station
- **WHEN** a user drags the Bongo of L2 into the L4 group
- **THEN** that row's station becomes L4

#### Scenario: Locked rows
- **WHEN** a user drags an event above a row the event log shows as done
- **THEN** the drop is refused and nothing changes

#### Scenario: Set an expected start
- **WHEN** a user enters 22:00 tomorrow as the expected start of the IKMT at L5 and saves
- **THEN** the events list file has that time in its `expected_start` column, and the next schedule labels that IKMT "manual"

### Requirement: Saving edits
Saving SHALL validate the whole list and write it to the events list file, so the predictor picks it up within a few seconds. Moves, added and deleted rows SHALL be saved at once when every row has a station and an event; other changes SHALL be saved when the user saves. Saving SHALL give every row without an id a new unique id. After a save the view SHALL refresh the predictions until they reflect the saved list.

#### Scenario: New row
- **WHEN** a user adds an event to a station
- **THEN** it is saved once its event is filled in, not before

#### Scenario: Invalid edit
- **WHEN** a user saves a row with a station that is not in the station list and no position
- **THEN** nothing is written and the edit view shows the error for that row

#### Scenario: File changed meanwhile
- **WHEN** the events list file changed after the edit view loaded it (another user, or a hand edit)
- **THEN** the view re-applies its unsaved moves, additions and deletions to the new version and saves that, or, when they no longer apply or there are typed changes, saving is refused with a message to reload, and nothing is overwritten

### Requirement: Limited server input
The local web server SHALL accept input only to replace the upcoming events list, as JSON from the edit view, and only when editing is enabled in the configuration (default enabled). It SHALL keep copies of the most recent replaced versions of the file (200). Every other write request SHALL be refused.

#### Scenario: Write attempt
- **WHEN** a client sends a POST request to any other address
- **THEN** the server refuses it and nothing is changed

#### Scenario: Editing disabled
- **WHEN** editing is disabled in the configuration
- **THEN** the edit view is read-only and the server refuses changes to the events list
