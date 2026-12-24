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
