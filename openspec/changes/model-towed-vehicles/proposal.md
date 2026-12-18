# Proposal

## Why

On NES-LTER cruises a Stingray tow is the ship's only work for its duration (often 6–15 hours), and it ends somewhere else: the tow runs along the transect from one station to another. aibol currently treats Stingray as non-blocking gear, so a tow takes no time in the prediction, the ship is assumed to still be at the tow's start afterwards, and past tows are counted as slow transit. For a tow-heavy cruise such as AR106 (5 tows in 6 days), every prediction after the first tow is wrong unless the user pins it with expected start times.

## What Changes

- Activities in the mapping table can be marked as **tows**: they block the ship, move it from a start station to an end station, and carry handling allowances for deployment before the tow and recovery after it (`tow: true`, `deploy_min`, `recover_min`). Sting Ray becomes a tow (it is non-blocking today).
- The events list gains optional `end_station`, `end_latitude` and `end_longitude` columns, used by tow rows. A tow with no end station ends where it started (an adaptive tow or a vertical profile).
- Prediction budgets each tow as deployment allowance + time in the water + recovery allowance, and continues from the tow's end station. Time in the water is the row's `duration_min` when given, otherwise the start-to-end distance divided by a tow speed drawn from past tows.
- A tow in progress (deploy logged, no recover yet) is predicted to end at its planned length or, without one, when the ship covers the rest of the distance at tow speed, plus the recovery allowance.
- History: a tow-speed distribution is built from past tows' deploy and recover positions and times, with excluded tows listed. Station-to-station transit legs that contain a tow are no longer used as transit samples, and tows are not used as ordinary activity-duration samples.
- `check-plan`, the schedule data file, the schedule pages and the edit view show tows as start → end, with their deploy and recovery times.
- Behaviour change for existing lists: Stingray rows now take ship time. A Stingray row with neither an end station nor `duration_min` has no estimate and is reported. The file format stays compatible (the new columns are optional).

## Capabilities

### New Capabilities
<!-- none -->

### Modified Capabilities
These capabilities are defined by the in-progress change `add-cruise-schedule-predictor`, which has not been archived yet, so `openspec/specs/` is empty. The deltas here add requirements to the same capability paths.
- `cruise-plan`: tow rows with an end station; tows end a station visit; validation and reporting of tow rows.
- `event-log`: tows reconstructed from deploy/recover with start and end positions; current status shows a tow in progress.
- `duration-model`: tow-speed distribution; transit legs exclude tows; tows excluded from activity-duration samples; deployment and recovery allowances.
- `schedule-prediction`: tows budgeted as blocking work that moves the ship; tow in progress.
- `schedule-website`: tows shown as start → end with deploy and recovery times; end station editable in the edit view.

## Impact

- Mapping table: `src/aibol/data/instruments.yaml` (Sting Ray entry), `src/aibol/events/normalize.py` (new rule fields).
- Events list: `src/aibol/plan/load.py`, `plan/models.py` (`PlanRow`, `Plan.visits`), `plan/store.py` (`COLUMNS`), CLI `check-plan` output.
- Event log and history: `src/aibol/events/activities.py` (end position), `events/visits.py` (`build_visits`, `transit_legs`), `history.py`.
- Models: `src/aibol/model/durations.py`, `model/transit.py`, a new tow-speed model.
- Prediction: `src/aibol/predict/simulate.py`, `predict/runner.py`, `predict/schedule.py` (data file fields), `predict/backtest.py`.
- Web: `src/aibol/web/static/edit.js`, `app.js`, `index.html`.
- Configuration: tow-speed plausibility limits; README sections on the events list and the mapping table.
- No new dependencies. Cached history needs no rebuild: tows are rebuilt from the cached event log.
