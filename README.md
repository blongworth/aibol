# aibol

Predicts when upcoming stations and activities will happen on an ongoing
NES-LTER research cruise, and shows the schedule on a web page served on the
ship's network.

It combines:

- **your list of upcoming events** (station, event), kept up to date during the cruise;
- **live ship position and speed** from [taffrail](https://github.com/blongworth/taffrail) (`/api/positions`);
- **the live event log** from the ship's PSI ELOG web interface, another HTTP endpoint, or a CSV export of it;
- **past cruises' event logs and tracks** from the NES-LTER API v3, cached locally before sailing.

Each predicted time gets a P10–P90 range only when every duration it depends on
has enough history (default: at least 5 past examples) and the live data is
fresh. Otherwise the time is labelled `plan-based`, `no estimate` or `stale data`.

The specification is in `openspec/specs/`, one folder per capability; finished changes are in `openspec/changes/archive/`.

## Install

```sh
uv sync
```

## The upcoming events list

A CSV file (`events.csv` in the cruise folder, see "Cruise folders"), one row per activity, in the order you
plan to do them. Consecutive rows at the same station are one station visit.

| column | required | meaning |
|---|---|---|
| `station` | yes | Station name, e.g. `L5`, `MVCO`, `u4a`. Case does not matter. |
| `event` | yes | Activity, e.g. `CTD`, `Bongo`, `Ring Net`, `IKMT`. Names are matched with the same table as the event log (`src/aibol/data/instruments.yaml`). |
| `latitude`, `longitude` | only for stations not in the NES-LTER station list | Decimal degrees. For known stations they override the station list position (a large difference is reported). |
| `duration_min` | no | Planned duration in minutes, used when there is not enough history for this activity. |
| `status` | no | `done` or `skip`. Rows are also marked done automatically when the event log shows them. |
| `expected_start` | no | On a Depart or Arrive row: the planned departure or arrival (see "Cruise start and end"). Otherwise your own estimate of when the activity will start, e.g. `2026-11-20 22:00` (display time zone) or `2026-11-21T03:00Z`. See "Expected start times" below. |
| `end_station` | tows only | Where the tow line ends (and which way it runs). A station name, or any name with `end_latitude`/`end_longitude`. Empty: the tow ends where it started. See "Tows" below. |
| `end_latitude`, `end_longitude` | tows only, for an end point not in the station list | Decimal degrees. |
| `end_time` | tows only | When the tow is planned to stop, written like `expected_start`. |
| `notes` | no | Free text. |
| `id` | no | Stable row id, filled in when the list is saved from the edit view; leave it alone. Predictions and `aibol accuracy` follow it when rows are reordered. Rows without one are named by their row number. |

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

Edit the file whenever the plan changes, by hand or on the web page's edit view
(`#edit`, below, which keeps changes as a draft until you publish them); the
predictor picks up a changed file within a few seconds (`plan_check_s`). If an edit makes the file invalid, the last valid version stays in use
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

### Cruise start and end

Put a `Depart` row first and an `Arrive` row last, at the port, to show when the
cruise starts and when the ship is predicted to be back:

```csv
station,event,latitude,longitude,expected_start
WHOI,Depart,41.5236,-70.6711,2027-01-03 08:00
L1,CTD,,,
L2,CTD,,,
WHOI,Arrive,41.5236,-70.6711,2027-01-10 12:00
```

- On these two rows `expected_start` is the **planned** departure and arrival. It
  is used as given, not blended with the model like an expected start on an activity.
- Give the port's `latitude` and `longitude` unless it is in the station list.
- Only one of each; `Depart` must be the first row and `Arrive` the last, and the
  arrival must be after the departure. They take no `duration_min` or tow columns.
  `Departure`/`Sail` and `Arrival`/`Return` are accepted too.
- Until the ship sails, the schedule starts at the planned departure (or now, if
  that has passed), with the first transit from the port.
- `Depart` is marked done when the ship track shows the ship leaving the port
  (that is the departure time), or once the event log has any activity.
- The predicted cruise end is the end of the last event plus the transit back to
  the port, with a P10–P90 range like other events, and is flagged late when it is
  after the planned arrival. This assumes every planned event is done; see "Arriving
  on time" for what fits. `Arrive` is never marked done automatically.

Lists without these rows work as before, with no cruise start or end shown.

#### Arriving on time

The planned arrival is a deadline: stations are cut so the ship gets back on time.
When `Arrive` has a planned time, aibol also simulates the cruise with that deadline,
without changing your list or the other predictions:

- In each run, a station visit is done only if the ship can finish it and still reach
  port by the planned arrival. A visit that doesn't fit is skipped, and later visits
  (perhaps nearer port) are still tried, in list order. The visit the ship is on now
  is never skipped.
- **Fits** is the share of those runs that do an event. Under 50% is **likely dropped**:
  greyed on the full schedule, dimmed with "won't fit" on the large-print display, and
  marked in the edit view's draft predictions, so you can see what a cut frees up
  before publishing.
- The full schedule's header and the large-print footer say when to **leave for port**
  (the median start of the final transit), how many events are likely dropped and the
  share of runs on time, or that the planned arrival **cannot be met** even going
  straight to port.
- Change the planned arrival (the `Arrive` row's time, here or in the edit view) and
  the deadline moves at the next prediction.

Nothing is shortened to fit: tows with an `end_time` already stop on time, but station
work is not cut short, and which stations to drop is your decision. `schedule.json`
has `fits_share` on each event and `cruise_times.end.deadline`.

### Tows

Some gear is towed along a line from one station toward another: a Sting Ray
tow (`Stingray` in the list) takes all of the ship's time while it is in the
water and leaves the ship somewhere else. The mapping table marks such gear
`tow: true`, with handling allowances before and after (`deploy_min`,
`recover_min`, 30 minutes each for Sting Ray).

A tow row can say how the tow ends in three ways, and the tow stops at
**whichever comes first**:

- `end_station`: arriving there. The time comes from the distance and the tow
  speed of past tows (about 4.4 kn).
- `end_time`: a clock time. If the tow starts late, it is shorter.
- `duration_min`: a planned length of time in the water. If the tow starts
  late, it still runs this long.

When a tow stops on time before its end station, the ship is predicted to be
part-way along the line, and the next transit is measured from there; the page
shows it as "Sting Ray L8 toward L1". A tow with no end station starts and ends
at its station (an adaptive tow). A tow with no end condition at all has no
estimate, and `check-plan` warns about it.

A tow row is the last row of its station visit: put the station work before
it at the same station, and the next station after it.

```csv
station,event,end_station,end_time,duration_min
L11,CTD,,,
L11,Bongo,,,
L11,Stingray,L6,2027-01-06 16:00,
L6,CTD,,,
L8,Stingray,,,480
L8,CTD,,,
```

```text
   3  L11        Sting Ray                               pending
      tow L11 → L6, 35.4 nm; ends at L6 or 2027-01-06 16:00, whichever comes first
   5  L8         Sting Ray                      480 min  pending
      tow at L8 (no end station: ends where it started); ends after 480 min
```

Trade-off: an end station alone gives a tow length from past tows, with a
range. An `end_time` or `duration_min` is your plan, with no known spread, so
times after that tow are marked `manual` or `plan-based` and show no range.
When both an end station and `duration_min` are given, `check-plan` shows the
implied tow speed and warns when it is outside `tow_speed_min_kn` to
`tow_speed_max_kn` (1.5–7 kn, under `[thresholds]`).

## Running a cruise

### Cruise folders

Cruise data stays out of this repository. It lives under a **data root**, one
folder per cruise, next to a history cache that all cruises share:

```text
<data root>/                 /var/lib/aibol on the ship box; any folder on a laptop
  data/history/              past cruises, from `aibol build-history`
  cruises/
    ar106/
      aibol.toml             this cruise's settings (from aibol.example.toml)
      events.csv             the upcoming events list
      out/                   schedule.json and predictions.parquet
      backups/               earlier versions of events.csv, from the edit view
      AR106_Cruise_Plan.pdf  anything else for the cruise
    ar110/
      ...
```

`aibol -C <cruise folder> <command>` runs a command for that cruise: it reads
the folder's `aibol.toml`, and relative paths in it resolve in the folder. The
example settings use `plan = "events.csv"`, `out = "out"` and
`history = "../../data/history"`, so a cruise folder works wherever the data
root is. Old cruises stay where they are, with their predictions, for
`aibol accuracy`.

### Moving cruise data to and from the ship box

On the box the data root is `/var/lib/aibol`. Copy the *contents* of your data
root there, and you get `/var/lib/aibol/cruises/<cruise>/` and
`/var/lib/aibol/data/history/`. That directory belongs to the `aibol` user, so
copy to a staging folder first (`box` is the box's host name or `user@host`):

```sh
# laptop -> staging folder on the box; skips outputs from runs on the laptop
rsync -av --exclude 'out/' ~/aibol-data/ box:/tmp/aibol-data/
# into place, owned by the service user
ssh -t box 'sudo rsync -av --chown=aibol:aibol /tmp/aibol-data/ /var/lib/aibol/ && rm -rf /tmp/aibol-data'
```

With passwordless sudo on the box, it is one command:

```sh
rsync -av --exclude 'out/' --rsync-path='sudo rsync' --chown=aibol:aibol \
  ~/aibol-data/ box:/var/lib/aibol/
```

- Keep the trailing slashes: `~/aibol-data/` copies the folder's contents.
  Without the slash, everything lands in `/var/lib/aibol/aibol-data/`, where the
  service does not look.
- Never add `--delete`: it would remove the box's other cruises and their
  predictions.
- The history cache is copied too, so the box needs no internet for
  `build-history`. Add `--exclude 'data/'` to keep the box's own cache, or copy
  just one cruise with `~/aibol-data/cruises/ar110/` and
  `box:/tmp/ar110/` -> `/var/lib/aibol/cruises/ar110/`.
- Add `-n` for a dry run that lists what would be copied. `--chown` needs rsync
  3.1 or newer.

After the cruise, bring its folder back with its predictions for `aibol accuracy`:

```sh
ssh -t box 'sudo rsync -a /var/lib/aibol/cruises/ar106/ /tmp/ar106/ && sudo chown -R $USER /tmp/ar106'
rsync -av box:/tmp/ar106/ ~/aibol-data/cruises/ar106/
ssh box rm -rf /tmp/ar106
```

### Before sailing (needs internet)

```sh
mkdir -p ~/aibol-data/cruises/ar110
cp aibol.example.toml ~/aibol-data/cruises/ar110/aibol.toml   # set cruise and sources
cp events.csv ~/aibol-data/cruises/ar110/
uv run aibol -C ~/aibol-data/cruises/ar110 build-history      # -> ~/aibol-data/data/history (about 10 s)
uv run aibol -C ~/aibol-data/cruises/ar110 check-plan
```

`build-history` caches event logs, casts and 1-minute tracks for every
NES-LTER cruise in the API (27 cruises at the time of writing). Predictions use
only this cache, so nothing needs the internet at sea.

### The live event log

On ships whose event log is a PSI ELOG (elogd), aibol reads the logbook's web
interface directly. It needs no change on the ship. Add to the cruise's `aibol.toml`,
in place of `elog_csv`:

```toml
[sources.elog]
kind = "psi"
url = "http://elog.whoi.edu:8026"
logbook = "ar105-03-SE"
```

Then check what aibol reads:

```sh
uv run aibol -C <cruise folder> elog-probe
```

It makes one request and prints the URL, the format (`csv` export, `xml`, or the
`html` list), the first and last events, the ELOG attributes and which of them the
field map does not use, and any problems. It writes nothing, and exits 1 when no
events were read. Adjust `[sources.elog]` until it reads the events you expect:

- **Different attribute names:** map them in `[sources.elog.fields]`, e.g.
  `instrument = "Gear"`. The defaults are the R2R names: `dateTime8601` (else the
  entry `Date`), `Instrument`, `Action`, `Station`, `Cast`, `Latitude`,
  `Longitude`, `Comment`. `NaN` counts as empty.
- **Times without an offset:** set `timezone` (and `time_format` if they are not
  ISO 8601). aibol never guesses a time zone.
- **Only the HTML list works:** it shows only the logbook's list columns, which may
  not include `dateTime8601`. Map `time` to a column it does show, such as
  `GPS_Time` with `time_format = "%Y/%m/%d %H:%M:%S"` and `timezone = "UTC"`.
- **A login is needed:** set `username`, and put the password in
  `/etc/default/aibol` as `AIBOL_ELOG_PASSWORD=...` (or name another variable with
  `password_env`, or a file with `password_file`). A password in `aibol.toml` is
  refused. `deploy/install.sh` makes `/etc/default/aibol` readable only by root and
  the service; check with `ls -l` (`-rw-r----- root aibol`) before adding one.

Each poll asks for the last `window_days` (default 2) of entries, at most once per
`poll_min_s` (default 60 s). Entries are tracked by ELOG message ID: an entry edited
at sea replaces its earlier version, and one deleted from the window is dropped and
reported. If the ELOG cannot be read, the last events read are kept and the page
shows the event log as unavailable, with the reason.

aibol does not use the ELOG's RSS feed: its items list values without attribute
names and leave out empty ones.

### Aboard

Run one long-running service:

```sh
uv run aibol -C ~/aibol-data/cruises/ar110 run
                      # polls taffrail and the event log every 60 s, re-predicts on
                      # new events, list edits, or every 5 min; writes out/schedule.json;
                      # serves the page and its edit view on port 8080
```

`uv run aibol -C <cruise folder> serve` serves a read-only copy of the page from `out/schedule.json`
(no editing), for example on a second machine that shares the `out` directory.

For a single cycle (for example to test the configuration), use
`uv run aibol -C <cruise folder> run --once`; it prints the status of every data source.

Open the page from any machine on the ship network:

- **Wall screen:** `http://<host>:8080/#display` shows the next 3 stations in large
  print, readable from about 6 ft: arrival time, and the events planned at each
  station with their start times. Add `?n=5` (`#display?n=5`) to show 5. Leave
  a browser in full-screen mode on this address; it refreshes itself.
- **Full schedule:** `http://<host>:8080/#schedule` lists every event with start
  and end times in local time and UTC, ranges, data freshness and any warnings.
- **Edit events:** `http://<host>:8080/#edit` edits the events list. The page
  shows when the published list was last edited and by whom; so do the full
  schedule and the large-print display's footer.
  - **Drafts and publishing.** Changes are kept as a draft. The edit view shows
    predicted starts for the draft at once, with how far each moved (e.g. "+45
    min"); the large-print display and the full schedule keep showing the published
    list until you press **Publish**. **Discard changes** drops the draft. The draft
    is kept on the server, so closing the browser does not lose it: the next person
    to open the edit view carries on with it, publishes it or discards it.
  - **Done is immediate.** Marking an event done (or no longer done) is published
    at once, without waiting for the rest of the draft. Skipping an event is a
    draft change like any other.
  - **One editor at a time.** Enter your name; others opening the edit view see
    who is editing, follow their changes read-only, and can **Take over editing**
    (the draft stays). A page that stops checking in, such as a closed laptop,
    loses the lock after 2 minutes (`lock_timeout_s`).
  - **Leaving.** Switching to the display or full schedule with unpublished changes
    asks to publish, discard or keep editing. Closing the tab gets the browser's own
    "leave?" question; the draft stays either way.
  - **Moving things.** Rows are grouped by station visit, each with its arrival
    time. Drag a station's ⠿ handle to move it with all its events, or an event's
    handle to reorder it; dropping an event into another station's group changes
    its station (Alt+↑/↓ does the same from the keyboard, and dragging works on
    touch screens). **+ event** adds an event to a station and ✕ deletes one. Done
    and in-progress events are locked: they can't be moved and nothing can be
    placed before them. Moving a station next to another visit to the same station
    merges the two visits, and the page says so.
  - **Checks.** Errors are shown by row, and a draft with errors can't be published.
    If the file was edited by hand after the draft started, publishing lists those
    changes and asks before replacing them. The newest 200 replaced versions are kept
    in the cruise folder's `backups/`. Set `allow_edits = false` under `[run]` to make the page
    read-only.

To keep it running after logout, use `launchd` (macOS) or `systemd` (Linux);
on a Linux ship box use the install script below.

### Ship box (systemd)

`deploy/install.sh` installs aibol as a service on an Ubuntu/Debian box, for
example the mini PC that runs taffrail. It needs the system `python3` to be
3.14 or newer. Re-run it to update.

```sh
git clone https://github.com/blongworth/aibol.git && cd aibol
sudo deploy/install.sh
```

| path | contents |
|---|---|
| `/opt/aibol` | code and `.venv`, owned by root, built once with the system Python and `/opt/uv/uv` (nothing is downloaded at start-up) |
| `/var/lib/aibol` | the data root: `data/history` and `cruises/<cruise>/` ("Cruise folders") |
| `/etc/default/aibol` | `AIBOL_CRUISE=<cruise>`: the cruise folder the service runs; created empty on the first install and never overwritten (`root:aibol`, mode 640) |
| `/usr/local/bin/aibol` | runs a command as the service does, for the active cruise: `sudo aibol check-plan`; or for another one: `sudo aibol -C ar110 check-plan` |

The service runs as `aibol`, which can write only `/var/lib/aibol`; don't `chown`
`/opt/aibol` to it, because root runs the installer from there. A box installed when
`aibol` owned `/opt/aibol` must be updated once from a fresh clone, as above, not with
`/opt/aibol/deploy/install.sh`; the old copy is kept as `/opt/aibol.old-<time>`.

The example settings' `ship_url` points at taffrail on the same box
(`http://127.0.0.1:8090`). Then, before sailing (needs internet):

```sh
# first copy the cruise folder to the box ("Moving cruise data to and from the ship box")
sudo aibol -C ar110 build-history    # only if the history cache was not copied over
sudo aibol -C ar110 check-plan
sudo sed -i 's/^AIBOL_CRUISE=.*/AIBOL_CRUISE=ar110/' /etc/default/aibol
sudo systemctl enable aibol && sudo systemctl restart aibol
journalctl -u aibol -f
```

The installer leaves the service off until `AIBOL_CRUISE` names a cruise folder with an
`aibol.toml`, so a fresh box does not restart it in a loop.

Changing cruises is the last three lines: the previous cruise's folder stays in
`/var/lib/aibol/cruises/`.

If the box uses `ufw`, open the page's port: `sudo ufw allow 8080/tcp`. On a box
that also runs taffrail, its `deploy/sbc/setup_proxy.sh` serves this page at
`http://<box>/aibol/` (and the map at `/taffrail/`) on port 80; the page uses
relative URLs, so it works there as well as on port 8080. If
taffrail serves HTTPS, set `ship_url` to `https://<its TLS hostname>:8090`
(a certificate for that name does not match `127.0.0.1`).

### After the cruise

```sh
uv run aibol -C ~/aibol-data/cruises/ar110 accuracy   # predicted vs actual start times, by lead time
```

## What the times mean

- Times are medians of 2000 simulated runs through the rest of the list. Each
  run draws activity durations and transit speeds from past cruises, with this
  cruise's completed activities weighted 3x (`current_weight`).
- Transit speed and tow speed use every ship's history, weighted by age: a past
  cruise counts half as much for each year since it started
  (`recency_half_life_y = 1` under `[model]`). This cruise's own transit legs and
  tows count 10x (`current_transit_weight`). Activity durations, station
  approach and overhead are not weighted by age. `schedule.json` (`model`) and
  `aibol run --once` show the half-life, the effective number of past samples
  (`n_eff_past`) and this cruise's share of the weight. `aibol backtest <cruise>`
  ages history from the replay time. `vessel` is shown there too but no longer
  changes predictions; an old `vessel_weight` setting is ignored with a warning.
- Station and leg weighting are off by default. `station_weight` under `[model]` makes durations logged at the activity's own station count that much more, since a CTD at L11 takes about twice as long as one at MVCO. `leg_weight` makes past legs between the same two stations count that much more.
  - In backtests (December 2026) the gain grew with the weight: at 50, median error fell about 6% on the 2025–26 cruises. With only 8 cruises that is not yet confirmed (the held-out CRPS interval included 0), so they stay off by default. Re-check after each cruise with `aibol evaluate --holdout-since 2025-01-01` ("Evaluating model changes").
  - When either is on, `schedule.json` (`model`) and `aibol run --once` show both.
- The range is P10–P90: in about 8 of 10 cases the event should start inside it.
- The page shows event times, ranges and countdowns rounded to the nearest 5
  minutes (`round_min` under `[display]`; 1 shows exact minutes). The clock and
  "updated" times are not rounded, and `schedule.json` and the saved predictions
  keep exact times.
- `plan-based`: an activity before this one has fewer than 5 past examples, so
  the `duration_min` from your list was used. No range is shown.
- `no estimate`: no history and no `duration_min`; it was counted as 0 minutes.
- `stale data`: the ship position or event log has not updated recently.
  Ranges are hidden until it recovers.
- `manual N%`: this time was moved by an expected start you entered, or follows
  one. No range is shown, because your estimate has no known spread.

### Expected start times

An expected start is blended with the model's time for that activity:

| how far ahead | weight of your time |
|---|---|
| 12 h or more | 100% |
| 7 h | 50% |
| 2 h or less | 0% (model only) |

"How far ahead" is the later of your time and the model's. So a night tow you
expect at 22:00 tomorrow stays at 22:00 until the evening, then the model takes
over as the activity gets close. If your time is later than the model's, the
ship is predicted to wait and everything after moves with it. If it is earlier
than the work before it allows, the model's time is used and a note says so.
The weight shown is the average over the simulated runs. Change the 12 h and
2 h with `manual_full_h` and `manual_zero_h` under `[model]`.

## Development

```sh
uv run pytest
uv run ruff check . && uv run ruff format .
```

### Evaluating model changes

Judge a change to the model on past cruises before it sails. Run these from a cruise folder (they read its `aibol.toml` and the history cache):

```sh
aibol model-diagnostics                       # how transit speed and durations vary
aibol evaluate --variant station=model.station_weight=20,model.leg_weight=20
aibol evaluate --holdout-since 2025-01-01 --variant k20=model.station_weight=20 --out eval
```

`aibol evaluate` replays every cached cruise, or only the ones named, through the same loop as `aibol backtest`.
- **How it replays:** every 4 h by default (`--every-h`), with 200 runs per prediction (`--runs`). Only data known at each replay time is used. Replays run in parallel on all cores (`--jobs`).
- **Variants:** each `--variant NAME=section.setting=value,...` overrides `[model]` or `[thresholds]` settings, and is compared with the base settings on exactly the same predictions.
- **What it reports,** for each variant, overall and by lead time:
  - **|err| P50:** median absolute error of the median prediction, in minutes. **err P50:** median signed error; positive means predicted too late.
  - **CRPS:** how far the whole predicted distribution is from what happened, in minutes; lower is better. It rewards both accuracy and honest ranges, and equals the absolute error for a single-valued prediction.
  - **cover:** the share of history-based predictions whose P10–P90 range held the actual start (ideally 0.80).
  - **PIT < 0.1 and PIT > 0.9:** the share of actual starts earlier than 90% of runs, and later than 90% of runs (ideally 0.10 each). Higher values mean the ranges are too narrow on that side.
- **Against base:** the mean CRPS difference, with a 90% interval from a bootstrap that resamples whole cruises, and how many cruises improved. A difference whose interval excludes 0 is unlikely to be noise.
- **Held out:** `--holdout-since DATE` reports cruises starting before DATE and from DATE separately. Choose settings on the first block and judge them only on the second. Settings tuned and scored on the same cruises look better than they are.
- **Saved predictions:** `--out DIR` writes `DIR/<variant>.parquet`, one row per scored prediction (cruise, replay time, activity, station, lead, P10/P50/P90, error, PIT, CRPS), for your own analysis.

A model that needs new code is compared the same way: add a setting that selects it in `build_models()`, then evaluate that setting as a variant.

### The model layer

The simulator (`src/aibol/predict/simulate.py`) depends on interfaces, not on the model classes. The interfaces are `typing.Protocol`s in `src/aibol/model/base.py`: durations (with station approach and overhead), transit legs and tow speed.

- **Per-run samplers.** Each simulated run starts with `start_run(rng)` on every model. All the run's draws, the leg home included, go through the samplers it returns, so a model can keep state for one run (a cruise-wide speed effect, say). The current models have none.
- **One factory.** `build_models()` in `src/aibol/model/factory.py` is the one place models are built, for live predictions and `aibol backtest` alike. Wire a new model in there.
- **Pinned output.** `tests/test_model_interfaces.py` pins `simulate()`'s output for two fixed plans, so a refactor that changes a single draw fails. If a change to predictions is intended, re-record with `AIBOL_REGOLDEN=1 uv run pytest tests/test_model_interfaces.py`.
