# Spec Delta

## Purpose

Reads the current cruise's live event log and past cruises' event logs, and turns them into consistent activities and station visits.

## ADDED Requirements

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
