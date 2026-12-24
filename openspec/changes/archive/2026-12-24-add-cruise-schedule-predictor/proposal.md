# Proposal

## Why

On a working cruise, people on board and on shore keep asking "when will we be at station X, and when will the next CTD or net tow happen?" The answer is worked out by hand from the plan, the ship's speed and experience, and goes stale as soon as weather or gear problems change things. All the inputs already exist in machine-readable form: live position and speed from sharp-tracker, the event log from the shipboard Elog, and years of past NES-LTER event logs from API v3. Combining them gives a schedule that updates itself, and the past durations show how far each prediction can be trusted.

## What Changes

- New Python package `aibol` that builds a predicted schedule of upcoming cruise events (station arrivals and the activities at each station) from:
  - a user-supplied list of upcoming events (station, event), kept up to date by the user during the cruise;
  - live ship position and speed from the sharp-tracker HTTP API;
  - the live event log from the shipboard Elog HTTP endpoint;
  - historical event durations from NES-LTER API v3 past cruises, cached locally.
- A predicted start and end time for every remaining event. A P10–P90 uncertainty interval is added only when there is enough history to support it; otherwise the time is labelled as plan-based.
- A static website (HTML/JS + `schedule.json`) served on the ship LAN. It works with no internet and has two views: a large-print display of the next few events (count configurable), readable from about 6 ft on a wall screen, and a compact table of all predicted events. It shows the current position and station, and how fresh each data source is, and refreshes itself.
- A record of each prediction, so predicted and actual times can be compared during and after the cruise, plus a backtest that replays a past cruise.
- Out of scope: importing a Word/PDF cruise plan document. This is left to a later change; until then the user writes the events list.

## Capabilities

### New Capabilities
- `cruise-plan`: The user-supplied, ordered list of upcoming events (station, event): validating it, resolving station and event names, and tracking which events are done or skipped.
- `ship-state`: Getting the ship's current position, course, and speed from sharp-tracker, and reporting when that data is stale.
- `event-log`: Reading the live and historical event logs, normalizing instrument and action names, and working out completed, in-progress, and current station activity.
- `duration-model`: Estimating how long activities and transits take, as distributions, from past and current cruise data, falling back to planned durations.
- `schedule-prediction`: Predicting start and end times for the remaining events, with uncertainty only when it is justified, and recording predictions for later checking.
- `schedule-website`: Publishing the predicted schedule as a self-contained, auto-refreshing web page on the ship LAN.

### Modified Capabilities
<!-- None: this is the first change in the project. -->

## Impact

- New code under `src/aibol/`. New runtime dependencies: polars, httpx, pydantic, PyYAML. Python pin moves from 3.10 to 3.14.
- Reads from the sharp-tracker API (`/api/positions`), the shipboard Elog HTTP endpoint, and `https://nes-lter-api.whoi.edu/api/v3` (`/data/events`, `/data/casts`, `/stations`). Nothing is written to these services.
- A local Parquet cache of historical events and durations, and a local predictions log.
- A small local web server on the ship LAN. It serves files only and accepts no input from the network.
