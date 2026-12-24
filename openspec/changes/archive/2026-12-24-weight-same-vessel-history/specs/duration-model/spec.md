# Spec Delta

## ADDED Requirements

### Requirement: Vessel of each cruise
The system SHALL take a past cruise's vessel from the letters that start its cruise id, ignoring case (`ar104` is `ar`, `EN727` is `en`, `hrs2303` is `hrs`). The current cruise's vessel SHALL be the `vessel` setting, or, when that is empty, the letters that start the `cruise` setting.

#### Scenario: Vessel from the settings
- **WHEN** the settings give `cruise = "ar106"` and `vessel = "ar"`
- **THEN** the current vessel is `ar`, and past cruises ar88 and ar104 are on the same vessel while en727 is not

#### Scenario: Vessel from the cruise id
- **WHEN** the settings give `cruise = "en760"` and no vessel
- **THEN** the current vessel is `en`

#### Scenario: No vessel known
- **WHEN** neither `vessel` nor `cruise` is set
- **THEN** every distribution uses all ships with equal weight, as before this change

### Requirement: Durations not weighted by vessel
Activity durations, station approach and station overhead SHALL use samples from all ships, unweighted by vessel.

#### Scenario: Ring Net from all ships
- **WHEN** the current vessel is `ar`, and past cruises give 5 Armstrong and 7 Endeavor Ring Net samples
- **THEN** the Ring Net distribution uses all 12 samples, each weighted 1

### Requirement: Same-vessel history
The transit speed distribution and the tow speed distribution SHALL use only past cruises on the current vessel, plus the current cruise, when those give at least `min_samples` usable samples.

#### Scenario: Enough Armstrong transits
- **WHEN** the current vessel is `ar` and past Armstrong cruises give 90 usable transit legs
- **THEN** the transit speed distribution uses only those legs and the current cruise's legs, and no Endeavor legs

#### Scenario: Current cruise counts toward the minimum
- **WHEN** past Armstrong cruises give 3 usable tows, the current cruise gives 2, and `min_samples` is 5
- **THEN** the tow speed distribution uses those 5 tows only

### Requirement: Vessel weighting when all ships are needed
When the current vessel's samples are fewer than `min_samples`, the distribution SHALL use samples from all ships. Each sample SHALL be weighted `vessel_weight` (setting, default 2) when from a past cruise on the current vessel, 1 when from another ship, and `current_weight` when from the current cruise.

#### Scenario: Few same-vessel samples
- **WHEN** past Armstrong cruises give 2 usable tows, Endeavor cruises give 7, there are no current tows, and `min_samples` is 5
- **THEN** the tow speed distribution uses all 9 tows, with the 2 Armstrong tows weighted 2 and the Endeavor tows weighted 1

### Requirement: Reporting the history used
The model summary SHALL report, for the transit and tow speed distributions, whether it used the same vessel or all ships, and how many of its samples are from past cruises on the current vessel.

#### Scenario: Summary in the schedule data file
- **WHEN** transit speed uses Armstrong legs only and tow speed uses all ships
- **THEN** the model summary shows transit as "same vessel" with its Armstrong count, and tow speed as "all ships" with its Armstrong count
