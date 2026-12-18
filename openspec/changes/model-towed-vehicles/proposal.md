# Proposal

## Why

On NES-LTER cruises a Stingray tow is the ship's only work for its duration (often 6–15 hours), and it ends somewhere else: the tow runs along the transect from one station to another. aibol currently treats Stingray as non-blocking gear, so a tow takes no time in the prediction, the ship is assumed to still be at the tow's start afterwards, and past tows are counted as slow transit. For a tow-heavy cruise such as AR106 (5 tows in 6 days), every prediction after the first tow is wrong unless the user pins it with expected start times.

## What Changes

- Activities in the mapping table can be marked as **tows**: they block the ship, move it from a start station to an end station, and carry handling allowances for deployment before the tow and recovery after it (`tow: true`, `deploy_min`, `recover_min`). Sting Ray becomes a tow (it is non-blocking today).
- Tows are planned to end at a station, at a clock time, or after a planned length. The events list gains optional `end_station` (with `end_latitude`/`end_longitude` for unlisted points) and `end_time` columns for tow rows; `duration_min` gives a planned length. When a row gives more than one, the tow ends at whichever comes first. A tow with no end station runs from its start station and ends there (an adaptive tow or a vertical profile).
- Prediction budgets each tow as deployment allowance + time in the water + recovery allowance. Reaching the end station takes the start-to-end distance at a tow speed drawn from past tows. A tow that ends on time stops part-way along the line toward its end station, and the next transit starts from there.
- A tow in progress (deploy logged, no recover yet) is predicted to end at whichever of its end conditions comes first from now, plus the recovery allowance.
- History: a tow-speed distribution is built from past tows' deploy and recover positions and times, with excluded tows listed. Station-to-station transit legs that contain a tow are no longer used as transit samples, and tows are not used as ordinary activity-duration samples.
- `check-plan`, the schedule data file, the schedule pages and the edit view show tows as start → end, with their deploy and recovery times.
- Behaviour change for existing lists: Stingray rows now take ship time. A Stingray row with no end condition (no end station, `end_time` or `duration_min`) has no estimate and is reported. The file format stays compatible (the new columns are optional).

## Capabilities

### New Capabilities
<!-- none -->

### Modified Capabilities
These capabilities are defined by the in-progress change `add-cruise-schedule-predictor`, which has not been archived yet, so `openspec/specs/` is empty. The deltas here add requirements to the same capability paths.
- `cruise-plan`: tow rows with an end station, an end time and a planned length; tows end a station visit; validation and reporting of tow rows.
- `event-log`: tows reconstructed from deploy/recover with start and end positions; current status shows a tow in progress.
- `duration-model`: tow-speed distribution; transit legs exclude tows; tows excluded from activity-duration samples; deployment and recovery allowances.
- `schedule-prediction`: tows budgeted as blocking work that moves the ship; whichever end condition comes first; end position part-way along the tow line; tow in progress.
- `schedule-website`: tows shown as start → end (or "toward" the end station when they stop on time) with deploy and recovery times; end station and end time editable in the edit view.

## Impact

- Mapping table: `src/aibol/data/instruments.yaml` (Sting Ray entry), `src/aibol/events/normalize.py` (new rule fields).
- Events list: `src/aibol/plan/load.py`, `plan/models.py` (`PlanRow`, `Plan.visits`), `plan/store.py` (`COLUMNS`), CLI `check-plan` output.
- Event log and history: `src/aibol/events/activities.py` (end position), `events/visits.py` (`build_visits`, `transit_legs`), `history.py`.
- Models: `src/aibol/model/durations.py`, `model/transit.py`, a new tow-speed model.
- Prediction: `src/aibol/predict/simulate.py`, `predict/runner.py`, `predict/schedule.py` (data file fields), `predict/backtest.py`.
- Web: `src/aibol/web/static/edit.js`, `app.js`, `index.html`.
- Configuration: tow-speed plausibility limits; README sections on the events list and the mapping table.
- No new dependencies. Cached history needs no rebuild: tows are rebuilt from the cached event log.
