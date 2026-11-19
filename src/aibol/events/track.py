"""A ship track: time-ordered positions with lookups used for arrival/departure."""

from __future__ import annotations

import bisect
from dataclasses import dataclass
from datetime import datetime, timedelta

from aibol.geo import distance_nm

MAX_GAP = timedelta(minutes=15)


@dataclass(frozen=True)
class Fix:
    time: datetime
    lat: float
    lon: float
    sog_kn: float | None = None
    cog_deg: float | None = None


class Track:
    def __init__(self, fixes: list[Fix]):
        self.fixes = sorted(fixes, key=lambda f: f.time)
        self.times = [f.time for f in self.fixes]

    def __bool__(self) -> bool:
        return bool(self.fixes)

    def covers(self, t: datetime) -> bool:
        """True when a fix exists within MAX_GAP of t on both sides."""
        i = bisect.bisect_left(self.times, t)
        before = i > 0 and t - self.times[i - 1] <= MAX_GAP
        after = i < len(self.times) and self.times[i] - t <= MAX_GAP
        return (before or (i < len(self.times) and self.times[i] == t)) and after

    def departure(
        self, after: datetime, lat: float, lon: float, radius_nm: float, until: datetime | None
    ) -> datetime | None:
        """First fix after `after` farther than radius_nm from (lat, lon)."""
        i = bisect.bisect_right(self.times, after)
        prev = after
        for f in self.fixes[i:]:
            if until is not None and f.time > until:
                return None
            if f.time - prev > MAX_GAP:
                return None  # gap in the track: departure not observable
            if distance_nm(f.lat, f.lon, lat, lon) > radius_nm:
                return f.time
            prev = f.time
        return None

    def arrival(
        self, before: datetime, lat: float, lon: float, radius_nm: float, since: datetime | None
    ) -> datetime | None:
        """Earliest time of the unbroken run of fixes within radius ending at `before`."""
        i = bisect.bisect_right(self.times, before)
        arrived = None
        prev = before
        for f in reversed(self.fixes[:i]):
            if since is not None and f.time < since:
                break
            if prev - f.time > MAX_GAP:
                break
            if distance_nm(f.lat, f.lon, lat, lon) > radius_nm:
                break
            arrived = f.time
            prev = f.time
        return arrived
