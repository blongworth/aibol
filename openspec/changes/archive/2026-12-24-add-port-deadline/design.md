# Design

## Context

See proposal.md for why. What shapes the approach (as of `add-cruise-start-end`):

- **The simulation walk.** `simulate()` builds an event skeleton once (`plan_steps`: per visit, an arrive event, steps and a depart event). Then each run walks the visits: transit → approach → activities (tows via `_step_tow`) → overhead. It keeps `t`, `lat`, `lon` and `on_circle`, and then, with an Arrive row, adds the return leg (`rng_end`).
- **Per-run results.** Each event's per-run times are lists (`starts`, `ends`) summarized by `summarize()`.
- **Fixed points.** The departure floor (`t0`) and the expected-start blending happen inside the walk. The first visit may be the one the ship is on (`here_now`), or have a row in progress.
- **Output.** `schedule.py` writes `cruise_times.end` with `late`, `late_min` and `late_share`. Draft predictions in the edit view go through the same runner (`predict_draft`).

## Goals / Non-Goals

**Goals:**
- Show what fits before the planned arrival, run by run, without touching the events list or the as-written prediction.
- Use the same models and draws as the as-written prediction, so the two are comparable.

**Non-Goals:**
- Shortening events to fit. Tows with an `end_time` already shorten when started late. Station work is not shortened, because the model cannot know which casts would be cut.
- Priorities, or choosing the best set of stations to keep. Visits are tried in list order. The user decides what to cut; the page shows the consequence of the order as planned.
- Recording deadline predictions for `aibol accuracy`.
- A deadline on the departure side.

## Decisions

**1. A second pass with its own random generator, sharing the skeleton.**
`simulate()` gains a deadline pass when `arr` is pending with a planned time. It runs after the as-written pass, over the same `plan_steps`, with `random.Random(seed + 2)`.

The pass does not write into the existing `starts`/`ends` lists. It records:
- per event, `done` counts
- per run: the leave-for-port time, the arrival time, and whether the earliest possible arrival already misses

These go on a `DeadlineRuns` object returned alongside the events (`events, deadline = ...`, or stored on the `cruise-end` event, as `TowRuns` is on tows).

*Alternative:* one pass that also tracks the deadline. Rejected: skipping changes `t` and the position, so the as-written times would no longer be as-written.

**2. Fit check: tentatively walk the visit, then draw the trip home.**
For each visit in a run:
- save `(t, lat, lon, on_circle)`
- walk the visit exactly as the as-written pass does, including the transit to it, approach, activities or tow, and overhead
- draw the transit home from the visit's end position, ending at the port circle (the same rule as the return leg)
- if `t + home ≤ deadline`, commit the visit and remember `home` as this run's candidate final leg
- otherwise restore the saved state and mark the visit skipped for this run

The first visit is always committed when it is `here_now` or has a row in progress. Before any visit, the run draws a home leg from the start position as the "go now" candidate.

After the last visit:
- leave-for-port is `t`
- the arrival is `t` plus the candidate home leg from the last committed point

Draws are per run, as everywhere else in the model, so the check and the outcome come from the same world. The check is greedy in list order: a visit that doesn't fit is skipped and later ones are still tried, which is the "skip what doesn't fit" policy.

**3. Shares and "likely dropped".**
- `fits_share` = runs in which the event's visit was committed ÷ `n_runs`. Arrive, activity and depart events of a visit share it.
- Events of the current or in-progress visit get 1.0.
- Likely dropped means `fits_share < 0.5`.
- With no deadline pass, `fits_share` is null.

**4. The `deadline` block in `cruise_times`.**

```json
"deadline": {
  "planned": "<planned arrival>",
  "leave_for_port": "<median>",
  "arrive": "<median>",
  "on_time_share": 0.93,
  "can_meet": true,
  "dropped": ["<event ids with fits_share < 0.5>"],
  "n_dropped": 4
}
```

- `can_meet` is false when the median earliest possible arrival (after any visit that can't be skipped) is after the planned time.
- The times are medians without ranges. The deadline summary is a decision aid, not an interval estimate, and the full plan's ranges stay on the events.
- The block is null without a deadline pass.

**5. Display.**
- **Full schedule:**
  - a "Fits" column showing `fits_share` as a percentage on upcoming rows
  - rows under 50% get a `dropped` class: greyed, with the text "likely dropped"
  - a header line under Cruise end: "On time: leave for port by Sat 9 Jan 12:10 · 4 events likely dropped" (or "cannot be met even going straight to port")
- **Large print:** a shown station whose events are all under 50% gets "won't fit · 30%" in its sub-line and a dimmed row. The footer adds "on time: leave for port by …".
- **Edit view:** the predicted-start cell gets "likely dropped (30%)" for those rows. Draft predictions come from `predict_draft`, so they need no new endpoint.

**6. Changing the arrival during the cruise.**
Editing the Arrive row's `expected_start` (in the edit view or the file) re-predicts within `plan_check_s`, like any edit. The deadline follows the planned time, and nothing else in the list changes.

## Risks / Trade-offs

- **Greedy list order can keep a small late station and drop a larger earlier one in the same run.** That matches "skip what doesn't fit", and the user controls order in the edit view.
- **A visit near 50% flips between "fits" and "likely dropped" across refreshes.** Mitigation: the percentage is shown, so a flip from 52% to 48% is visibly small.
- **The fit check uses the same models whose bias the vessel change addresses.** Mitigation: implement after `weight-same-vessel-history` if possible, and compare the AR106 output before and after.
- **Prediction time grows about 2× with a planned arrival.** It is still under a second at 2000 runs, and `n_runs` can be lowered.
- **The trip home ends at the port circle** (the station radius), so arrival is slightly early by a few minutes of harbour approach. This is the same as the as-written return leg.

## Migration Plan

- Depends on `add-cruise-start-end` (merge PR #3 first). Implement on a new branch off `main` after that.
- No settings or file changes. Lists with an Arrive row and a planned time get the deadline view automatically.
- Rollback: revert the code. `schedule.json` loses `fits_share` and `deadline`, and the pages ignore their absence.
