"""A PSI ELOG logbook (elogd), read through its web interface.

elogd has no JSON API. A logbook's list page takes `last=<days>` and `mode=CSV1`,
`CSV3` or `XML` to export the listed entries. Exports are never paged and come back
as text/plain, so the format is told from the body. Without an export, the HTML
list's table is read instead: it shows only the logbook's list columns.

Entries are tracked by ELOG message ID, so an entry edited at sea replaces its
earlier event and an entry deleted inside the window is dropped.
"""

from __future__ import annotations

import csv
import io
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

import httpx

from aibol.events.normalize import Event
from aibol.sources.elog.base import _Incremental, make_event, text

Row = tuple[str, dict[str, str]]  # (message ID, {attribute: value})

DEFAULT_FIELDS: dict[str, list[str]] = {
    "time": ["dateTime8601", "Date"],
    "instrument": ["Instrument"],
    "action": ["Action"],
    "station": ["Station"],
    "cast": ["Cast"],
    "latitude": ["Latitude"],
    "longitude": ["Longitude"],
    "comment": ["Comment"],
}
EXPORT_MODE = {"csv": "CSV1", "xml": "XML"}
NPP = 1000  # entries per page for the HTML list
DELETE_MARGIN = timedelta(minutes=10)  # entries this close to the window start may drop out


class ParseError(ValueError):
    pass


class LoginNeeded(Exception):
    pass


# -- parsing -------------------------------------------------------------------


def decode(body: bytes) -> str:
    try:
        return body.decode("utf-8-sig")
    except UnicodeDecodeError:
        return body.decode("latin-1")  # elogd's default charset


def sniff(body: bytes) -> str:
    """The format of a reply: csv, xml, html or login."""
    head = decode(body[:4096]).lstrip().lower()
    if 'name="upwd"' in head or "name=upwd" in head:
        return "login"
    if "<elog_list" in head:
        return "xml"
    if head.startswith(("<!doctype html", "<html", "<?xml")) or "<html" in head:
        return "html"
    return "csv"


def parse(body: bytes) -> tuple[str, list[Row]]:
    """Rows of a reply body, whatever format it is in."""
    fmt = sniff(body)
    if fmt == "login":
        raise LoginNeeded
    return fmt, {"csv": parse_csv, "xml": parse_xml, "html": parse_html}[fmt](body)


def parse_csv(body: bytes) -> list[Row]:
    s = decode(body)
    first = s.split("\n", 1)[0]
    delim = ";" if first.count(";") > first.count(",") else ","
    reader = csv.DictReader(io.StringIO(s), delimiter=delim)
    if not reader.fieldnames or "Message ID" not in reader.fieldnames:
        raise ParseError(f"not an ELOG CSV export (header {first[:80]!r})")
    rows = []
    for r in reader:
        mid = (r.pop("Message ID") or "").strip()
        r.pop(None, None)  # values beyond the header
        if mid:
            rows.append((mid, {k: v or "" for k, v in r.items()}))
    return rows


def parse_xml(body: bytes) -> list[Row]:
    try:
        root = ET.fromstring(body)
    except ET.ParseError as e:
        raise ParseError(f"unreadable ELOG XML export: {e}") from e
    rows = []
    for entry in root.iter("ENTRY"):
        attrs, mid = {}, ""
        for child in entry:
            if child.tag == "MID":
                mid = (child.text or "").strip()
            elif child.tag == "DATE":
                attrs["Date"] = child.text or ""
            elif child.tag == "TEXT":
                attrs["Text"] = child.text or ""
            elif child.tag != "ENCODING":
                attrs[child.tag] = child.text or ""
        if mid:
            rows.append((mid, attrs))
    return rows


class _ListTable(HTMLParser):
    """The summary table of an elogd list page: header names and one row per entry.

    elogd leaves its rows unclosed (`<tr>` follows `<tr>`), so a row ends at the next
    `<tr>` or at the end of the table."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.header: list[str] = []
        self.rows: list[tuple[str | None, list[str]]] = []
        self._cell: list[str] | None = None
        self._th = False
        self._row: tuple[str | None, list[str]] | None = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class") or ""
        if tag == "tr":
            self._end_row()
        elif tag == "th" and cls == "listtitle":
            self._th, self._cell = True, []
        elif tag == "td" and re.fullmatch(r"list\d+", cls):
            if self._row is None:
                self._row = (None, [])
            self._cell = []
        elif tag == "a" and self._cell is not None and self._row is not None:
            m = re.search(r"/(\d+)$", a.get("href") or "")
            if m and self._row[0] is None:
                self._row = (m.group(1), self._row[1])

    def handle_endtag(self, tag):
        if tag == "th" and self._th:
            self.header.append("".join(self._cell or []).strip())
            self._th, self._cell = False, None
        elif tag == "td" and self._cell is not None and self._row is not None:
            self._row[1].append("".join(self._cell).replace("\xa0", " ").strip())
            self._cell = None
        elif tag == "table":
            self._end_row()

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)

    def _end_row(self):
        if self._row is not None and self._row[1]:
            self.rows.append(self._row)
        self._row = None


def parse_html(body: bytes) -> list[Row]:
    p = _ListTable()
    p.feed(decode(body))
    p.close()
    if not p.header:
        raise ParseError("no ELOG entry list in the page")
    return [(mid, dict(zip(p.header, cells, strict=False))) for mid, cells in p.rows if mid]


def html_total(body: bytes) -> int | None:
    """The entry count an HTML list states ("<b>20 Entries</b>")."""
    m = re.search(r"<b>(\d+) Entr(?:y|ies)</b>", decode(body))
    return int(m.group(1)) if m else None


# -- times -----------------------------------------------------------------------


class NaiveTime(ValueError):
    pass


def elog_time(value: str, timezone: str | None, time_format: str = "") -> datetime:
    """An entry time in UTC: ISO 8601 or RFC 2822 with an offset, else `time_format`,
    else naive ISO; a time without an offset is read in `timezone`."""
    v = value.strip()
    t: datetime | None = None
    try:
        t = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        pass
    if t is None and time_format:
        try:
            t = datetime.strptime(v, time_format)
        except ValueError:
            pass
    if t is None:
        try:
            t = parsedate_to_datetime(v)
        except TypeError, ValueError, IndexError:
            raise ValueError(f"unreadable time {value!r}") from None
    if t.tzinfo is None:
        if not timezone:
            raise NaiveTime(value)
        t = t.replace(tzinfo=ZoneInfo(timezone))
    return t.astimezone(UTC)


# -- the source --------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass
class PsiElogSource(_Incremental):
    """A PSI ELOG logbook's recent entries, by message ID."""

    url: str = ""
    logbook: str = ""
    format: str = "auto"  # auto | csv | xml | html
    window_days: int = 2
    poll_min_s: float = 60.0
    timezone: str | None = None
    time_format: str = ""
    fields: dict[str, list[str]] = field(default_factory=lambda: dict(DEFAULT_FIELDS))
    username: str = ""
    password: str | None = field(default=None, repr=False)
    password_hint: str = "password_env or password_file"
    timeout_s: float = 20.0
    client: httpx.Client | None = None
    clock: Callable[[], datetime] = _now

    # What the last poll saw, for the probe and the status line.
    detected_format: str | None = None
    attributes: list[str] = field(default_factory=list)
    entries: int = 0
    _by_id: dict[str, Event] = field(default_factory=dict)
    _entry_time: dict[str, datetime] = field(default_factory=dict)
    _last_request: datetime | None = None

    @property
    def list_url(self) -> str:
        """The logbook's list URL, without query or credentials."""
        base = self.url.rstrip("/")
        return f"{base}/{self.logbook.strip('/')}/" if self.logbook else f"{base}/"

    def _params(self, fmt: str) -> dict:
        params: dict = {"last": self.window_days}
        if fmt in EXPORT_MODE:
            params["mode"] = EXPORT_MODE[fmt]
        else:
            params["npp"] = NPP
        return params

    @property
    def request_url(self) -> str:
        fmt = self._request_format()
        return self.list_url + "?" + "&".join(f"{k}={v}" for k, v in self._params(fmt).items())

    def _request_format(self) -> str:
        if self.format != "auto":
            return self.format
        return "html" if self.detected_format == "html" else "csv"

    def _client(self) -> httpx.Client:
        if self.client is None:
            self.client = httpx.Client(timeout=self.timeout_s, follow_redirects=True)
        return self.client

    # -- reading ---------------------------------------------------------------

    def poll(self, force: bool = False) -> int:
        """Read the listing once; return how many events were added, changed or dropped.
        A poll sooner than `poll_min_s` after the last request reads nothing."""
        now = self.clock()
        if (
            not force
            and self._last_request is not None
            and (now - self._last_request).total_seconds() < self.poll_min_s
        ):
            return 0
        self._last_request = now
        try:
            body = self._fetch()
            fmt, rows = parse(body)
        except LoginNeeded:
            self.error = self._login_problem()
            return 0
        except httpx.HTTPError as e:
            self.error = f"ELOG unavailable at {self.list_url}: {type(e).__name__}"
            return 0
        except ParseError as e:
            self.error = f"ELOG reply not read: {e}"
            return 0
        problems = []
        if fmt == "html":
            total = html_total(body)
            if total is not None and total > len(rows):
                problems.append(
                    f"the ELOG list is paged ({len(rows)} of {total} entries read): "
                    "lower window_days"
                )
        self.detected_format = fmt  # under auto, later polls ask for this format
        return self._update(rows, now, problems)

    def _fetch(self) -> bytes:
        """One listing request; if the server asks for a login, logs in and asks once more."""
        client = self._client()
        r = client.get(self.list_url, params=self._params(self._request_format()))
        if r.status_code == 401 or (r.status_code == 200 and sniff(r.content) == "login"):
            if not self.username or self.password is None:
                raise LoginNeeded
            self._login()
            r = client.get(self.list_url, params=self._params(self._request_format()))
            if r.status_code == 401 or (r.status_code == 200 and sniff(r.content) == "login"):
                raise LoginNeeded
        r.raise_for_status()
        return r.content

    def _login(self) -> None:
        """elogd's login form: a POST of uname and upwd to the logbook, which sets
        session cookies on the client."""
        self._client().post(
            self.list_url,
            data={"uname": self.username, "upwd": self.password or "", "redir": ""},
        )

    def _login_problem(self) -> str:
        if not self.username:
            return (
                "the ELOG needs a login: set [sources.elog] username, "
                f"and the password in {self.password_hint}"
            )
        if self.password is None:
            return f"no ELOG password for user {self.username}: set {self.password_hint}"
        return f"ELOG login failed for user {self.username}"

    # -- events ----------------------------------------------------------------

    def _pick(self, attrs: dict[str, str], name: str) -> str | None:
        for a in self.fields.get(name, []):
            v = text(attrs.get(a))
            if v is not None:
                return v
        return None

    def _update(self, rows: list[Row], now: datetime, problems: list[str]) -> int:
        seen = []
        for _, attrs in rows:
            seen += [a for a in attrs if a not in seen]
        new: dict[str, Event] = {}
        entry_time: dict[str, datetime] = {}
        naive = False
        for mid, attrs in rows:
            get = {name: self._pick(attrs, name) for name in self.fields}
            if not get.get("time") or not get.get("instrument"):
                problems.append(f"message {mid}: missing time or instrument")
                continue
            try:
                t = elog_time(get["time"], self.timezone, self.time_format)
            except NaiveTime:
                naive = True
                continue
            except ValueError as e:
                problems.append(f"message {mid}: {e}")
                continue
            new[mid] = make_event(get, t, self.cruise)
            entry_time[mid] = self._entry_date(attrs) or t
        self.attributes, self.entries = seen, len(rows)
        if naive:
            self.problems = problems
            self.error = (
                'ELOG entry times have no time zone: set [sources.elog] timezone (e.g. "UTC")'
            )
            return 0
        changes = 0
        for mid, ev in new.items():
            if self._by_id.get(mid) != ev:
                self._by_id[mid] = ev
                changes += 1
            self._entry_time[mid] = entry_time[mid]
        listed = {mid for mid, _ in rows}
        window_start = now - timedelta(days=self.window_days) + DELETE_MARGIN
        for mid in [m for m in self._by_id if m not in listed]:
            if self._entry_time.get(mid, self._by_id[mid].time) >= window_start:
                del self._by_id[mid]
                self._entry_time.pop(mid, None)
                problems.append(f"message {mid} no longer in the log")
                changes += 1
        self.events = sorted(self._by_id.values(), key=lambda e: e.time)
        self.problems = problems
        self.last_success, self.error = now, None
        return changes

    def _entry_date(self, attrs: dict[str, str]) -> datetime | None:
        """When the entry was written (its ELOG Date), which `last=` filters on."""
        v = text(attrs.get("Date"))
        if v is None:
            return None
        try:
            return elog_time(v, self.timezone or "UTC")
        except ValueError:
            return None

    @property
    def used_attributes(self) -> set[str]:
        return {a for names in self.fields.values() for a in names}
