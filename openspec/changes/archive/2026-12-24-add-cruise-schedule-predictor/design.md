# Design

## Context

The repository starts as an empty uv package (`src/aibol/__init__.py`). Each input already exists elsewhere:

- **Position:** sharp-tracker `GET /api/positions?window_hours=&max_points=` returns `[{t, lat, lon, sog, cog}]`, with `t` in ISO 8601 UTC. `../sharp-tracker/sharp_tracker/eta.py` has `distance_nm`, `bearing_deg`, `mean_sog`, and `time_to_go`, which can be adapted.
- **History:** NES-LTER API v3 at `https://nes-lter-api.whoi.edu/api/v3`.
  - `/data/events?cruise=&format=csv&cursor=` has columns `cruise, message_id, r2r_event, time, instrument, action, station, cast, comment, latitude, longitude, source_file`.
  - `/data/casts` has `nearest_station, max_depth_m`.
  - `/stations` has `station, latitude, longitude, valid_from, valid_to`.
  - Event pages can be capped, so the client must follow `cursor`.
- **Event log quirks:**
  - `CTD911` logs only `deploy`.
  - Instrument names vary in case and spelling.
  - `station` is sometimes free text ("Between L6 and d6a", "L5 underway").
  - Underway discrete samples often have no station.
- **No example yet** of the shipboard Elog HTTP API (see Open Questions). It is put behind a small adapter interface so its details do not affect the rest of the design.
- **Upcoming events come from the user** as a CSV list (see `specs/cruise-plan`). Reading a Word/PDF plan document is left to a later change.

## Goals / Non-Goals

**Goals:**
- A pipeline that runs on one ship-LAN machine and keeps running when the internet is down.
- Uncertainty that is shown only when supported, and calibration that can be checked by backtest against past cruises.
- Inputs separated from the model, so a new vessel, Elog, or plan source (such as a later document importer) needs only a new adapter.

**Non-Goals:**
- Optimizing or rearranging the cruise plan; the system predicts and does not recommend.
- Weather or sea-state forecasts as model inputs (possible later work).
- Editing the plan or logging events through the web page.
- Importing a Word/PDF cruise plan document (a later change that writes the same events list).
- Shore-side hosting or multi-user accounts.

## Decisions

### Module layout (`src/aibol/`)
| Module | Role |
|---|---|
| `plan/` | `models.py` (pydantic EventRow/Visit/Plan), `load.py` (CSV read, validation, name resolution, done/skip matching) |
| `sources/` | `ship.py` (sharp-tracker client), `elog.py` (`EventSource` protocol: `HttpElogSource`, `CsvEventSource`), `nes_api.py` (API v3 client + Parquet cache), `stations.py` |
| `events/` | `normalize.py` (mapping table), `activities.py` (pairing, inferred ends), `visits.py` |
| `model/` | `durations.py`, `transit.py` |
| `predict/` | `simulate.py`, `schedule.py` (assembly and gating), `record.py`, `backtest.py` |
| `web/` | `static/index.html`, `app.js`, `style.css`, `serve.py` |
| `cli.py` | `aibol check-plan`, `aibol build-history`, `aibol run`, `aibol serve`, `aibol backtest`, `aibol accuracy` |

### Upcoming events: a user-edited CSV list
- The file (`plan/events.csv` by default) has columns `station,event` plus optional `latitude,longitude,duration_min,status,notes`, one row per activity in visit order. Example:
  ```
  station,event,duration_min,status
  L4,CTD,,done
  L4,Bongo,,
  L5,CTD,,
  L5,Ring Net,45,
  ```
- CSV is chosen because it is easy to edit in a spreadsheet or text editor at sea and easy to check. YAML was considered, but its nesting adds little for a flat list.
- The file is the user's single source of truth for upcoming events: there is no separate overrides file. The run loop checks its modification time each cycle and reloads it; an invalid file keeps the last valid list in use.
- Done matching walks the list and the station visits from the event log together, in order: a row is done when a logged activity with the same canonical type occurred at the same station visit. `status` overrides matching.
- `aibol check-plan` validates the file and prints each row's resolved station, canonical activity, and done/skip/pending status, so the user can check an edit before relying on it.
- *Alternative deferred:* reading the plan from a Word/PDF document. A later change can add an importer that writes this same CSV, so nothing downstream changes.

### Normalization table
- `config/instruments.yaml` maps raw names to canonical instrument and activity names, and sets each one's pairing rule (`deploy→recover`, `start→stop`, `deploy-only`).
- It is shipped with the mappings seen in API v3: CTD911, Bongo Net, Ring Net/net, Sting Ray, Isaacs-Kidd Midwater Trawl, Incubation C13/Grazing.
- Underway discrete samples are taken while the ship keeps moving, so they are tagged `non-blocking` and do not use ship time.

### Inferred ends for deploy-only gear
- A CTD ends at the earliest of: the next event at the same visit, or the first fix more than the station radius (default 1 nm) away after the deploy.
- `max_depth_m` from `/data/casts` is kept with each sample so durations could later depend on depth. In v1 it is reported but not used.

### Station visits
- A visit runs from arrival (the first fix within the radius of the station with SOG below the "on station" speed) to departure (the first fix beyond the radius).
- When there is no track, for example in history built from the event log alone, a visit runs from its first event to its last event, plus the last activity's duration.
- Station *overhead* (time on station not covered by activities) is estimated as its own distribution so that it is not lost.

### Duration model: weighted empirical distributions
- Samples are grouped by canonical activity; vessel is recorded but not used to split groups in v1.
- Sampling draws from the history with current-cruise samples weighted ×3 by default (configurable).
- The current-cruise sample count is reported alongside the median and the P10–P90.
- *Alternative considered:* fitted lognormal or Bayesian hierarchical models. Rejected for v1; empirical resampling is easy to explain and the backtest shows whether more is needed.

### Transit model
- Distance is great-circle in nm. Transit speed is drawn from the distribution of sustained-transit SOG on past legs (SOG above the on-station threshold, long enough legs).
- For the leg in progress, the median uses the current smoothed SOG and the spread comes from the speed distribution.

### Prediction: Monte Carlo
- N runs (default 2000, fixed seed for reproducibility). Each run walks: remaining time on the current activity (draws conditioned on the time already elapsed, never ending before now) → remaining activities → overhead → transit → next station, and so on.
- The point estimate is the median and the interval is P10–P90.
- **Gating:** each event carries a `basis` that is the weakest of the inputs used to reach it: `history` (sample size ≥ the minimum) > `plan-based` > `no-estimate`, with `stale` applied over any of them. An interval is published only when the basis is `history`.
- An activity with no estimate is given zero duration, and every later event is marked `no-estimate` so the omission is visible.
- **Manual expected starts:** in each run, an activity with an `expected_start` u (minutes from now) and model start s gets start `max(s, s + w·(u − s))`, with w = 1 at a lead time of `manual_full_h` (12 h) or more, 0 at `manual_zero_h` (2 h) or less, linear between, and lead = max(u, s). The `max` keeps the activity after the work before it; when u is later the ship waits. An activity with mean weight above 0 and every later event get basis `manual` (between `history` and `plan-based`), so no interval is shown: the user's time has no known spread, and intervals after it would be too narrow.

### Run loop and outputs
- `aibol run` polls position every 60 s and the Elog every 60 s. It re-predicts on a new event or every 5 min.
- It writes `out/schedule.json` atomically (temporary file then rename) and appends to `out/predictions.parquet`.
- `aibol run` also serves `web/static` and `out/` on a web server thread (stdlib `http.server`, no extra dependency, bound to the LAN interface). One process lets the edit view get predictions for a draft on request (about 0.1 s) from the loop's latest snapshot of sources and models, and keeps the edit lock in memory. `aibol serve` remains as a read-only mirror of `out/schedule.json` with no edit API.
- Each prediction starts from a snapshot (event log, ship state, duration and transit models). The published list's prediction writes `schedule.json` and the prediction log; a draft's uses the same snapshot and writes nothing.
- The edit view's input (`/api/...`, see `web/serve.py`) takes JSON only, so a plain HTML form on another site cannot send it, needs the edit lock's token, and is refused when `run.allow_edits` is false. Only the lock release accepts `text/plain`, because `navigator.sendBeacon` sends it when the page closes.
  - `plan/store.py` keeps the published file, the draft (`<plan>.draft.json`, with the published version and rows it started from), and who published last (`<plan>.published.json`).
  - Publishing validates with the same loader as the predictor (422 on errors), refuses with 409 and a list of changes if the file was edited by hand since the draft started, copies the old file to `<plan dir>/backups/` and replaces it atomically, then re-predicts at once.
  - Marking a row done writes the published file directly, and the draft; when the draft started from the old file, its base moves with the change so publishing does not see a conflict.
  - `web/lock.py`: one holder at a time, renewed every 20 s by the page, expiring after `run.lock_timeout_s`; anyone may take over after confirming.
- The page is plain HTML and JS with no framework or CDN. It polls `schedule.json` every 60 s and uses a set display time zone (default America/New_York).
- One page, two views chosen by the URL hash: `#display` (large print, the default) and `#schedule` (full table). Both render from the same `schedule.json`, so they never disagree.
- The display view sizes text with viewport units (`clamp()` on `vh`/`vw`) so the same page reads from about 6 ft on a wall screen and still fits a laptop. It uses a high-contrast dark theme. Each row is one station visit: station, local arrival time, time until arrival, the range, and the events planned there with their start times. The status line and stale warnings use the same large type.
- The display count comes from `display_count` in `aibol.toml` (default 3), is written into `schedule.json`, and `#display?n=` overrides it per screen. Time-until-start is recomputed every 30 s in the browser between data refreshes.

### Configuration
- `aibol.toml` sets: source URLs, cruise id, vessel, thresholds (staleness ages, minimum sample size, station radius, on-station speed, maximum speed), current-cruise weight, number of runs, display time zone, and display count (`display_count`, default 3).

### Toolchain
- Bump `requires-python` to `>=3.14`.
- Dependencies: polars, httpx, pydantic, pyyaml.
- Dev dependencies: pytest, ruff.

## Risks / Trade-offs

- [The events list falls out of date as plans change] → Show the list file's last-modified time on the page, and mark rows done automatically from the event log so the user only has to edit for real plan changes.
- [Elog API unknown] → Use the `EventSource` protocol with a CSV fallback, so the system works from a periodic export until the HTTP adapter is written.
- [Inferred CTD ends are biased by what follows, such as a long gap before a net tow] → Keep inferred-end samples separate, cap them at the set maximum, and use the backtest to measure bias. If it is large, use ship departure only.
- [Intervals from historical resampling may be too narrow when the present differs, for example bad weather] → Weight current-cruise samples more, measure live interval coverage in the accuracy report, and suppress intervals when inputs are stale.
- [Old fixes, or a predictor that has stopped, give a misleading schedule] → Show freshness of each source and of the schedule file on the page.
- [API v3 not reachable at sea] → Build the history cache before sailing (`aibol build-history`); predictions never need the network.

## Migration Plan

This is a new system, so there is nothing to migrate.

To deploy:
1. Before sailing, run `uv sync` and `aibol build-history`, write the events list, and check it with `aibol check-plan`.
2. Aboard, run `aibol run` (for example under `launchd` or `systemd`); it also serves the page.
3. To roll back, stop the service; nothing else depends on it.

## Open Questions

- Shipboard Elog HTTP API: the base URL, authentication, and response format. These only affect `sources/elog.py`; until they are known, use the CSV source.
- Which vessel(s) the first deployment is on. This affects the default config only.
