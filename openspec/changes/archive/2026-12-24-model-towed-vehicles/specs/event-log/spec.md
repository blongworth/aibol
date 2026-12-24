# Spec Delta

## ADDED Requirements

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
