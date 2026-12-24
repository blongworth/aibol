# event-log Specification

## Purpose

Reads the current cruise's live event log and past cruises' event logs, and turns them into consistent activities and station visits.

## Requirements

### Requirement: Live event log source
The system SHALL read the current cruise's events from the shipboard Elog over HTTP. Each event SHALL have a UTC time, instrument, action, and, where present, station, cast, latitude, longitude, and comment. A local CSV export with the same fields SHALL be accepted as a fallback source.

#### Scenario: New events
- **WHEN** the Elog returns events logged since the last read
- **THEN** those events are added to the cruise's event list in time order without duplicating events already read

#### Scenario: Elog unavailable
- **WHEN** the Elog endpoint cannot be reached
- **THEN** the last successfully read events are used and the schedule output shows the event log as stale with its age

### Requirement: Historical event logs
The system SHALL download event logs for past NES-LTER cruises from API v3 (`/data/events`), reading every page, and SHALL store them in a local cache. Predictions SHALL work from that cache without network access.

#### Scenario: Offline at sea
- **WHEN** the history cache exists and the API cannot be reached
- **THEN** predictions use the cached history and report the date the cache was built

#### Scenario: Paged download
- **WHEN** a cruise's events span more than one API page
- **THEN** all pages are downloaded and the cached event count equals the total the API reports

### Requirement: Name normalization
The system SHALL map instrument and action names to canonical names using an editable mapping table (for example, "Ring net" and "Ring Net" map to the same instrument). Names not in the table SHALL be kept unchanged and reported.

#### Scenario: Spelling variant
- **WHEN** events contain "Ring net" and "Ring Net"
- **THEN** both are treated as the same instrument

#### Scenario: Unknown instrument
- **WHEN** an event's instrument is not in the mapping table
- **THEN** the event keeps its original name and the instrument is listed as unmapped

### Requirement: Activity reconstruction
The system SHALL pair events into activities with a start and end time: deploy with recover, start with stop, and startSample with stopSample. Where an instrument logs no end event, such as a CTD with only "deploy", the end SHALL be inferred from the next event or from the ship leaving the station, and the activity SHALL be marked as having an inferred end.

#### Scenario: Net tow
- **WHEN** a Bongo Net "deploy" at 10:00 is followed by "recover" at 10:40
- **THEN** a 40-minute Bongo Net activity is produced

#### Scenario: CTD with no end event
- **WHEN** a CTD "deploy" is followed by a Bongo Net "deploy" at the same station 75 minutes later
- **THEN** the CTD activity ends at the Bongo deploy time and is marked as having an inferred end

#### Scenario: Unpaired start
- **WHEN** a "deploy" has no matching "recover" and a later event is from a different station
- **THEN** the activity is flagged as unpaired and is not used as a duration sample

### Requirement: Station visits and current status
The system SHALL group activities into station visits, using the logged station name and, when that is free text or missing, the nearest known station within a set radius. It SHALL report the current station, the activities completed there, and any activity in progress.

#### Scenario: Activity in progress
- **WHEN** the latest event is a Bongo Net "deploy" with no "recover"
- **THEN** the current status shows Bongo Net in progress at that station, with its start time

#### Scenario: Free-text station
- **WHEN** an event's station is "L5 underway" and its position is within the radius of L5
- **THEN** the event is assigned to a visit at L5

### Requirement: Tow activities
The system SHALL reconstruct each tow from its deploy and recover events as one activity with a start time and position (deploy) and an end time and position (recover). The start and end SHALL each be matched to the nearest known station within the station radius when there is one. A tow SHALL NOT be part of a station visit.

#### Scenario: Transect tow
- **WHEN** a Sting Ray "deploy towed" is logged at 41.11 N, 70.88 W at 13:00 and "recover" at 40.60 N, 70.88 W at 21:00
- **THEN** one Sting Ray tow is produced from L1.5 to L4.5, lasting 480 minutes

#### Scenario: Tow between station visits
- **WHEN** CTD casts are logged at L11, then a tow from L11 to L6, then CTD casts at L6
- **THEN** there are two station visits, L11 and L6, and the tow lies between them

#### Scenario: Tow end away from any station
- **WHEN** a tow is recovered more than the station radius from every known station
- **THEN** the tow keeps its recover position as its end and has no end station name

### Requirement: Tow in progress
When the latest tow has a logged deploy and no recover, the current status SHALL show the tow in progress with its start time and start station, and the ship SHALL NOT be counted as on station.

#### Scenario: Tow under way
- **WHEN** a Sting Ray "deploy towed" was logged 3 hours ago and no recover has been logged since
- **THEN** the current status shows a Sting Ray tow in progress, started 3 hours ago, and no current station

### Requirement: Event source chosen by kind
The live event source SHALL be chosen by `[sources.elog] kind`: `psi` (a PSI ELOG web interface), `http` (an endpoint returning JSON or CSV rows), or `csv` (a local export). Without a `[sources.elog]` table, `sources.elog_url` SHALL mean `http` and `sources.elog_csv` SHALL mean `csv`, as before. Every kind SHALL give predictions the same events and source status.

#### Scenario: Existing settings keep working
- **WHEN** a settings file has `elog_csv = "elog.csv"` and no `[sources.elog]` table
- **THEN** events are read from that CSV, as before this change

#### Scenario: Unknown kind
- **WHEN** `[sources.elog] kind = "ftp"`
- **THEN** the settings fail to load with an error naming the allowed kinds

### Requirement: Reading a PSI ELOG logbook
For `kind = "psi"`, the system SHALL read entries from the last `window_days` (default 2) of the logbook at `url`/`logbook`, reading with GET requests only (a login, when needed, is one form post) and at most one listing request per poll, plus one retry after a login. It SHALL use the logbook's CSV or XML export when available, and otherwise its HTML entry list; `format` (default `auto`) MAY force one. Each entry SHALL keep its ELOG message ID.

#### Scenario: Export available
- **WHEN** the logbook returns its recent entries as a CSV export
- **THEN** each entry becomes an event with its message ID, and no other page is requested in that poll

#### Scenario: Only the HTML list
- **WHEN** `format = "auto"` and the server returns an HTML entry list instead of an export
- **THEN** the entries are read from the list's table, and the probe and the source status report the format as `html`

#### Scenario: Polling no faster than allowed
- **WHEN** polls are requested 10 s apart and `poll_min_s` is 60
- **THEN** the ELOG server receives at most one request per 60 s

### Requirement: ELOG field map
ELOG attributes SHALL be mapped to event fields by `[sources.elog.fields]`: time, instrument, action, station, cast, latitude, longitude and comment. By default the map SHALL use the R2R names already accepted elsewhere (`dateTime8601`, `Instrument`, `Action`, `Station`, `Cast`, `Latitude`, `Longitude`, `Comment`), falling back to the entry `Date` for time. An entry without a readable time or instrument SHALL be skipped and reported with its message ID.

#### Scenario: Ship uses different attribute names
- **WHEN** the logbook calls the instrument attribute `Gear` and the settings map `instrument = "Gear"`
- **THEN** events take their instrument from `Gear`

#### Scenario: Entry with no instrument
- **WHEN** message 412 has an empty instrument attribute
- **THEN** it is not added as an event, and the source's problems list includes "message 412: missing time or instrument"

### Requirement: ELOG times in UTC
Entry times SHALL be converted to UTC. A time that carries an offset or a `Z` SHALL use it. A time without one SHALL be read in `[sources.elog] timezone`, and SHALL NOT be accepted when that is not set. `time_format` MAY give a strptime format for non-ISO times.

#### Scenario: Local entry date
- **WHEN** an entry's only time is `Thu Jan 23 10:01:00 2025`, `time_format` matches it, and `timezone = "America/New_York"`
- **THEN** the event time is 2025-01-23T15:01:00Z

#### Scenario: Naive time without a time zone setting
- **WHEN** entry times have no offset and `timezone` is not set
- **THEN** no events are added, and the source is unavailable with a problem saying to set `[sources.elog] timezone`

### Requirement: Edited and deleted ELOG entries
Events read from an ELOG SHALL be tracked by message ID. An entry whose content changes SHALL replace its earlier event. An entry that was read before, still falls inside the window, and is no longer listed SHALL be removed and reported. Entries older than the window SHALL be kept as last read.

#### Scenario: Station corrected after logging
- **WHEN** message 380 is re-read with station `L5` instead of `L4`
- **THEN** the event list has one event for message 380, at `L5`

#### Scenario: Entry deleted
- **WHEN** message 381, logged 3 h ago with a 2-day window, is missing from the next listing
- **THEN** its event is removed and the source reports "message 381 no longer in the log"

#### Scenario: Old entries outside the window
- **WHEN** an entry logged 5 days ago, with a 2-day window, is not in the listing
- **THEN** its event stays in the event list

### Requirement: ELOG login without stored passwords
When the logbook needs a login, the system SHALL log in with `[sources.elog] username` and a password read from the environment variable named by `password_env` or the file named by `password_file`. A password SHALL NOT be accepted in the settings file, and SHALL NOT appear in logs, problems or probe output. A logbook readable by guests SHALL need no credentials.

#### Scenario: Password in settings
- **WHEN** `[sources.elog]` contains `password = "..."`
- **THEN** the settings fail to load with an error saying to use `password_env` or `password_file`

#### Scenario: Login rejected
- **WHEN** the server rejects the login
- **THEN** the source is unavailable with "ELOG login failed for user <username>", and the last good events are kept

### Requirement: Probe command
`aibol elog-probe` SHALL make one read of the configured source and print:
- the URL requested (without credentials)
- the format detected
- the number of entries read
- the first and last events
- the attribute names seen, and any that the field map did not use
- every problem

It SHALL exit non-zero when no events could be read. It SHALL NOT change cached history or `schedule.json`.

#### Scenario: Setting up a new ship
- **WHEN** `aibol -C <cruise folder> elog-probe` runs against a logbook that names the instrument attribute `Gear`, while the field map still says `Instrument`
- **THEN** it prints `Gear` among the unused attribute names, reports the missing instrument for each entry, and exits non-zero
