# Design

## Context

See proposal.md for why. The current code:

- **`sources/elog.py`:**
  - The `EventSource` protocol: `events`, `last_success`, `error`, `poll()`, `status()`.
  - `_Incremental`, which de-duplicates by `Event.key()` (time, instrument, action, station, cast) and keeps events sorted.
  - `CsvEventSource`, `HttpElogSource`, `rows_to_events()` (loose column aliases), and `make_event_source(url, csv_path, cruise, timeout)`.
- **The runner and `check-plan`** (`cli.py`) build the source with `make_event_source(...)` and read only the protocol. `SourceInfo` reports status, age and a detail string.
- **Settings:** `Sources.elog_url` and `Sources.elog_csv`; every section has `extra="forbid"`.
- **What PSI documents** (userguide, config, faq, adminguide):
  - Listing parameters: `?last=N` (days), `?npp=N` (entries per page) and `?<attribute>=<value>` filters.
  - Find can "export to CSV or XML", but its URL parameter isn't documented. elogd versions seen in the field use `mode=CSV1`/`CSV3`/`XML`; this must be confirmed on the ship's server.
  - An RSS feed (`elog.rdf`) exists, for guest-readable logbooks only.
  - Login is a session cookie from a form post, and the form fields aren't documented. Guest read access is common.
  - There is no JSON API. Entry IDs are unique integers that appear in entry URLs.

## Goals / Non-Goals

**Goals:**
- Read the live ELOG with no change on the ship, while being gentle on the server.
- Make replacing the reader a matter of adding one class and one `kind`.
- Report every source problem that would surprise a user.

**Non-Goals:**
- Writing to the ELOG.
- Attachments, threaded replies, or entry text beyond the mapped `comment`.
- Reading elogd's flat files on disk, or running an elogd mirror. Both are possible later as other kinds.
- Using the RSS feed. Checked on the AR105-03 ELOG: each item title is the attribute values joined by commas, with no names, and empty attributes are left out, so the fields cannot be told apart. It is also guest-only and holds a fixed number of items rather than a time window.

## Decisions

**1. A package with one module per kind.**
`sources/elog.py` becomes `sources/elog/`:
- `base.py`: `EventSource`, `_Incremental`, `rows_to_events`, `SourceStatus`
- `csv.py`, `http.py`: the existing classes, moved unchanged
- `psi.py`: the new source
- `__init__.py`: re-exports and `make_event_source(cfg)`

The factory takes the whole `Sources` settings and dispatches on `kind` through a dict. A future API source adds `api.py` and one dict entry. Existing imports from `aibol.sources.elog` keep working.

*Alternative:* add the class to the existing file. Rejected: the PSI source has three parts and its own tests, and the file would mix four transports.

**2. `PsiElogSource` = fetcher + parser + field map.**
- **Fetcher:** an `httpx.Client` with a cookie jar. It does `GET {url}/{logbook}/?last={window_days}&npp=1000` plus the export parameter for the chosen format, and logs in when needed (decision 5).
- **Parser:** `parse(body) -> (format, list[Row])`, where `Row = (message_id, {attribute: value})`. The format is sniffed from the body: elogd sends every export as `text/plain`.
  - `csv`: the `csv` module, with the delimiter sniffed (CSV1 uses `,`, CSV3 uses `;`).
  - `xml`: `xml.etree.ElementTree`, one element per entry.
  - `html`: an `html.parser` subclass that finds the summary table. Its header row gives the attribute names, and each row's link `…/<id>` gives the message ID.

  Under `format = "auto"`, the source asks for CSV first. If the reply is HTML (an older elogd ignores the parameter), it parses that as `html` and remembers the format for later polls.
- **Field map:** `fields` maps event fields to attribute names. It is applied before `rows_to_events()`, so time and number parsing stay in one place. Default: time ← `dateTime8601`, falling back to `Date`; instrument ← `Instrument`; and so on for the R2R names.

*Alternative:* scrape single entries with `?cmd=download` per ID. Rejected: one request per entry, and the format is undocumented.

**3. Message-ID tracking replaces key de-duplication for this kind.**
`PsiElogSource` keeps `_by_id: dict[str, Event]` and the time of each entry. Each poll:
- upserts every listed ID, replacing the event if it changed
- removes IDs that were read before and are newer than the window start but missing from this listing
- rebuilds `events` sorted by time

A missing entry is reported in `problems` once. `Event` is unchanged; the ID lives in the source.

*Why:* key de-duplication turns an edit into a second event, and keeps a deleted entry forever.

**4. Times.**
- Order of attempts:
  1. ISO 8601 with an offset or `Z`
  2. `time_format` via `strptime`
  3. ISO without an offset, plus `timezone`
- A naive time with no `timezone` set is a problem, and the poll adds nothing (spec "ELOG times in UTC").
- `zoneinfo` comes from the standard library, which matches the display timezone handling.

**5. Login.**
- Credentials:
  - `username` comes from the settings.
  - The password comes from `os.environ[password_env]` or from the first line of `password_file`.
  - A `password` key in the settings fails validation, through a model validator with a clear message.
- The login form post (field names `uname`/`upwd`, used by current elogd) is isolated in `PsiElogSource._login()`. It is checked against the ship's server before it is relied on.
- A 401 response, or a login form returned instead of entries, means "login needed": the source logs in once and retries the listing once. A second failure reports "ELOG login failed for user <username>".
- The client never logs the URL with credentials. Error messages are built from the URL without query parameters.

**6. Load limits.**
- `poll_min_s` (default 60) is enforced inside `poll()`. A poll called sooner returns 0 without a request and keeps the last status.
- One listing request per poll, with `npp` large enough for the window. If the listing is paged anyway (more entries than `npp`), this is reported as a problem rather than fetched page by page.

**7. Settings shape.**

```toml
[sources.elog]
kind = "psi"            # psi | http | csv
url = "http://elog.ship.local:8080"
logbook = "EventLog"
format = "auto"         # auto | csv | xml | html
window_days = 2
poll_min_s = 60
timezone = "UTC"        # for times without an offset; required if the ELOG gives none
time_format = ""        # strptime format for non-ISO times, e.g. "%a %b %d %H:%M:%S %Y"
username = ""           # empty: guest access
password_env = "AIBOL_ELOG_PASSWORD"
password_file = ""

[sources.elog.fields]
time = "dateTime8601"
instrument = "Instrument"
```

- `Sources` gains `elog: ElogSettings | None`.
- When it is set, `elog_url` and `elog_csv` must be empty (validation error otherwise).
- `http` reuses `url`, and `csv` uses a `path` key.

**8. `elog-probe`.**
- Builds the source with the factory and calls one `poll()`, ignoring `poll_min_s`.
- Prints the report the spec lists. Attribute names come from the parsed rows before mapping.
- Exits 1 when no events were read.
- Writes nothing.

**9. Test files.**
`tests/data/elog/` holds saved pages, with their origin in `tests/data/elog/SOURCES.md` (CSV has no comment syntax):
- the CSV export
- the XML export
- an HTML list
- a login form
- edited and deleted versions are built in the tests from small CSV1 exports

Until a ship sample exists, these come from another elogd. Each file's header comment records where it came from. When the ship sample arrives it is added beside them and becomes the primary test. The local `FakeElog` server in `tests/test_elog.py` is extended to serve these pages and to require a cookie.

## Risks / Trade-offs

- **[The export parameter or login fields differ on the ship's elogd]** → `format = "auto"` falls back to HTML. The probe shows what was detected. Both are isolated in one method each, and are confirmed first with the ship sample (task 1.1).
- **[The HTML summary hides attributes that aren't listed as columns]** → The summary columns are set by the logbook's `List display`. The probe reports the attributes seen, so a missing one is visible. Prefer an export when it works.
- **[A large window or busy logbook makes the listing heavy]** → The default window is 2 days, `npp` is capped, and polls are at least 60 s apart. Paging is reported, not followed.
- **[Times are ambiguous]** → An explicit `timezone` is required for naive times, and nothing is ever assumed silently.
- **[Credentials leak through errors]** → Errors come from the scheme, host and path only, and tests assert that the password never appears in output.

## Migration Plan

- Existing `elog_url` and `elog_csv` settings are unchanged.
- To use the live ELOG: add `[sources.elog] kind = "psi"` with the URL and logbook, run `aibol elog-probe`, adjust `fields`, `timezone` and `format` until it reports events, then restart the service.
- If a login is needed, put the password in `/etc/default/aibol` (the service's `EnvironmentFile`) as `AIBOL_ELOG_PASSWORD`, not in the cruise folder.
- Rollback: remove `[sources.elog]` and go back to `elog_csv`.

## Settled by a real ELOG

Checked on 2026-12-22 against the AR105-03 science event log, `http://elog.whoi.edu:8026/ar105-03-SE/` (elogd 3.1.4, guest read). Samples are in `tests/data/elog/`.

- **Export parameter:** `mode=CSV1` (`,`), `mode=CSV3` (`;`, adds `Text`) and `mode=XML` all work with `last=<days>`. `auto` asks for `CSV1`.
- **Content type:** every export is `text/plain`, so the format is told from the body.
- **Paging:** exports ignore `npp` and are never paged. An empty window gives a header-only CSV, not HTML. Only the HTML list is paged, and it states its total (`<b>20 Entries</b>`), which is how paging is detected.
- **Attributes:** the R2R names (`dateTime8601`, `Instrument`, `Action`, `Station`, `Cast`, `Latitude`, `Longitude`, `Comment`). The default map reads all 20 entries with no problems.
- **Times:** `dateTime8601` has an offset (`+00:00`). `Date` is RFC 2822 with a double space, parsed by `email.utils`.
- **Missing values:** the string `NaN`. It is read as empty for every field, in `base.text()`, which also fixes `elog_csv` and `elog_url` reading `NaN` as a station name.
- **HTML list:** shows only the list columns, with no `Date` or `dateTime8601`. Mapping `time = "GPS_Time"` with `time_format = "%Y/%m/%d %H:%M:%S"` and `timezone = "UTC"` reads it. Its rows have no closing `</tr>`.
- **Login:** not needed here. The login form fields (`uname`, `upwd`) are still unconfirmed on a real server, and are tested only against `FakePsiElog`.

## Open Questions

- Whether other ships' ELOGs need a login, and whether elogd's login form is as assumed. `elog-probe` reports "needs a login" when they do.
