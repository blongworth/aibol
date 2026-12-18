# Design

## Context

See proposal.md for the motivation. The current state that shapes the approach:

- **Events list rows.** Each row is resolved through the mapping table (`instruments.yaml`, `Normalizer`) to an activity with `pairing`, `blocking`, `infer_end`, and the tow fields.
  - An unmapped event loads with a warning and is treated as a blocking activity.
  - `expected_start` is blended with the model's start by `manual_weight`.
- **Visits.** `Plan.visits` groups rows into station visits. `simulate()` walks the visits as transit → approach → activities → overhead, starting at `t = 0` (now) from the ship's live position. Every event's times are minutes after now, one per run.
- **Status.** `apply_status` matches plan visits to logged visits and tows to logged tows. The runner has the ship track (`ship.track`, about 24 h, with `Track.departure()`/`arrival()` circle lookups) and the cruise log.
- **Schedule file.** `schedule.json` is built in `predict/schedule.py`. It has an `events` list with `kind` (`arrive`, `activity`, `depart`) and top-level blocks (`ship`, `current`, `sources`, `plan`). The page (`app.js`) renders:
  - the large-print view: status line, next N visits, footer
  - the full schedule: header `<dl>`, sources table, event table
- **Columns.** The column set is fixed in `plan/load.py` and `plan/store.py`. `expected_start` is already a `TIME_COLUMNS` field in the edit view.
- **Base change.** `add-cruise-schedule-predictor` is not archived, so the deltas only add requirements to its capability paths.

## Goals / Non-Goals

**Goals:**
- Planned start and end are entered in the events list. No new columns or settings are needed.
- The cruise end is predicted with the same model and the same interval rules as every other event.
- Lists without cruise rows are unchanged, byte for byte, in their predictions.

**Non-Goals:**
- Predicting the end when the list has no Arrive row. "When does the last event end" is already in the table.
- Recording cruise-end predictions in `predictions.parquet` or scoring them in `aibol accuracy` and `backtest`. History has no port arrivals to score against. Can be added later.
- Multi-port cruises (a mid-cruise port call). Only one Depart and one Arrive are allowed.
- Warning that the remaining work does not fit before the planned end, or suggesting what to cut. The late flag and late share are the signal.

## Decisions

**1. Depart and Arrive are mapping-table entries with `cruise: start | end`, not special-cased names.**
The entries look like this:

```yaml
Depart: {names: [Depart, Departure, Sail], pairing: instant, blocking: false, cruise: start}
Arrive: {names: [Arrive, Arrival, Return], pairing: instant, blocking: false, cruise: end}
```

- Name matching (case, aliases) and the edit view's event suggestions come for free.
- `blocking: false` keeps them out of `build_visits` if an Elog ever logs such an event.
- `_rule()` rejects `cruise` together with `tow`, and any value other than start or end.

`PlanRow` gets `cruise: Literal["start", "end"] | None`.

*Alternative:* a `[cruise]` section in aibol.toml with times and port. Rejected: the user chose rows in the events list, which are editable in the edit view and travel with the list.

**2. `expected_start` is the planned time on cruise rows, and is not blended.**
This reuses the existing column and edit-view field with no store or format change. On activity rows, `expected_start` is a soft hint that is blended in. On cruise rows it is a constraint:
- the departure is a floor on when the schedule can start
- the arrival is the target the prediction is compared with

The loader rejects `duration_min` and the tow columns on cruise rows.

*Alternative:* new `planned_start`/`planned_end` columns. Rejected: two more columns in every list, used on two rows.

**3. Cruise rows are not visits.**
- `Plan.visits` skips rows with `cruise` set.
- Placement rules (Depart first, Arrive last, one each) are checked in `parse_plan`, so visits are unaffected.
- `Plan` gets `depart` and `arrive` properties that return the row or None.

**4. Departure floor: shift the clock, don't add a transit leg.**
While Depart is pending, each run starts at `t0 = max(0, planned − now)` instead of 0. The start position is the port (not the live position) when the ship is inside the port circle or has no position. When the floor is in the past and the ship is still in port, the depart event gets the note "departure is later than planned".

The floor is fixed (no spread) and keeps basis `history`. It is a schedule fact, not an estimate, and marking it `manual` would strip intervals from the whole cruise before sailing.

*Alternative:* blend it like any `expected_start`. Rejected: a planned departure tomorrow morning would count only partly, and the schedule would start "now" at the dock.

**5. Cruise end: one more transit per run, after the last visit.**
After the visit loop, each run adds a transit leg from the run's final `(lat, lon)` to the Arrive port, using `transit.leg()` like any other leg. There is no approach or overhead. The leg ends at the port circle, which is close enough for a dock that is a point.

- The `cruise-end` `PredEvent` collects the per-run end times.
- Its basis is `weakest(running, transit basis)`.
- `late_min` is the median minus the planned time; `late_share` is the share of runs after the planned time.

Because the leg starts from the run's final position, a last tow that stops short is handled correctly (see `model-towed-vehicles` 5a). If nothing is pending, the leg runs from the live position at now.

**6. Departure status from the track, falling back to the log.**
`apply_status` marks Depart:
- **done**, with `actual_start = track.departure(port, radius)`, when the track shows the ship leaving the port circle
- **done**, with no time, when the cruise log has any complete or in-progress activity
- pending otherwise

`status: done` overrides as usual. Arrive is never auto-marked done. When the ship docks, aibol is stopped or the list is replaced for the next cruise. A manual `status: done` on Arrive hides the prediction and shows the planned time.

*Alternative:* depart done once the planned time has passed. Rejected: a late sailing would make the schedule start too early.

**7. `schedule.json`: a top-level `cruise_times` block plus two event kinds.**
The `cruise_times` block:

```json
"cruise_times": {
  "start": {"station", "planned", "actual", "departed"},
  "end": {"station", "planned", "start", "start_p10", "start_p90", "label", "late", "late_min", "late_share"}
}
```

- Each side is null when its row is missing.
- `start`/`start_p10`/`start_p90`/`label` follow the existing event fields and gating (`_gate`), so the page formats them with existing helpers.
- The `events` list gains `kind: "cruise-start"` (first) and `kind: "cruise-end"` (last), so the full schedule table shows them in order without a second code path.
- `upcomingVisits()` on the large-print view ignores these kinds.

The existing top-level `"cruise"` key already holds the cruise id string, so the new block is named `cruise_times` rather than replacing it, to avoid breaking readers of `data.cruise`.

**8. Display.**
Full schedule:
- header `<dl>` gains "Cruise start" ("WHOI, planned Sat 3 Jan 08:00 · left 08:40") and "Cruise end" ("~Sun 10 Jan 14:30 (P10–P90 …) · planned 12:00 · 2.5 h late")
- table rows show "Depart WHOI" and "Arrive WHOI"

Large-print:
- footer starts with "Cruise ends ~Sun 10 Jan 14:30 · planned 12:00"; a `late` class colours it when `late` is set
- while Depart is pending, the status line reads "Departs WHOI Sat 3 Jan 08:00"

Edit view: for cruise rows,
- the duration and tow cells are hidden
- the time input's title and placeholder say "Planned departure" or "Planned arrival"

**9. `late` threshold.**
`late` is true when the median is later than the planned arrival by more than `round_min` minutes. This avoids flagging noise at the display rounding. `late_share` is always reported, so the page could show "30% chance late" later without a data change.

## Risks / Trade-offs

- **The `expected_start` column means different things on different rows.** Mitigation: the edit view labels it per row, and the README states it. `check-plan` prints the cruise times so a mistake shows up.
- **The track covers only about 24 h, so the departure time is lost after a day.** Mitigation: the status is still done (from the log), and the departure time shows "unknown". The planned departure is still displayed.
- **A ship that leaves the dock briefly (shifting berth, a test run) marks Depart done early.** Mitigation: the schedule then starts from now rather than the planned departure, which is visible on the page; the departure time can be corrected by hand only by waiting for the real departure. This is rare enough not to model.
- **The transit to port uses the model's station-to-station speeds, though the return is often faster (no work) or slower (weather, pilot, waiting for the tide).** Mitigation: it is labelled like any transit, and the plan's arrival time stays visible beside it. A port-approach allowance can be added later if the backtest shows bias.
- **Prediction runs grow by one leg per run.** This cost is negligible.

## Migration Plan

- Ship the mapping-table entries with the code. A local `instruments` override needs the two entries to recognize Depart and Arrive (otherwise they load as unmapped activities, with a warning).
- Existing lists need no change. For AR106, add as first and last rows:
  - `WHOI,Depart,…,expected_start <planned departure>` (with WHOI coordinates)
  - `WHOI,Arrive,…,expected_start <planned arrival>`
- Rollback: revert the code. The two rows then load as unmapped events with a warning, so delete them.

## Open Questions

- The exact WHOI dock coordinates and a sensible port radius. These are data, entered on the rows.
- Whether to add WHOI to the bundled `stations.csv` so the rows need no coordinates. This is a data addition that can be made any time.
