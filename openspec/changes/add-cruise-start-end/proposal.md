# Proposal

## Why

The schedule shows when the next stations will happen, but not when the cruise starts or when the ship will be back in port. That end time is what the science party and the ship plan around: whether the work fits in the days left, and when to cut a station. Today there is no place to enter the planned departure and arrival, and no prediction of the return.

## What Changes

- Two new kinds of events-list row: **Depart** (the first row) and **Arrive** (the last row), each at a port station (for example WHOI, with coordinates when the port is not in the station list). Their `expected_start` holds the planned departure and the planned arrival. They are entered and edited like other rows, including in the edit view.
- The mapping table gets `Depart` and `Arrive` entries marked as cruise start and cruise end, so the names are recognized like other event names.
- `check-plan` checks that there is at most one Depart row and it is first, at most one Arrive row and it is last, and that the planned arrival is after the planned departure, and prints the cruise's planned start and end.
- Prediction:
  - before sailing, the schedule starts from the planned departure (or now, if that has passed and the ship has not left)
  - the predicted cruise end is the end of the last event plus the transit from there to the arrival port, with a P10–P90 range under the usual basis rules
  - the output flags a predicted end later than the planned end, with how late and the share of runs that are late
- The Depart row is marked done when the ship has left the port: the track shows it outside the port circle, or the event log has an activity this cruise. The departure time is recorded when the track shows it.
- `schedule.json` gets a `cruise_times` block with the planned and actual start, and the planned and predicted end (with range, basis and lateness). Depart and arrive appear as events in the events list.
- The full schedule shows cruise start and end in its header block and as the first and last rows of the table. The large-print display shows the predicted cruise end (and planned end) in its footer, and the planned departure in its status line before sailing.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

These capabilities are defined by `add-cruise-schedule-predictor`, which is not archived yet, so `openspec/specs/` is still empty. The deltas here only add requirements, as with `model-towed-vehicles`.

- `cruise-plan`: Depart and Arrive rows, their planned times, placement rules, and how the Depart row is marked done.
- `schedule-prediction`: start from the planned departure before sailing; predicted cruise end with range; late flag against the planned end.
- `schedule-website`: cruise start and end in the schedule data file, the full schedule view and the large-print display; planned-time label for Depart and Arrive rows in the edit view.

## Impact

- Code:
  - `data/instruments.yaml` and `events/normalize.py` (cruise start/end entries)
  - `plan/load.py` and `plan/models.py` (port rows, validation, kept out of station visits, status)
  - `predict/simulate.py` (departure floor, final transit to port)
  - `predict/schedule.py` and `predict/runner.py` (`cruise_times` block, depart and arrive events)
  - `cli.py` (`check-plan` lines)
  - `web/static/app.js`, `edit.js`, `style.css` (display)
  - README events-list section
- `schedule.json` gains a `cruise_times` block and two event kinds (`cruise-start`, `cruise-end`). Readers that ignore unknown keys and kinds are unaffected.
- Existing events lists without Depart or Arrive rows behave exactly as today. The pages show no cruise start or end for them.
- No new dependencies. No history rebuild.
