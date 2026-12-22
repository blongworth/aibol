"""An event-log endpoint that returns JSON or CSV rows and accepts `since`."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx

from aibol.sources.elog.base import _Incremental, rows_to_events


@dataclass
class HttpElogSource(_Incremental):
    """The shipboard Elog over HTTP. Asks only for events since the last one read."""

    url: str = ""
    since_param: str = "since"
    timeout_s: float = 20.0
    client: httpx.Client | None = None

    def poll(self) -> int:
        client = self.client or httpx.Client(timeout=self.timeout_s)
        params = {}
        if self.events:
            params[self.since_param] = self.events[-1].time.isoformat()
        try:
            r = client.get(self.url, params=params)
            r.raise_for_status()
        except httpx.HTTPError as e:
            self.error = f"Elog unavailable: {e}"
            return 0
        if "json" in r.headers.get("content-type", ""):
            body = r.json()
            rows = body.get("data", body.get("events", [])) if isinstance(body, dict) else body
        else:
            rows = list(csv.DictReader(io.StringIO(r.text)))
        events, self.problems = rows_to_events(rows, self.cruise)
        self.last_success, self.error = datetime.now(UTC), None
        return self._add(events)
