"""Live event-log sources, one module per kind, chosen by `make_event_source`."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from aibol.sources.elog.base import (
    COLUMN_ALIASES,
    EventSource,
    SourceStatus,
    _Incremental,
    rows_to_events,
)
from aibol.sources.elog.csv import CsvEventSource
from aibol.sources.elog.http import HttpElogSource
from aibol.sources.elog.psi import DEFAULT_FIELDS, PsiElogSource

if TYPE_CHECKING:
    from aibol.config import ElogSettings, Sources

__all__ = [
    "COLUMN_ALIASES",
    "CsvEventSource",
    "EventSource",
    "HttpElogSource",
    "KINDS",
    "PsiElogSource",
    "SourceStatus",
    "_Incremental",
    "make_event_source",
    "rows_to_events",
]


def _password(e: ElogSettings) -> str | None:
    """The ELOG password from the environment, else the first line of password_file."""
    if not e.username:
        return None
    if os.environ.get(e.password_env):
        return os.environ[e.password_env]
    if e.password_file is not None:
        try:
            lines = Path(e.password_file).read_text().splitlines()
        except OSError:
            return None
        return lines[0].strip() if lines else None
    return None


def _fields(e: ElogSettings) -> dict[str, list[str]]:
    out = dict(DEFAULT_FIELDS)
    for name, attrs in e.fields.items():
        out[name] = [attrs] if isinstance(attrs, str) else list(attrs)
    return out


def _psi(e: ElogSettings, cruise: str | None, timeout_s: float) -> PsiElogSource:
    hint = f"the environment variable {e.password_env}"
    if e.password_file is not None:
        hint += f" or the file {e.password_file}"
    return PsiElogSource(
        cruise=cruise,
        url=e.url,
        logbook=e.logbook,
        format=e.format,
        window_days=e.window_days,
        poll_min_s=e.poll_min_s,
        timezone=e.timezone,
        time_format=e.time_format,
        fields=_fields(e),
        username=e.username,
        password=_password(e),
        password_hint=hint,
        timeout_s=timeout_s,
    )


def _http(e: ElogSettings, cruise: str | None, timeout_s: float) -> HttpElogSource:
    return HttpElogSource(cruise=cruise, url=e.url, timeout_s=timeout_s)


def _csv(e: ElogSettings, cruise: str | None, timeout_s: float) -> CsvEventSource:
    return CsvEventSource(cruise=cruise, path=Path(e.path or ""))


KINDS: dict[str, Callable[[ElogSettings, str | None, float], EventSource]] = {
    "psi": _psi,
    "http": _http,
    "csv": _csv,
}


def make_event_source(sources: Sources, cruise: str | None) -> EventSource | None:
    """The configured event source, or None when there is none.

    `[sources.elog]` picks the reader by `kind`; without it, the older `elog_url`
    and `elog_csv` settings mean `http` and `csv`."""
    from aibol.config import ElogSettings

    e = sources.elog
    if e is None:
        if sources.elog_url:
            e = ElogSettings(kind="http", url=sources.elog_url)
        elif sources.elog_csv:
            e = ElogSettings(kind="csv", path=sources.elog_csv)
        else:
            return None
    return KINDS[e.kind](e, cruise, sources.timeout_s)
