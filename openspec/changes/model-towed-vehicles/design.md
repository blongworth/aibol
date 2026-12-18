# Design

## Context

See proposal.md for why. Current state that shapes the approach:

- The mapping table (`instruments.yaml`) gives each activity `pairing`, `infer_end` and `blocking`. Sting Ray is `deploy-recover`, `blocking: false`. Non-blocking activities get 0 minutes in the simulation, are left out of station visits, and are attached to visits only for status matching (`_visit_candidates`).
- An `Activity` keeps only its start position (from the deploy event). The recover event's position is read but dropped.
- `transit_legs()` pairs consecutive station visits. A tow between two visits is invisible to it, so its hours count as slow transit.
- `Plan.visits` merges consecutive rows at the same station. The simulation walks visits as transit → arrive → approach → activities → overhead → depart, then sets the ship's position to the visit's station.
- Events-list columns are fixed lists in two places: `plan/load.py` (`REQUIRED`/`OPTIONAL`) and `plan/store.py` (`COLUMNS`, used by drafts, publish and backups).
- Cached history (`data/history/events.parquet`) has 119 deploy/recover Sting Ray pairs over 24 cruises: 2–11 h (P10–P90, median 6.2 h), median 25.6 nm start to end, median 4.4 kn made good for tows over 1 h; 16 exceed the 600-minute activity cap; one AT46 tow spans 98 h over 1.3 nm. The log has no events for handling before deployment or after recovery.
- The base change `add-cruise-schedule-predictor` is not archived, so `openspec/specs/` is empty; this change adds requirements to the capability paths that change defines.

## Goals / Non-Goals

**Goals:**
- Tows take ship time, move the ship, and stop distorting transit speeds.
- A planned tow length is honoured; without one, the tow length follows from distance and observed tow speed.
- Existing events lists keep loading unchanged.

**Non-Goals:**
- Learning deployment and recovery handling times from the track (allowances are configured; see Open Questions).
- Modelling other towed gear beyond marking it `tow: true` in the table (nothing else is a transect tow today).
- Splitting history legs around a tow into two usable transit legs (they are dropped; see Decisions).
- Changing how manual expected starts blend with the model.

## Decisions

**1. `tow: true` in the mapping table, not a new `pairing` or a hard-coded instrument name.**
A tow is still deploy-recover paired; what differs is that it blocks the ship and moves it. A flag keeps pairing logic untouched and lets other gear become a tow by configuration. `deploy_min` and `recover_min` live beside it so each towed instrument carries its own handling time. A tow implies `blocking: true`; loading the table SHALL reject `tow: true` with `blocking: false`.
*Alternative:* a global `[model] tow_deploy_min` setting. Rejected: handling differs by gear, and the table already holds per-activity behaviour.

**2. `end_station` / `end_latitude` / `end_longitude` and `end_time` columns, read like `station` and `expected_start`.**
Same lookup, same unknown-station rule, same conflict warning, same time parsing (no offset means the display time zone), so users learn nothing new. Empty end station means "stays where it started", which covers adaptive tows and vertical profiles without a special value. `end_time` is a clock time and `duration_min` a length; both are kept because plans use both ("tow until 21:00", "tow for 6 h"), and they behave differently when deployment slips (an end time shortens the tow, a length does not).
*Alternative:* a separate tow table or a "to" row after the tow. Rejected: it breaks the one-row-per-activity model the edit view, drafts and accuracy records rely on.

**3. A tow row closes its visit.**
`Plan.visits` ends the current visit after a tow row; the next row starts a new visit even at the same station. A tow that starts at the current visit's station joins it, so "L11 CTD, L11 Bongo, L11 tow" stays one visit with no transit before the tow. The visit's end position becomes the tow's end position; the simulation already measures each transit from the previous position, so it only needs that position set correctly.

**4. Handling allowances replace approach/overhead around a tow; they don't stack.**
For a visit ending in a tow: approach (if arriving) → station activities → deployment allowance → time in the water → recovery allowance → depart from the end position. The station overhead draw is skipped for such visits, because history's overhead (time on station after the last activity) is largely the time spent preparing whatever comes next — here, the deployment. A tow-only visit skips the approach draw too.
*Alternative:* keep overhead and add allowances on top. Rejected: double-counts handling by roughly 30–60 minutes per tow.

**5. Time in the water: the first end condition reached, per simulation run.**
Tows are planned to end at a station, at a clock time, or after a length; a row may give several, and the tow stops at whichever comes first. In each run: time to the station = distance ÷ drawn tow speed; time to the end time = `end_time` − that run's deployment time (floored at 0, with a note when deployment comes after it); length = `duration_min`. The run uses the minimum. A planned limit is better information than history's spread of tow lengths (2–11 h, which reflects different plans), and distance ÷ speed uses the steadier quantity (~4.4 kn) with a real P10–P90. The tow's basis is the weakest of the conditions given (history for distance with enough tows, manual for an end time, plan-based for a length), so a planned tow gives later events no interval; that is the honest label for a limit nobody measured.
*Alternatives:* a fixed precedence (length beats station, say) — rejected, it ignores the user's rule that the first limit reached ends the tow; treating a planned limit as exact and keeping the history basis — rejected for now, it would show intervals that depend on an unmeasured number.

**5a. End position: the end station if reached, otherwise part-way along the tow line.**
When a run ends by time or length before reaching the end station, the ship is at the point along the great-circle line from start to end station at the distance covered (drawn speed × time in the water); the next transit starts there, in that run. With no end station the ship stays at the start. The schedule data file reports the end condition that comes first in most runs and the median distance covered, so the page can say "toward L1" and the transit after it is consistent with the runs.
*Alternative:* always put the ship at the end station. Rejected: a tow cut short 20 nm early would understate the next transit by hours.

**6. Allowances do not change the basis.**
They are fixed configuration, like the station radius, and small next to the tow. Marking them plan-based would remove intervals from every event after every tow, including tows estimated from history. The allowances are listed with each tow's estimate so they stay visible.

**7. Tows are separate from visits and durations in history.**
`build_activities` keeps the recover position (`end_lat`, `end_lon`) and resolves an end station within the radius. `build_visits` already skips non-blocking activities; it skips tows explicitly instead (a tow is now blocking). `transit_legs` drops any leg whose departure–arrival interval overlaps a tow and counts them. `DurationModel._add_activity` skips tows, so the 600-minute cap no longer misreports long tows as outliers. A new `TowSpeedModel` takes complete tows, applies the exclusion checks (positions present, ≥ 60 min, ≥ 2 nm, speed within the plausible range) and lists exclusions like `DurationModel.excluded`.
*Alternative:* split legs that contain a tow into "before tow" and "after tow" legs using the track. Deferred: it needs arrival/departure detection around tow ends and recovers few samples.

**8. Tow in progress: the first end condition from now.**
Remaining time in the water = min(remaining distance from the ship's live position to the end station ÷ drawn tow speed, `end_time` − now, `duration_min` − elapsed), floored at 0, then the recovery allowance. Elapsed counts from the logged deploy, which matches `duration_min` meaning time in the water. The end position is the end station if reached, otherwise the live position advanced along the line by the distance still to cover. The current-state logic reports no current station during a tow, so the next visit's transit is measured from the tow's end, not the ship's position.

**9. Plausible tow speed range in `[thresholds]`.**
`tow_speed_min_kn` (default 1.5) and `tow_speed_max_kn` (default 7) bound both history samples and the `check-plan` warning for planned tows, so one setting governs both.

## Risks / Trade-offs

- [Logged deploy/recover may not mean "in the water"/"on deck" on every cruise] → Allowances are per-instrument and easy to tune; the accuracy report (`aibol accuracy`) shows whether tow starts and ends are systematically early or late.
- [Planned limits remove intervals after the first tow on tow-heavy cruises] → Give only an end station for tows that run to a station, to get history-based lengths; the README explains the trade-off.
- [An adaptive tow with an end time but no end station is assumed to end at its start, but really wanders] → The next transit may be off by the distance it drifted; once the tow is under way, the live position replaces the assumption.
- [The reported end condition is a majority over runs, so a tow near the boundary may flip between "→ L1" and "toward L1" between refreshes] → The data file also gives the share of runs ending each way, so the page can show both when the split is close.
- [Dropping legs that contain a tow shrinks the transit sample] → The count of dropped legs is reported; transit speed already falls back to the configured default below `min_samples`.
- [Old lists with Stingray rows and no end condition lose their estimate] → `check-plan` and the page report it per row; adding an end station, end time or `duration_min` fixes it.
- [Blocking events logged during a tow (e.g. CTD casts between tow segments on EN649)] → They stay their own activities and duration samples; the tow's time in the water includes them, which only affects that tow's speed sample (it may be excluded as too slow).

## Migration Plan

- Archive `add-cruise-schedule-predictor` before archiving this change, so its capability specs exist when these deltas apply.
- Ship the mapping-table change with the code: Sting Ray becomes `blocking: true`, `tow: true`, `deploy_min: 30`, `recover_min: 30`. A local `instruments` override file keeps working; it needs the same fields to get tow behaviour.
- No history rebuild: tows and the tow-speed model are rebuilt from the cached event log on start.
- Existing events lists load unchanged. For AR106, give the five Stingray rows their end stations and planned end times from the cruise plan's timeline, and remove the `expected_start` anchors that only existed to hold time for tows.
- Rollback: revert the code and the mapping-table entry; the new columns in a list are then reported as unknown and ignored.

## Open Questions

- Default allowances: 30 minutes each is a placeholder until Stingray handling times on Armstrong are known; changing them is a table edit.
- Whether to learn allowances from the track later (time between the ship slowing and the logged deploy, and between the logged recover and regaining transit speed).
