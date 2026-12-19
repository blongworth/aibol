# Proposal

## Why

At sea, the shipboard event log is a PSI ELOG server (elogd), which has no JSON or REST API. `HttpElogSource` expects an endpoint that returns JSON or CSV rows and accepts a `since` parameter. The running ELOG offers neither, so live predictions currently depend on someone exporting a CSV by hand.

ELOG's own web interface lists recent entries and can export them, so aibol can read the live log without any change on the ship. That reader has to be replaceable: an Elog API is expected later, and it should drop in without touching the model.

## What Changes

- A new `psi` event source reads the ELOG logbook's recent-entries page.
  - It uses the logbook's CSV or XML export when the server offers one, and falls back to the HTML summary table.
  - It maps ELOG attributes to event fields with a configurable field map.
- Settings get a `[sources.elog]` table:
  - `kind`: `psi`, `http` or `csv`
  - `url`, `logbook`, `format` (`auto`, `csv`, `xml` or `html`), `window_days`, `poll_min_s`
  - `timezone` and `time_format` for the entry times
  - `fields`: the attribute map
  - `username`, with the password read from an environment variable or a file outside the settings.
  - The existing `elog_url` and `elog_csv` keep working, as `http` and `csv`.
- Entries are tracked by ELOG message ID:
  - an entry edited at sea replaces its earlier version
  - an entry that disappears from the window is dropped and reported
- Reading is GET-only and at most one request per poll. A failed fetch or parse keeps the last good events and reports the source as stale or unavailable, with the reason.
- A new `aibol elog-probe` command fetches once and prints the URL, the detected format, the parsed events and any problems. It is for setting up each ship.
- The source is chosen by `kind` through one factory. A future Elog API is a new `kind` with its own reader; prediction code only sees the event-source interface.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

`event-log` is defined by `add-cruise-schedule-predictor` (not yet archived), so the delta only adds requirements:

- reading the live log from a PSI ELOG web interface
- choosing the source by kind
- message-ID tracking of edits and deletions
- time zone handling for ELOG times
- login without a password in the settings
- the probe command

## Impact

- Code:
  - `sources/elog.py`: becomes a package, with the existing sources unchanged
  - a new `PsiElogSource` with fetch, parse and field-map parts, and a source factory
  - `config.py`: the `[sources.elog]` table
  - `cli.py`: `elog-probe`
  - `predict/runner.py`: builds the source through the factory
- Docs: README (live event log), `aibol.example.toml`.
- Tests: offline tests against saved ELOG pages; login, edit and delete tests against a local stand-in server.
- No new dependencies. CSV and XML use the standard library, and the HTML table is read with `html.parser`.
- Needs from a ship's ELOG before the parser is finalised:
  - a saved list page and an export, with their URLs
  - the attribute names
  - the time zone of the entry dates
  - whether a login is needed

  Until a sample arrives, the formats are built and tested against pages from another elogd: a public PSI logbook if one is reachable, else a locally run elogd (installing it needs approval). Meanwhile the field map defaults to the R2R names aibol already reads (`dateTime8601`, `Instrument`, `Action`, …).
