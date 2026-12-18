# Tasks

## 1. Deadline runs

- [x] 1.1 Add the deadline pass to `simulate()` (own generator, same skeleton), with the fit check of design decision 2 and the current/in-progress visit always kept, returning per-event done counts and per-run leave-for-port, arrival and earliest-arrival; verify tests for "Late stations skipped, nearby one kept", "Current visit kept", "No planned arrival" (no pass) and that the as-written events are identical with and without the pass
- [x] 1.2 Compute `fits_share`, likely-dropped events, leave-for-port, arrival, on-time share and `can_meet`; verify tests for "Event dropped in most runs", "Leave for port by" and "Deadline cannot be met"
- [ ] 1.3 Document the deadline view in the README's "Cruise start and end" section; verify the README example list with an Arrive time produces a deadline block in `run --once`

## 2. Schedule data file and pages

- [x] 2.1 Write `fits_share` on each upcoming event and `cruise_times.deadline` to `schedule.json` (null without a pass); verify tests for "Deadline data" and for a list without a planned arrival
- [ ] 2.2 Full schedule: "Fits" column, likely-dropped rows marked, header line with leave-for-port and the dropped count (or "cannot be met"); verify in headless Chrome on a schedule with dropped events and one where all fit
- [ ] 2.3 Large-print display: likely-dropped stations marked with their share, footer leave-for-port; verify in headless Chrome at `#display` and `#display?n=5`
- [ ] 2.4 Edit view: mark likely-dropped rows in the draft predictions; verify in headless Chrome that deleting a station before a likely-dropped one clears its mark in the draft ("Removing a station makes room")

## 3. Integration

- [ ] 3.1 Run the AR106 list (WHOI Depart/Arrive) with `run --once`; verify the dropped events, leave-for-port time and on-time share are plausible against the plan's last day, and record them in the PR description
- [ ] 3.2 Run `uv run ruff check src tests`, `uv run ruff format --check src tests` and `uv run pytest -m "not network"`; verify all pass

## Workflow follow-up

- Implement after `add-cruise-start-end` is merged (and preferably after `weight-same-vessel-history`), on a new branch off `main`.
- Archive after `add-cruise-schedule-predictor` and `add-cruise-start-end`.
