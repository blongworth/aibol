# Tasks

## 1. Tow activities in the mapping table

- [ ] 1.1 Add `tow`, `deploy_min` and `recover_min` to the mapping-table rule (`events/normalize.py`), rejecting `tow: true` with `blocking: false` and negative allowances; verify unit tests load a tow rule and reject both invalid cases
- [ ] 1.2 Make Sting Ray `blocking: true`, `tow: true`, `deploy_min: 30`, `recover_min: 30` in `data/instruments.yaml` and update the file's header comment; verify `uv run aibol check-plan examples/events.csv` still loads and a test asserts Sting Ray is a tow
- [ ] 1.3 Add `tow_speed_min_kn` (1.5) and `tow_speed_max_kn` (7) to `[thresholds]` in `config.py` and `aibol.example.toml`, with min < max validation; verify a config test loads the defaults and rejects min ≥ max

## 2. Tows in the event log

- [ ] 2.1 Keep the recover event's position on `Activity` (`end_lat`, `end_lon`) and resolve an end station within the station radius for tows; verify a test that a deploy at L1.5 and recover at L4.5 positions gives a 480-minute tow from L1.5 to L4.5, and that a recover far from any station keeps its position with no end station
- [ ] 2.2 Exclude tows from `build_visits` and report a tow with a deploy and no recover as in progress with no current station; verify tests for "CTD at L11, tow, CTD at L6" giving two visits, and for the current status during a tow
- [ ] 2.3 Match tow rows to logged tows in `apply_status` (in list order, by activity, start station within the radius) so tow rows turn done or in progress; verify a test with a plan of L11 work, a tow and L6 work against a log that is mid-tow

## 3. Tow speed and transit history

- [ ] 3.1 Add a tow-speed model (`model/tows.py`): samples from complete tows, current-cruise weighting, exclusions (missing position, < 60 min, < 2 nm, speed outside the thresholds) listed with reasons; verify tests for the exclusion reasons and for the median on a known sample set
- [ ] 3.2 Skip tows in `DurationModel._add_activity` so they are neither samples nor max-duration outliers; verify a test that a 13.4-hour Sting Ray tow is not in the excluded list and not an activity sample
- [ ] 3.3 Drop transit legs whose departure–arrival interval overlaps a tow and report the count; verify a test with a tow between two visits yields no leg for that pair and a count of 1
- [ ] 3.4 Build the tow-speed model in the runner from cached history and the current log, and report its sample size and exclusions where other model summaries are reported; verify against the local history cache that the sample size is near 90 and the median near 4.4 kn, and record the numbers in the PR description

## 4. Events list

- [ ] 4.1 Add `end_station`, `end_latitude`, `end_longitude` to the events-list columns (`plan/load.py`, `PlanRow`) resolved like `station`, with errors for an end station on a non-tow row and for an unknown end station without coordinates; verify tests for the "Tow end station" scenarios in the cruise-plan delta spec
- [ ] 4.2 Add `end_time` to the events-list columns, parsed like `expected_start`, with errors for an unreadable time and for an end time on a non-tow row; verify tests for the "Tow end time" scenarios (local time to UTC, non-tow row)
- [ ] 4.3 Make a tow row close its visit in `Plan.visits` and give each visit an end position; verify tests for "station work then tow" and "same station after a tow"
- [ ] 4.4 Add the new columns to `plan/store.py` `COLUMNS` so drafts, publish and backups keep them (with `end_time` written in the display time zone like `expected_start`); verify a store test round-trips a tow row's end station and end time through save draft and publish
- [ ] 4.5 Show tows in `check-plan` as start → end with distance and end conditions ("ends at L1 or 20:00, whichever first"), implied speed when a length and an end station are both given, and warnings for an implausible speed or a tow with no end condition; verify a CLI test on a small list and that `uv run aibol check-plan AR106_events.csv` (with end stations and end times added) prints the tow lines
- [ ] 4.6 Document tow rows, `end_station`, `end_time`, "whichever comes first" and the planned-limit trade-off in the README's events-list section; verify the README example list passes `aibol check-plan`

## 5. Prediction

- [ ] 5.1 Simulate tows in `predict/simulate.py`: deployment allowance, time in the water as the first of distance ÷ drawn tow speed, `end_time` − deployment (floored at 0, with a note) and `duration_min`, basis the weakest of the conditions given, recovery allowance, no overhead after a tow, no approach for a tow-only visit; verify tests for the "Tow time in the water" and "Tows take ship time" scenarios (ends at a station, time limit first, station first, deployed after its end time, tow-only visit)
- [ ] 5.2 Set the ship's position after a tow per run: the end station when reached, otherwise the point along the great-circle line at the distance covered, the start station when there is no end station; verify tests for "Ship position after a tow" (transit from the end station, tow stopped short of its end station, next station is the end station)
- [ ] 5.3 Predict a tow in progress as the first of remaining distance from the live position at drawn tow speed, `end_time` − now and `duration_min` − elapsed, never below zero, plus recovery, with the end position advanced along the line; verify tests for a tow 300 and 500 minutes into a 480-minute plan and for an end time that comes before reaching the end station
- [ ] 5.4 Include tows in `predict/backtest.py` (end station from the logged recover) and check `aibol accuracy` handles tow rows; verify `uv run aibol backtest en727` runs and its report lists tow events
- [ ] 5.5 Write tow fields to `schedule.json` in `predict/schedule.py`: start station, end station or position, planned end time and length, the end condition reached first in most runs and the share of runs for each, median end position, deployment and recovery times, allowances; verify tests on the data file entries for a tow reaching its station and one stopping on time

## 6. Website

- [ ] 6.1 Show tows as "activity start → end", or "activity start toward end" when predicted to stop on time, with deployment and recovery times in the full schedule and large-print views, and a tow in progress as under way; verify in a browser with a schedule containing a tow reaching its station, a tow stopping on time and a tow in progress
- [ ] 6.2 Add end-station (station suggestions, optional end coordinates) and end-time (display time zone) fields to the edit view, offered only for tow rows; verify in a browser that setting L4.5 and 21:00 on a Stingray row saves `end_station` and `end_time` in the draft, and that a CTD row has neither field

## 7. Integration

- [ ] 7.1 Run the AR106 events list with end stations and end times from the plan's timeline, and without the tow-holding `expected_start` values, through `aibol run --once`; verify tow deployment/recovery times, the reported end condition of each tow, and the arrival after each tow are consistent with the cruise plan's timeline (page 20) to within a few hours, and note any large differences
- [ ] 7.2 Run `uv run ruff check src tests`, `uv run ruff format --check src tests` and `uv run pytest -m "not network"`; verify all pass

## Workflow follow-up

- Archive `add-cruise-schedule-predictor` before archiving this change, so the capability specs these deltas extend exist.
- Archive this change after review.
