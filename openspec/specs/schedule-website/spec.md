# schedule-website Specification

## Purpose

Shows the predicted schedule to people aboard on a simple web page served on the ship LAN, with no need for internet access.

## Requirements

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

#### Scenario: Add a row
- **WHEN** a user opens `#edit`, adds a row and types the start of a known station name
- **THEN** known station names are suggested, the expected start is entered in the display time zone, and the row's predicted start is shown beside it

### Requirement: Drag and drop
The edit view SHALL group rows into station visits and let users move a whole visit, or one event within or between visits, by dragging a handle with mouse, touch or pen, and by keyboard. Moving an event into another visit SHALL change its station to that visit's. Rows that are done or in progress SHALL NOT move, and nothing SHALL be placed before them. When a move merges or splits visits to the same station, the view SHALL say so. Each visit SHALL show its predicted arrival.

#### Scenario: Move a station
- **WHEN** a user drags L5 (CTD, IKMT) above L4
- **THEN** both L5 rows are in the draft before the L4 rows, and the predicted starts beside them update within a second

#### Scenario: Move into another station
- **WHEN** a user drags the Bongo of L2 into the L4 group
- **THEN** that row's station becomes L4

#### Scenario: Locked rows
- **WHEN** a user drags an event above a row the event log shows as done
- **THEN** the drop is refused and nothing changes

#### Scenario: Set an expected start
- **WHEN** a user enters 22:00 tomorrow as the expected start of the IKMT at L5 and publishes
- **THEN** the events list file has that time in its `expected_start` column, and the next schedule labels that IKMT "manual"

### Requirement: Drafts and publishing
Changes in the edit view SHALL go to a draft kept by the server, valid or not, and SHALL NOT change what the large-print display and the full schedule show until the draft is published. After each change the edit view SHALL show predicted starts for the draft, made from the same data as the published schedule, with how far each moved from the published prediction. Publishing SHALL validate the draft, replace the events list file with it, and make a new published schedule at once. Discarding SHALL drop the draft. The draft SHALL survive a closed browser or a restart, and SHALL carry over to whoever edits next. Saving a draft SHALL give every row without an id a new unique id. Draft predictions SHALL NOT be written to the prediction log.

#### Scenario: Preview before publishing
- **WHEN** a user moves L7 ahead of L2 in the edit view
- **THEN** the edit view shows L7's new predicted arrival within a second, and the large-print display still shows L2 next

#### Scenario: Publish
- **WHEN** the user presses Publish
- **THEN** the events list file has L7 before L2, and the large-print display and full schedule show L7 next on their next refresh

#### Scenario: Invalid draft
- **WHEN** a draft has a station that is not in the station list and no position
- **THEN** the draft is kept, the edit view shows the error for that row, and it cannot be published

#### Scenario: File changed by hand meanwhile
- **WHEN** the events list file was edited by hand after the draft started
- **THEN** publishing is refused with a list of those changes, and replaces them only if the user confirms

### Requirement: Done is published at once
Marking an event done, or no longer done, in the edit view SHALL change the published events list at once (and the draft, if there is one), without publishing the rest of the draft. Marking an event skipped SHALL be a draft change.

#### Scenario: Mark done during a draft
- **WHEN** a user with unpublished moves marks the L2 CTD done
- **THEN** the full schedule shows the L2 CTD done on its next refresh, and the moves stay unpublished

### Requirement: One editor at a time
Only one edit view SHALL be able to change the draft at a time. Others opening the edit view SHALL see the list read-only, with who is editing and since when, and SHALL be able to take over after confirming. A lock not renewed for `run.lock_timeout_s` (default 120 s) SHALL expire, and the edit view SHALL take it when it is free.

#### Scenario: Second editor
- **WHEN** Bob opens the edit view while Ann is editing
- **THEN** Bob sees Ann's changes read-only with "Ann is editing", and a Take over button

#### Scenario: Takeover
- **WHEN** Bob takes over
- **THEN** Ann's edit view becomes read-only and says Bob took over, and Bob continues with the draft

#### Scenario: Abandoned lock
- **WHEN** Ann's laptop sleeps with the edit view open
- **THEN** after 2 minutes the next person to open the edit view can edit without taking over

### Requirement: Leaving with unpublished changes
Leaving the edit view for another view with unpublished changes SHALL ask whether to publish, discard or keep editing. Closing the page SHALL ask with the browser's own prompt; the draft SHALL be kept either way.

#### Scenario: Switching views with unpublished changes
- **WHEN** a user with unpublished changes switches from `#edit` to the full schedule
- **THEN** they are asked whether to publish, discard or keep editing

#### Scenario: Closing the page
- **WHEN** a user closes the edit view with unpublished changes and reopens it later
- **THEN** the browser asked before closing, and the draft is still there

### Requirement: Last edited
The full schedule and the large-print display SHALL show when the published events list was last changed and by whom (or "by hand" for a change made outside the edit view). The full schedule SHALL show who is editing and whether there are unpublished changes.

#### Scenario: After publishing
- **WHEN** Ann publishes the events list
- **THEN** the full schedule and the large-print display say it was last edited by Ann, and when

#### Scenario: Someone is editing
- **WHEN** Bob has unpublished changes in the edit view
- **THEN** the full schedule shows that Bob is editing and that there are unpublished changes

### Requirement: Limited server input
The local web server SHALL accept input only from the edit view (the edit lock, the draft, publishing, discarding and marking done), as JSON, from the holder of the edit lock, and only when editing is enabled in the configuration (default enabled). It SHALL keep copies of the most recent replaced versions of the file (200). Every other write request SHALL be refused.

#### Scenario: Write attempt
- **WHEN** a client sends a POST request to any other address
- **THEN** the server refuses it and nothing is changed

#### Scenario: Editing disabled
- **WHEN** editing is disabled in the configuration
- **THEN** the edit view is read-only and the server refuses changes to the events list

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
