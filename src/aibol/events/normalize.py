"""Map raw instrument, action and event names to canonical names."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from importlib import resources
from pathlib import Path
from typing import Literal

import yaml

Pairing = Literal["deploy-recover", "start-stop", "instant"]


@dataclass(frozen=True)
class ActivityRule:
    name: str
    pairing: Pairing
    blocking: bool
    infer_end: bool = False
    tow: bool = False  # blocks the ship and moves it from a start to an end position
    deploy_min: float = 0.0  # handling before a tow goes in the water
    recover_min: float = 0.0  # handling after it comes out
    cruise: Literal["start", "end"] | None = None  # events-list Depart/Arrive rows


@dataclass(frozen=True)
class Event:
    """One event-log row, as read from any source. Times are UTC."""

    time: datetime
    instrument: str
    action: str
    station: str | None = None
    cast: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    comment: str | None = None
    cruise: str | None = None

    def key(self) -> tuple:
        """Identity used to de-duplicate repeated reads of the same log."""
        return (self.time, self.instrument, self.action, self.station, self.cast)


@dataclass(frozen=True)
class NormEvent:
    event: Event
    kind: Literal["activity", "ignored", "unmapped"]
    activity: str  # canonical name, or the raw instrument when not mapped
    action: str  # deploy | recover | start | stop | abort, or the raw action
    rule: ActivityRule | None = None
    station: str | None = None  # resolved station name

    @property
    def time(self) -> datetime:
        return self.event.time


def _rule(name: str, a: dict) -> ActivityRule:
    tow = bool(a.get("tow", False))
    blocking = bool(a["blocking"])
    if tow and not blocking:
        raise ValueError(f"mapping table: {name} is a tow, so it must be blocking: true")
    allowances = {}
    for k in ("deploy_min", "recover_min"):
        v = float(a.get(k, 0) or 0)
        if v < 0:
            raise ValueError(f"mapping table: {name} {k} must not be negative (got {v:g})")
        allowances[k] = v
    cruise = a.get("cruise")
    if cruise not in (None, "start", "end"):
        raise ValueError(f"mapping table: {name} cruise must be start or end (got {cruise!r})")
    if cruise and tow:
        raise ValueError(f"mapping table: {name} cannot be both a tow and a cruise {cruise}")
    return ActivityRule(
        name=name,
        pairing=a["pairing"],
        blocking=blocking,
        infer_end=bool(a.get("infer_end", False)),
        tow=tow,
        cruise=cruise,
        **allowances,
    )


def _key(name: str | None) -> str:
    return re.sub(r"\s+", " ", (name or "").strip()).lower()


@dataclass
class Normalizer:
    rules: dict[str, ActivityRule]
    names: dict[str, str]  # normalized raw name -> canonical activity
    actions: dict[str, str]
    ignore: set[str]
    unmapped: set[str] = field(default_factory=set)

    @classmethod
    def from_yaml(cls, path: Path | None = None) -> Normalizer:
        if path is None:
            ref = resources.files("aibol.data").joinpath("instruments.yaml")
            text = ref.read_text()
        else:
            text = Path(path).read_text()
        spec = yaml.safe_load(text)
        rules, names = {}, {}
        for name, a in spec["activities"].items():
            rules[name] = _rule(name, a)
            for raw in [name, *a.get("names", [])]:
                names[_key(raw)] = name
        actions = {_key(raw): canon for canon, raws in spec["actions"].items() for raw in raws}
        return cls(rules, names, actions, {_key(x) for x in spec.get("ignore", [])})

    def activity(self, raw: str | None) -> str | None:
        """Canonical activity for a raw instrument or event name, or None if unknown."""
        return self.names.get(_key(raw))

    def normalize(self, e: Event, station: str | None = None) -> NormEvent:
        action = self.actions.get(_key(e.action), (e.action or "").strip())
        canon = self.activity(e.instrument)
        if canon:
            return NormEvent(e, "activity", canon, action, self.rules[canon], station)
        if _key(e.instrument) in self.ignore:
            return NormEvent(e, "ignored", e.instrument, action, None, station)
        self.unmapped.add((e.instrument or "").strip())
        return NormEvent(e, "unmapped", (e.instrument or "").strip(), action, None, station)
