"""The edit view's API: lock, draft with predictions, publish, discard, mark done.

Changes go to a draft (`plan.store.PlanStore`) that only the edit view sees, with
predictions made for it on every change. The large-print display and the full
schedule keep showing the published list until the draft is published. Marking a
row done does not wait: it changes the published list at once (and the draft).

Only the holder of the edit lock (`lock.EditLock`) may change anything; everyone
else gets the edit view read-only, with who is editing.
"""

from __future__ import annotations

from collections.abc import Callable

from aibol.plan.models import Plan
from aibol.plan.store import COLUMNS, PlanStore, StoreError
from aibol.web.lock import EditLock, LockedError


class EditError(Exception):
    def __init__(self, status: int, message: str, **extra):
        self.status = status
        self.message = message
        self.extra = extra
        super().__init__(message)

    def body(self) -> dict:
        return {"error": self.message} | self.extra


class EditApi:
    def __init__(
        self,
        store: PlanStore,
        lock: EditLock,
        predict_draft: Callable[[Plan], dict],
        on_publish: Callable[[], object] = lambda: None,
        allow_edits: bool = True,
        manual_hours: tuple[float, float] = (12.0, 2.0),  # for the page's help text
    ):
        self.store = store
        self.lock = lock
        self.predict_draft = predict_draft
        self.on_publish = on_publish
        self.allow_edits = allow_edits
        self.manual_full_h, self.manual_zero_h = manual_hours

    # -- reading -----------------------------------------------------------------

    def _draft_info(self, d: dict | None, version: str | None) -> dict | None:
        if d is None:
            return None
        return {
            "by": d.get("by"),
            "since": d.get("since"),
            "updated": d.get("updated"),
            "base_changed": d.get("base_version") != version,
        }

    def state(self) -> dict:
        pub = self.store.published()
        d = self.store.draft()
        draft = self._draft_info(d, pub["version"])
        if draft is not None:
            draft["rows"] = d["rows"]
        return {
            "editable": self.allow_edits,
            "timezone": self.store.tz,
            "manual_full_h": self.manual_full_h,
            "manual_zero_h": self.manual_zero_h,
            "columns": list(COLUMNS),
            "stations": sorted(s.name for s in self.store.stations.stations),
            "events": sorted(self.store.normalizer.rules),
            # Every event name (lower case, single spaces) that is a tow: end fields apply.
            "tow_events": sorted(
                k
                for k, a in self.store.normalizer.names.items()
                if self.store.normalizer.rules[a].tow
            ),
            # Every Depart/Arrive event name: "start" or "end"; expected_start is planned.
            "cruise_events": {
                k: self.store.normalizer.rules[a].cruise
                for k, a in self.store.normalizer.names.items()
                if self.store.normalizer.rules[a].cruise
            },
            "published": pub,
            "draft": draft,
            "lock": self.lock.info(),
        }

    def editing(self) -> dict:
        """For the schedule pages: who is editing, any unpublished draft, the last edit."""
        pub_version = self.store.published()["version"]
        draft = self._draft_info(self.store.draft(), pub_version)
        return {"lock": self.lock.info(), "draft": draft, **self.store.edit_info()}

    def _predict(self, plan: Plan | None) -> list[dict] | None:
        return self.predict_draft(plan)["events"] if plan is not None else None

    def draft_predictions(self) -> dict:
        d = self.store.draft()
        if d is None:
            return {"draft": False, "events": None, "errors": []}
        plan, errors = self.store.check(d["rows"])
        return {"draft": True, "events": self._predict(plan), "errors": errors}

    # -- lock --------------------------------------------------------------------

    def _holder(self, body: dict):
        if not self.allow_edits:
            raise EditError(403, "editing the events list is turned off on this server")
        try:
            return self.lock.holder(body.get("token"))
        except LockedError as e:
            raise EditError(423, "someone else is editing the events list", holder=e.holder) from e

    def take_lock(self, body: dict, addr: str) -> dict:
        if not self.allow_edits:
            raise EditError(403, "editing the events list is turned off on this server")
        name = str(body.get("name") or "").strip()[:40]
        try:
            token, before = self.lock.acquire(
                name, addr, body.get("token"), bool(body.get("force"))
            )
        except LockedError as e:
            raise EditError(423, "someone else is editing the events list", holder=e.holder) from e
        return {"token": token, "took_over_from": before}

    def renew(self, body: dict) -> dict:
        ok = self.lock.renew(str(body.get("token") or ""))
        return {"ok": ok, "lock": self.lock.info()}

    def release(self, body: dict) -> dict:
        self.lock.release(str(body.get("token") or ""))
        return {"ok": True}

    # -- changes -----------------------------------------------------------------

    def save_draft(self, body: dict) -> dict:
        h = self._holder(body)
        try:
            r = self.store.save_draft(body.get("rows"), h.name or h.addr)
        except StoreError as e:
            raise EditError(e.status, e.message, errors=e.errors) from e
        return {
            "ids": r["ids"],
            "errors": r["errors"],
            "warnings": r["warnings"],
            "events": self._predict(r["plan"]),
        }

    def discard(self, body: dict) -> dict:
        self._holder(body)
        self.store.discard()
        return {"ok": True}

    def publish(self, body: dict) -> dict:
        h = self._holder(body)
        try:
            r = self.store.publish(h.name or h.addr, bool(body.get("force")))
        except StoreError as e:
            key = "changes" if e.status == 409 else "errors"
            raise EditError(e.status, e.message, **{key: e.errors}) from e
        self.on_publish()
        return r

    def set_status(self, body: dict) -> dict:
        """Mark a row done, or not done, at once (no publishing needed)."""
        h = self._holder(body)
        key = str(body.get("id") or "")
        try:
            r = self.store.set_done(key, bool(body.get("done")), h.name or h.addr)
        except StoreError as e:
            raise EditError(e.status, e.message) from e
        if r["published"]:
            self.on_publish()
        return r
