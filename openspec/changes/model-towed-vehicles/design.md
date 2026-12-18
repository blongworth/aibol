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

**2. `end_station` / `end_latitude` / `end_longitude` columns, resolved exactly like `station`.**
Same lookup, same unknown-station rule, same conflict warning, so users learn nothing new. Empty end station means "ends where it started", which covers adaptive tows and vertical profiles without a special value.
*Alternative:* a separate tow table or a "to" row after the tow. Rejected: it breaks the one-row-per-activity model the edit view, drafts and accuracy records rely on.

**3. A tow row closes its visit.**
`Plan.visits` ends the current visit after a tow row; the next row starts a new visit even at the same station. A tow that starts at the current visit's station joins it, so "L11 CTD, L11 Bongo, L11 tow" stays one visit with no transit before the tow. The visit's end position becomes the tow's end position; the simulation already measures each transit from the previous position, so it only needs that position set correctly.

**4. Handling allowances replace approach/overhead around a tow; they don't stack.**
For a visit ending in a tow: approach (if arriving) → station activities → deployment allowance → time in the water → recovery allowance → depart from the end position. The station overhead draw is skipped for such visits, because history's overhead (time on station after the last activity) is largely the time spent preparing whatever comes next — here, the deployment. A tow-only visit skips the approach draw too.
*Alternative:* keep overhead and add allowances on top. Rejected: double-counts handling by roughly 30–60 minutes per tow.

**5. Time in the water: `duration_min` first, else distance ÷ drawn tow speed.**
Tows are run to a plan (a set line or a set number of hours), so a planned length is better information than any history draw; history's spread of tow lengths (2–11 h) reflects different plans, not uncertainty about one tow. Without a planned length, distance ÷ speed uses the steadier quantity (speed, ~4.4 kn) and gives a real P10–P90. A planned tow is marked plan-based, which means events after it get no interval; that is the honest label for a length nobody measured, and the existing gating rules already handle it.
*Alternative:* treat a planned tow length as exact and leave the basis unchanged. Rejected for now: it would show history-based intervals that depend on an unmeasured number.

**6. Allowances do not change the basis.**
They are fixed configuration, like the station radius, and small next to the tow. Marking them plan-based would remove intervals from every event after every tow, including tows estimated from history. The allowances are listed with each tow's estimate so they stay visible.

**7. Tows are separate from visits and durations in history.**
`build_activities` keeps the recover position (`end_lat`, `end_lon`) and resolves an end station within the radius. `build_visits` already skips non-blocking activities; it skips tows explicitly instead (a tow is now blocking). `transit_legs` drops any leg whose departure–arrival interval overlaps a tow and counts them. `DurationModel._add_activity` skips tows, so the 600-minute cap no longer misreports long tows as outliers. A new `TowSpeedModel` takes complete tows, applies the exclusion checks (positions present, ≥ 60 min, ≥ 2 nm, speed within the plausible range) and lists exclusions like `DurationModel.excluded`.
*Alternative:* split legs that contain a tow into "before tow" and "after tow" legs using the track. Deferred: it needs arrival/departure detection around tow ends and recovers few samples.

**8. Tow in progress: planned remainder, else distance remaining.**
With `duration_min`: remaining = max(0, planned − elapsed) + recovery allowance. Without: remaining distance from the ship's live position to the end point ÷ drawn tow speed + recovery allowance. Elapsed counts from the logged deploy, which matches `duration_min` meaning time in the water. The current-state logic reports no current station during a tow, so the next visit's transit is measured from the tow's end, not the ship's position.

**9. Plausible tow speed range in `[thresholds]`.**
`tow_speed_min_kn` (default 1.5) and `tow_speed_max_kn` (default 7) bound both history samples and the `check-plan` warning for planned tows, so one setting governs both.

## Risks / Trade-offs

- [Logged deploy/recover may not mean "in the water"/"on deck" on every cruise] → Allowances are per-instrument and easy to tune; the accuracy report (`aibol accuracy`) shows whether tow starts and ends are systematically early or late.
- [Plan-based planned tows remove intervals after the first tow on tow-heavy cruises] → Leave `duration_min` empty for tows with a set end station to get history-based lengths; the README explains the trade-off.
- [Dropping legs that contain a tow shrinks the transit sample] → The count of dropped legs is reported; transit speed already falls back to the configured default below `min_samples`.
- [Old lists with Stingray rows and no end station or duration lose their estimate] → `check-plan` and the page report it per row; adding `duration_min` fixes it.
- [Blocking events logged during a tow (e.g. CTD casts between tow segments on EN649)] → They stay their own activities and duration samples; the tow's time in the water includes them, which only affects that tow's speed sample (it may be excluded as too slow).

## Migration Plan

- Archive `add-cruise-schedule-predictor` before archiving this change, so its capability specs exist when these deltas apply.
- Ship the mapping-table change with the code: Sting Ray becomes `blocking: true`, `tow: true`, `deploy_min: 30`, `recover_min: 30`. A local `instruments` override file keeps working; it needs the same fields to get tow behaviour.
- No history rebuild: tows and the tow-speed model are rebuilt from the cached event log on start.
- Existing events lists load unchanged. For AR106, add end stations to the five Stingray rows and remove the `expected_start` anchors that only existed to hold time for tows.
- Rollback: revert the code and the mapping-table entry; the new columns in a list are then reported as unknown and ignored.

## Open Questions

- Default allowances: 30 minutes each is a placeholder until Stingray handling times on Armstrong are known; changing them is a table edit.
- Whether to learn allowances from the track later (time between the ship slowing and the logged deploy, and between the logged recover and regaining transit speed).
