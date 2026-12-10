# Tasks

## 1. Project setup

- [x] 1.1 Set `requires-python = ">=3.14"` and `.python-version` to 3.14; add polars, httpx, pydantic, pyyaml and dev deps pytest, ruff via `uv add`; verify `uv sync` and `uv run python -c "import aibol"` succeed
- [x] 1.2 Create module skeleton (`plan/`, `sources/`, `events/`, `model/`, `predict/`, `web/`, `cli.py`) and the `aibol` CLI entry point with subcommand stubs; verify `uv run aibol --help` lists all subcommands
- [x] 1.3 Add `aibol.toml` config loading (pydantic settings with defaults from design.md); verify a unit test loads defaults and rejects an invalid threshold

## 2. Stations and NES-LTER history

- [x] 2.1 Implement the API v3 client with cursor pagination for `/data/events`, `/data/casts`, `/stations`; verify with a pytest using recorded responses that a multi-page fetch returns every row
- [x] 2.2 Implement the Parquet history cache and `aibol build-history` (cruise list configurable); verify the cache builds for en727 and predictions code reads it with network disabled
- [x] 2.3 Implement station lookup (case-insensitive name match, nearest station within radius); verify tests for "l5"→L5 and "L5 underway" at L5 coordinates

## 3. Event log normalization and activities

- [x] 3.1 Create `config/instruments.yaml` with canonical names and pairing rules for instruments seen in API v3; implement normalization reporting unmapped names; verify "Ring net"/"Ring Net" test and unmapped-name test
- [x] 3.2 Implement activity pairing (deploy/recover, start/stop, startSample/stopSample), inferred ends for deploy-only gear, unpaired flagging; verify tests for every event-log spec scenario
- [x] 3.3 Implement station-visit grouping and current status (current station, completed, in-progress); verify tests using an en727 event extract fixture
- [x] 3.4 Implement `EventSource` protocol with `CsvEventSource` and `HttpElogSource` (configurable URL; incremental read, de-duplication, staleness); verify tests with a fake HTTP server including the unreachable case

## 4. Ship state

- [x] 4.1 Implement sharp-tracker client for `/api/positions` returning typed fixes; verify against a mocked response of `{t, lat, lon, sog, cog}` rows
- [x] 4.2 Implement smoothed SOG, staleness/unavailable status, and implausible-fix flagging (adapting `distance_nm` from sharp-tracker `eta.py`); verify tests for each ship-state scenario

## 5. Cruise plan

- [x] 5.1 Define pydantic event-row/visit/plan models and CSV load with row-numbered validation errors and grouping of consecutive rows into visits; verify tests for minimal list, revisited station, invalid duration, and missing field
- [x] 5.2 Implement station resolution (case-insensitive, coordinates from station list, unknown-station error, conflict report) and event resolution via the name-mapping table; verify tests for each resolve-station and resolve-event scenario
- [x] 5.3 Implement done/skip status: in-order matching against event-log station visits, with `status` taking priority; verify matched-from-log and skipped-station tests
- [x] 5.4 Implement reload on file change that keeps the last valid list on error; verify station-added and invalid-edit tests
- [x] 5.5 Implement `aibol check-plan` and document the events-list format in README; verify the command prints resolved rows and statuses for the README example

## 6. Duration and transit models

- [x] 6.1 Implement activity duration distributions with sample counts, current-cruise weighting, outlier exclusion, plan fallback and no-estimate marking; verify tests for each duration-model scenario
- [x] 6.2 Implement station overhead distribution and transit speed distribution from historical legs; verify tests on fixture data
- [x] 6.3 Implement transit estimate (great-circle / speed, current-SOG for active leg, stopped-ship fallback); verify 24 nm @ 10 kn → 144 min test

## 7. Schedule prediction

- [x] 7.1 Implement Monte Carlo schedule walk from current state (conditional remaining time for in-progress activity, fixed seed); verify mid-transit and activity-overrun tests
- [x] 7.2 Implement basis tracking and interval gating (history / plan-based / no-estimate / stale); verify interval-shown, suppressed, and stale tests
- [x] 7.3 Implement `schedule.json` writer (atomic replace, input timestamps) and prediction log to Parquet; verify JSON schema test and atomic-write test
- [x] 7.4 Implement `aibol run` loop (polling, re-predict on new event or interval); verify with simulated sources that a new recover event triggers a new schedule within one interval
- [x] 7.5 Implement `aibol accuracy` (median absolute error, interval coverage); verify on a synthetic predicted-vs-actual fixture

## 8. Website

- [x] 8.1 Build the page shell (`index.html`/`app.js`/`style.css`, no external hosts): load `schedule.json`, 60 s polling, hash routing between `#display` and `#schedule` with links between them, schedule-age warning; verify with a fixture `schedule.json` that both addresses render and that browser dev tools show no external requests
- [x] 8.2 Build the large-print display view (next N station visits with the events at each, `display_count` from data with `#display?n=` override, local start, time until start, range, large stale warning); verify on a 1920×1080 screen at N=3 and N=5 that everything fits without scrolling and is readable from 6 ft, and that fewer remaining events leaves no placeholders
- [x] 8.3 Build the full schedule view (all events, UTC + local start/end, P10–P90 or label, done/skipped rows greyed, status panel with per-source freshness); verify against the fixture for interval, plan-based, and completed-row cases
- [x] 8.4 Implement `aibol serve` (GET/HEAD only, static + `out/`); verify a test that POST returns 405/501 and GET returns the page
- [x] 8.5 Document deployment, including opening `#display` on a wall screen, (`build-history` before sailing, `run` + `serve` services) in README; verify the documented commands start the site locally

## 9. Integration and calibration

- [x] 9.1 Implement `aibol backtest` replaying a past cruise (events + API v3 underway track) at fixed intervals; verify it reports error and P10–P90 coverage by lead time for en727
- [x] 9.2 Run backtests on at least three past cruises and record coverage in `docs/calibration.md`; verify coverage is near 80% or adjust the minimum sample size / weighting and document the change
- [x] 9.3 End-to-end check with the sharp-tracker NMEA simulator, a CSV event source and a CSV events list; verify the page updates as simulated events are appended

## 10. Manual edits

- [x] 10.1 Add `expected_start` to the events list (ISO 8601, no offset read in the display time zone); verify local-time and unreadable-time tests
- [x] 10.2 Blend expected starts in the simulation (lead-time weight, earliest-start clamp, `manual` basis downstream, weight and entered time in the output); verify far, closer, close and earlier-than-possible tests
- [x] 10.3 Add `GET`/`PUT /api/events` to `aibol serve` (JSON only, version check, validation, backup, `run.allow_edits`); verify save, invalid, conflict, disabled and other-POST tests
- [x] 10.4 Build the `#edit` view (add, delete, reorder, fields, predicted start beside expected start, station/event suggestions, errors shown); verify in a browser that a saved expected start appears as "manual" on the schedule

## 11. Drag-and-drop editing

- [x] 11.1 Add stable row ids (`id` column; `r<row>` when blank; duplicates rejected; assigned on save); verify id load, duplicate, assign-and-keep and reorder tests
- [x] 11.2 Re-predict within `run.plan_check_s` of an events list change without polling the ship or event log; verify the plan-only check test
- [x] 11.3 Keep the newest 200 backups; verify the pruning test
- [x] 11.4 Group the `#edit` view by visit with drag handles (pointer events), keyboard moves, locked done/in-progress rows, merge notes, auto-save of moves/adds/deletes, conflict replay, and ETA refresh after save; verify the move logic in Node and a move saved through the API updating the schedule within seconds
- [ ] 11.5 Verify drag and drop in a browser, with mouse and with touch

## 12. Drafts, publishing, one editor

- [x] 12.1 Split prediction into a snapshot and a side-effect-free prediction; predict drafts from the published snapshot without writing or logging; verify the draft-prediction test
- [x] 12.2 Add `PlanStore` (draft on disk with its base, publish with hand-edit check, discard, done at once, who published last, ids for files without them, backups); verify the store tests
- [x] 12.3 Add the edit lock (acquire, renew, release by beacon, take over, expiry); verify the takeover and expiry tests
- [x] 12.4 Serve the page from `aibol run` with the draft API; make `aibol serve` a read-only mirror; verify the API tests and a two-editor walkthrough against a running demo
- [x] 12.5 Rework the edit view: draft auto-save with predictions and how far each moved, Publish/Discard, done at once, read-only view with Take over, leave dialog; verify the logic in Node
- [x] 12.6 Show when the list was last edited, and by whom, on the full schedule and the display footer, and who is editing on the full schedule
- [ ] 12.7 Verify in two browsers: lock and takeover, leave dialog, publish and discard, done during a draft

