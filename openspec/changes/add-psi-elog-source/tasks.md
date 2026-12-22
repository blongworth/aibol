# Tasks

## 1. Samples and package layout

- [x] 1.1 Collect ELOG test pages into `tests/data/elog/`, each with a header noting where it came from:
  - a CSV export, an XML export and an HTML list
  - a login form, if the logbook needs a login
  - the URLs that produced them

  Source: the ship's ELOG if a sample is available, otherwise another elogd (a reachable public PSI logbook, or a locally run elogd, which needs approval to install). Verify that the export parameter, login field names, attribute names and time zone are recorded in design.md (Open Questions → Decisions).
- [x] 1.2 Turn `sources/elog.py` into the `sources/elog/` package (`base.py`, `csv.py`, `http.py`, `__init__.py` re-exports), moving the code unchanged. Verify that `uv run pytest -m "not network"` passes with no test edits, and that `from aibol.sources.elog import CsvEventSource, HttpElogSource, rows_to_events` still works.

## 2. Settings and factory

- [x] 2.1 Add `ElogSettings` (`kind`, `url`, `path`, `logbook`, `format`, `window_days`, `poll_min_s`, `timezone`, `time_format`, `username`, `password_env`, `password_file`, `fields`) as `Sources.elog`.
  - Reject `password` and unknown kinds.
  - Reject `elog_url` or `elog_csv` set alongside `[sources.elog]`.

  Verify config tests for "Unknown kind", "Password in settings", the conflict error and the defaults.
- [x] 2.2 Change `make_event_source()` to take the `Sources` settings and dispatch on kind, mapping legacy `elog_url`/`elog_csv` to `http`/`csv`; update `runner.py` and `cli.py` (`check-plan`). Verify "Existing settings keep working" with a runner test, and that a `kind = "csv"` table reads the same file.

## 3. PSI ELOG source

- [x] 3.1 Write the parsers for CSV (delimiter sniffed), XML and the HTML summary table, each returning `(message_id, attributes)` rows. Verify each against its file from 1.1, including the message IDs and an entry with an empty attribute.
- [x] 3.2 Write the field map and time handling: ISO with an offset, then `time_format`, then naive + `timezone`; missing time or instrument is reported by message ID. Verify tests for "Ship uses different attribute names", "Entry with no instrument", "Local entry date" and "Naive time without a time zone setting".
- [x] 3.3 Write the `PsiElogSource` fetcher: one GET of the listing with `last`/`npp` and the export parameter, the `auto` fallback to HTML, and the `poll_min_s` limit. Verify tests against `FakeElog` serving the files for "Export available", "Only the HTML list" and "Polling no faster than allowed" (count the server's requests).
- [x] 3.4 Track entries by message ID: replace edited entries, drop missing ones inside the window and report them, and keep entries older than the window. Verify tests for "Station corrected after logging", "Entry deleted" and "Old entries outside the window".
- [x] 3.5 Add login with `username` and a password from `password_env` or `password_file`: retry once after a login page or 401, and keep credentials out of every error. Verify tests with `FakeElog` requiring a cookie: guest access needs no login, a good login reads entries, "Login rejected" keeps the last events, and the password string appears in no `error`, `problems` or log record.
- [x] 3.6 Keep the last good events on fetch or parse failure, with the status unavailable and the reason in the detail. Verify a test where the server stops after one good poll, checking the status `SourceInfo` in `schedule.json`.

## 4. Probe command and docs

- [x] 4.1 Add `aibol elog-probe`, printing the URL without credentials, the format, the entry count, the first and last events, the attributes seen and unused, and the problems. It exits 1 when no events are read and writes nothing. Verify a CLI test for "Setting up a new ship", and that `out/` and the history cache are untouched.
- [x] 4.2 Document `[sources.elog]` in `aibol.example.toml` (commented-out `psi` example) and the README (live event log: setting up a ship's ELOG with `elog-probe`, and passwords in `/etc/default/aibol`). Verify that the example settings load in a config test, with the commented block valid TOML once uncommented.

## 5. Integration

- [x] 5.1 Run `aibol -C <AR106 folder> elog-probe` against the ELOG files from 1.1 (served by `FakeElog`, or the real logbook if reachable), then `run --once` with `kind = "psi"`. Verify that the events match the CSV export of the same entries and that the schedule builds.
- [x] 5.2 Run `uv run ruff check src tests`, `uv run ruff format --check src tests` and `uv run pytest -m "not network"`, and verify all pass.

## Workflow follow-up

- Implement on a new branch off `main`.
- Re-check the export parameter and login on the ship's ELOG at the start of the next cruise with `elog-probe`, and update the defaults if they differ.
- Archive after `add-cruise-schedule-predictor`, so the `event-log` capability exists.
