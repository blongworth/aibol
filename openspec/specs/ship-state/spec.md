# ship-state Specification

## Purpose

Provides the ship's current position, course, and speed from the shipboard position service, with an explicit freshness status.

## Requirements

### Requirement: Current ship state
The system SHALL read the latest position fix and recent track from the sharp-tracker API. It SHALL report the latest UTC fix time, latitude, longitude, course in degrees, and speed in knots.

#### Scenario: Fresh fix
- **WHEN** the position service returns a fix 30 seconds old
- **THEN** the ship state has that fix's time, position, course, and speed, and is marked fresh

### Requirement: Smoothed speed over ground
The system SHALL compute the ship's speed over ground as an average over a set recent time window (default 30 minutes), in knots, alongside the instantaneous speed.

#### Scenario: Speed varies
- **WHEN** the speed readings in the last 30 minutes range from 8 to 11 kn
- **THEN** the smoothed speed is the time-weighted mean of those readings, in knots

### Requirement: Staleness reporting
The system SHALL mark ship state as stale when the latest fix is older than a set age (default 10 minutes), and as unavailable when the service cannot be reached. Both statuses SHALL be passed through to the predicted schedule.

#### Scenario: Service unreachable
- **WHEN** the position service does not respond
- **THEN** the ship state is marked unavailable, the last known state is used with its age, and the schedule output shows the problem

#### Scenario: Old fix
- **WHEN** the latest fix is 25 minutes old
- **THEN** the ship state is marked stale and its age is included in the output

### Requirement: Implausible position data
The system SHALL flag fixes with impossible values (latitude outside ±90, longitude outside ±180, speed above a set maximum) or implied jumps faster than that maximum. Flagged fixes SHALL be excluded from speed estimates and SHALL be reported, not silently dropped.

#### Scenario: Position jump
- **WHEN** two consecutive fixes one minute apart are 20 nm apart
- **THEN** the later fix is flagged, left out of the smoothed speed, and listed in the data-quality notes
