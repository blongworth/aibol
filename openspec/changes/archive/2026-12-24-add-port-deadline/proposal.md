# Proposal

## Why

The planned port arrival is fixed: the ship must be back on time, and stations are cut to make that happen. Today aibol predicts the cruise end as if every planned event were done (`add-cruise-start-end`). That says how late the full plan would be, but not what the cruise will actually look like: which stations won't fit and when the ship must head home.

People need that without editing the events list. The list is the plan, and choosing what to cut is their decision.

## What Changes

- When the events list has an Arrive row with a planned arrival, the prediction makes a second set of simulation runs with that arrival as a deadline:
  - in each run, a station visit is done only if the ship can finish it and still reach port by the planned arrival
  - a visit that doesn't fit is skipped, and later visits (perhaps nearer port) are still tried
- The visit the ship is on now is never skipped.
- From those runs, each upcoming event gets the share of runs in which it is done. Events done in fewer than half the runs are "likely dropped".
- The deadline view reports:
  - **leave for port by**: the median time the ship starts the final transit home
  - **predicted arrival**: the median, normally at or before the planned arrival
  - **on-time share**: runs arriving by the planned time
  - the list of likely-dropped events
- When even going straight home misses the planned arrival, it says so.
- The existing prediction is unchanged: times still assume the plan as written, and the cruise end still reports how late the full plan would be.
- Changing the Arrive time during the cruise moves the deadline at the next prediction. Events-list rows are never changed by this.
- `schedule.json`:
  - each event gets `fits_share`
  - `cruise_times` gets a `deadline` block
- Pages:
  - the full schedule shows a "fits" column, marks likely-dropped rows, and adds a header line "On time: leave for port by …, N events likely dropped"
  - the large-print display marks likely-dropped stations and adds the on-time summary to its footer
  - the edit view marks likely-dropped rows in its draft predictions, so the effect of an edit is visible before publishing

## Capabilities

### New Capabilities

None.

### Modified Capabilities

These capabilities are defined by `add-cruise-schedule-predictor` (not yet archived) and extended by `add-cruise-start-end`. The deltas only add requirements.

- `schedule-prediction`: deadline runs, skipping visits that don't fit, the share of runs each event is done, leave-for-port time, on-time share.
- `schedule-website`: the deadline data in the schedule data file, and the fits/dropped display on the full schedule, the large-print view and the edit view.

## Impact

- Code:
  - `predict/simulate.py`: a deadline pass that reuses the walk with a fit check
  - `predict/schedule.py` and `predict/runner.py`: `fits_share` and the `deadline` block
  - `web/static/app.js`, `edit.js`, `style.css`
  - README "Cruise start and end"
- Prediction time roughly doubles when an Arrive row with a planned time exists, since there are two passes. At 2000 runs this is still well under a second per prediction for a 50-row list.
- Depends on `add-cruise-start-end` (PR #3). Implement after it is merged.
- Lists without an Arrive row, or with no planned arrival, are unchanged.
