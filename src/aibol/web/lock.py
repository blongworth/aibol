"""One editor at a time for the edit view.

The page takes the lock when it opens the edit view and renews it every 20 s. A lock
not renewed for `timeout_s` (a closed laptop, a dead tab) expires, and anyone may
take over a live lock after confirming. The draft is not tied to the lock: whoever
holds the lock next carries on with it. Names are whatever the user typed; there is
no authentication, as on the rest of the ship network page.
"""

from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime


@dataclass
class Holder:
    token: str
    name: str
    addr: str
    since: datetime
    seen: float  # clock time of the last renewal

    def info(self, now: float) -> dict:
        return {
            "name": self.name,
            "addr": self.addr,
            "since": self.since.isoformat(timespec="seconds").replace("+00:00", "Z"),
            "idle_s": round(now - self.seen),
        }


class LockedError(Exception):
    def __init__(self, holder: dict):
        self.holder = holder
        super().__init__(f"being edited by {holder['name'] or holder['addr']}")


class EditLock:
    def __init__(self, timeout_s: float = 120.0, clock=time.monotonic, wall=None):
        self.timeout_s = timeout_s
        self.clock = clock
        self.wall = wall or (lambda: datetime.now(UTC))
        self._holder: Holder | None = None
        self._mx = threading.Lock()

    def _alive(self) -> Holder | None:
        h = self._holder
        if h is not None and self.clock() - h.seen > self.timeout_s:
            self._holder = None
        return self._holder

    def acquire(self, name: str, addr: str, token: str | None = None, force: bool = False):
        """Take the lock. Returns (token, info about whoever held it before, or None).

        Raises LockedError while someone else holds it, unless `force` (take over).
        """
        with self._mx:
            h = self._alive()
            if h is not None and token and h.token == token:
                h.seen, h.name, h.addr = self.clock(), name, addr
                return token, None
            if h is not None and not force:
                raise LockedError(h.info(self.clock()))
            before = h.info(self.clock()) if h is not None else None
            self._holder = Holder(secrets.token_urlsafe(16), name, addr, self.wall(), self.clock())
            return self._holder.token, before

    def renew(self, token: str) -> bool:
        with self._mx:
            h = self._alive()
            if h is None or h.token != token:
                return False
            h.seen = self.clock()
            return True

    def release(self, token: str) -> None:
        with self._mx:
            h = self._alive()
            if h is not None and h.token == token:
                self._holder = None

    def holder(self, token: str | None) -> Holder:
        """The holder, if `token` is theirs; otherwise LockedError (holder) or LockedError({})."""
        with self._mx:
            h = self._alive()
            if h is not None and token and h.token == token:
                h.seen = self.clock()  # any change counts as activity
                return h
            raise LockedError(h.info(self.clock()) if h else {"name": "", "addr": ""})

    def info(self) -> dict | None:
        with self._mx:
            h = self._alive()
            return h.info(self.clock()) if h else None
