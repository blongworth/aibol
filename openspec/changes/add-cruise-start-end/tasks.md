# Tasks

## 1. Cruise rows in the events list

- [x] 1.1 Add `cruise: start | end` to the mapping-table rule (`events/normalize.py`), rejecting other values and `cruise` together with `tow`; add `Depart` and `Arrive` entries to `data/instruments.yaml` (instant, non-blocking) and document the field in its header; verify unit tests load both entries, resolve "departure"/"Return" to them, and reject `cruise: middle` and `cruise` with `tow`
- [x] 1.2 Add `cruise` to `PlanRow`, `depart`/`arrive` properties to `Plan`, and keep cruise rows out of `Plan.visits`; verify a test that "Depart WHOI, L1 CTD, L1 Bongo, Arrive WHOI" gives one visit and both properties
- [x] 1.3 Validate cruise rows in `parse_plan`: one Depart and first, one Arrive and last, arrival after departure, no `duration_min` or tow columns, warning when `expected_start` is missing; verify tests for the "Cruise row placement" scenarios (Arrive in the middle, arrival before departure, Arrive with no planned time) and for an unknown port without coordinates
- [x] 1.4 Mark the Depart row in `apply_status` from the ship track (`Track.departure` from the port circle) or from any logged activity, keeping `status` as the override and never auto-marking Arrive; pass the track in from the runner; verify tests for the "Departure status" scenarios (leaves at 08:40, departure before the track window, still in port)
- [x] 1.5 Print the cruise's port and planned start and end in `aibol check-plan`; verify a CLI test on a small list with both rows, and that a list without them prints as before
- [x] 1.6 Document Depart and Arrive rows in the README events-list section (planned times in `expected_start`, not blended; first/last placement; port coordinates); verify the README example list with both rows passes `aibol check-plan`

## 2. Prediction

- [x] 2.1 Start each run at the planned departure while Depart is pending (`max(0, planned − now)`, from the port position when the ship is in port or has no position), with a note when the departure is past and the ship is still in port; keep the basis unchanged; verify tests for "Before sailing" and "Departure delayed"
- [x] 2.2 Add the final transit to the Arrive port after the last visit in each run, from the run's final position (now and the live position when nothing is pending), as a `cruise-end` event with basis the weakest of the running and transit bases; verify tests for "Return after the last station", "Last event is a tow" (stops short) and "Interval gated"
- [x] 2.3 Compute `late` (median later than planned by more than `round_min`), `late_min` and `late_share` for the cruise end; verify tests for "Running late" and "On time"
- [x] 2.4 Check that a list without cruise rows predicts exactly as before; verify a test comparing the event times for the same list with and without the new code path (same seed), and that `uv run aibol backtest en727` output is unchanged

## 3. Schedule data file and pages

- [x] 3.1 Write the `cruise_times` block and the `cruise-start`/`cruise-end` events to `schedule.json` (`predict/schedule.py`, `runner.py`), gated like other events, null when a row is missing; verify tests for "Cruise block" and "No cruise rows"
- [x] 3.2 Show "Cruise start" and "Cruise end" in the full schedule header and "Depart WHOI"/"Arrive WHOI" as the first and last table rows, with the late flag; verify in headless Chrome with a schedule that is late and one that is on time
- [x] 3.3 Show the predicted and planned cruise end in the large-print footer (styled when late), and "Departs WHOI …" in the status line before sailing; keep cruise events out of `upcomingVisits()`; verify in headless Chrome at sea and in port, at `#display` and `#display?n=5`
- [x] 3.4 In the edit view, label the time field of Depart/Arrive rows as planned departure/arrival and hide the duration and tow cells for them; verify in headless Chrome that editing the Arrive row's time saves `expected_start` in the draft and a CTD row is unchanged

## 4. Integration

- [x] 4.1 Add WHOI Depart and Arrive rows with the AR106 plan's departure and arrival times to the AR106 events list (in the data root) and run `aibol -C ar106 run --once`; verify the predicted cruise end is plausible against the plan's timeline, and note the lateness reported
- [x] 4.2 Run `uv run ruff check src tests`, `uv run ruff format --check src tests` and `uv run pytest -m "not network"`; verify all pass

## Workflow follow-up

- Implement on a new branch (off `cruise-folders`, or `main` once PRs #1 and #2 are merged).
- Archive after `add-cruise-schedule-predictor` and `model-towed-vehicles`, so the capability specs these deltas extend exist.
