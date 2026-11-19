# aibol

Predicts when upcoming stations and activities will happen on an ongoing
NES-LTER research cruise, and shows the schedule on a web page served on the
ship's network.

It combines:

- **your list of upcoming events** (station, event), kept up to date during the cruise;
- **live ship position and speed** from [sharp-tracker](../sharp-tracker) (`/api/positions`);
- **the live event log** from the shipboard Elog over HTTP, or a CSV export of it;
- **past cruises' event logs and tracks** from the NES-LTER API v3, cached locally before sailing.

Each predicted time gets a P10–P90 range only when every duration it depends on
has enough history (default: at least 5 past examples) and the live data is
fresh. Otherwise the time is labelled `plan-based`, `no estimate` or `stale data`.

The specification is in `openspec/changes/add-cruise-schedule-predictor/`.

## Install

```sh
uv sync
```

## The upcoming events list

A CSV file (default `plan/events.csv`), one row per activity, in the order you
plan to do them. Consecutive rows at the same station are one station visit.

| column | required | meaning |
|---|---|---|
| `station` | yes | Station name, e.g. `L5`, `MVCO`, `u4a`. Case does not matter. |
| `event` | yes | Activity, e.g. `CTD`, `Bongo`, `Ring Net`, `IKMT`. Names are matched with the same table as the event log (`src/aibol/data/instruments.yaml`). |
| `latitude`, `longitude` | only for stations not in the NES-LTER station list | Decimal degrees. For known stations they override the station list position (a large difference is reported). |
| `duration_min` | no | Planned duration in minutes, used when there is not enough history for this activity. |
| `status` | no | `done` or `skip`. Rows are also marked done automatically when the event log shows them. |
| `notes` | no | Free text. |

Example (`examples/events.csv`):

```csv
station,event,duration_min,status,notes
L1,CTD,,done,
L1,Bongo,,done,
L2,CTD,,,
L2,Bongo,,,
L2,Ring Net,,,
L4,CTD,,,
L4,Bongo,,,
L5,CTD,,,
L5,IKMT,,,night tow
L6,CTD,,skip,weather
L7,CTD,,,
L7,Glider recovery,60,,
```

Edit the file whenever the plan changes; the predictor reloads it on the next
cycle. If an edit makes the file invalid, the last valid version stays in use
and the errors are shown on the web page.

Check a list before relying on it:

```sh
uv run aibol check-plan examples/events.csv
```

```text
examples/events.csv: 12 rows in 6 station visits; statuses from the status column only (no event log configured)
 row  station    event                         duration  state
   1  L1         CTD                                     done
   2  L1         Bongo Net                               done
   3  L2         CTD                                     pending
 ...
  12  L7         Glider recovery (unmapped)      60 min  pending
  warning: row 12 (line 13): event 'Glider recovery' is not in the mapping table; kept as written
```

When an event log source is configured, `check-plan` also reads it and shows
which rows it has already marked done or in progress.

## Running a cruise

### Before sailing (needs internet)

```sh
cp aibol.example.toml aibol.toml   # then set cruise, sources and paths
uv run aibol build-history         # past NES-LTER cruises -> data/history (about 10 s)
uv run aibol check-plan            # check plan/events.csv
```

`build-history` caches event logs, casts and 1-minute tracks for every
NES-LTER cruise in the API (27 cruises at the time of writing). Predictions use
only this cache, so nothing needs the internet at sea.

### Aboard

Run the predictor and the web server as two long-running services:

```sh
uv run aibol run      # polls sharp-tracker and the event log every 60 s, re-predicts on
                      # new events, list edits, or every 5 min; writes out/schedule.json
uv run aibol serve    # read-only web server on port 8080
```

For a single cycle (for example to test the configuration), use
`uv run aibol run --once`; it prints the status of every data source.

Open the page from any machine on the ship network:

- **Wall screen:** `http://<host>:8080/#display` shows the next 3 stations in large
  print, readable from about 6 ft: arrival time, and the events planned at each
  station with their start times. Add `?n=5` (`#display?n=5`) to show 5. Leave
  a browser in full-screen mode on this address; it refreshes itself.
- **Full schedule:** `http://<host>:8080/#schedule` lists every event with start
  and end times in local time and UTC, ranges, data freshness and any warnings.

To keep both running after logout, use `launchd` (macOS) or `systemd` (Linux).
A minimal systemd unit:

```ini
[Unit]
Description=aibol schedule predictor
After=network-online.target

[Service]
WorkingDirectory=/opt/aibol
ExecStart=/usr/local/bin/uv run aibol run
Restart=always

[Install]
WantedBy=multi-user.target
```

and the same with `ExecStart=/usr/local/bin/uv run aibol serve` for the web server.

### After the cruise

```sh
uv run aibol accuracy      # predicted vs actual start times, by lead time
```

## What the times mean

- Times are medians of 2000 simulated runs through the rest of the list. Each
  run draws activity durations and transit speeds from past cruises, with this
  cruise's completed activities weighted 3x.
- The range is P10–P90: in about 8 of 10 cases the event should start inside it.
- `plan-based`: an activity before this one has fewer than 5 past examples, so
  the `duration_min` from your list was used. No range is shown.
- `no estimate`: no history and no `duration_min`; it was counted as 0 minutes.
- `stale data`: the ship position or event log has not updated recently.
  Ranges are hidden until it recovers.

## Development

```sh
uv run pytest
uv run ruff check . && uv run ruff format .
```
