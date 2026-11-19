"""Ship position and speed from the sharp-tracker HTTP API."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal

import httpx

from aibol.events.track import Fix, Track
from aibol.geo import distance_nm

ShipStatus = Literal["fresh", "stale", "unavailable"]


def parse_positions(rows: list[dict]) -> list[Fix]:
    """sharp-tracker /api/positions rows {t, lat, lon, sog, cog} to fixes."""
    fixes = []
    for r in rows:
        if r.get("t") is None or r.get("lat") is None or r.get("lon") is None:
            continue
        t = datetime.fromisoformat(str(r["t"]).replace("Z", "+00:00"))
        t = t.replace(tzinfo=UTC) if t.tzinfo is None else t.astimezone(UTC)
        fixes.append(Fix(t, float(r["lat"]), float(r["lon"]), r.get("sog"), r.get("cog")))
    return sorted(fixes, key=lambda f: f.time)


class ShipClient:
    def __init__(self, base_url: str, timeout_s: float = 20.0, client: httpx.Client | None = None):
        self.base_url = base_url.rstrip("/")
        self.client = client or httpx.Client(timeout=timeout_s)

    def positions(self, window_hours: float = 24.0, max_points: int = 5000) -> list[Fix]:
        r = self.client.get(
            f"{self.base_url}/api/positions",
            params={"window_hours": window_hours, "max_points": max_points},
        )
        r.raise_for_status()
        return parse_positions(r.json())


@dataclass
class FlaggedFix:
    fix: Fix
    reason: str


@dataclass
class ShipState:
    status: ShipStatus
    time: datetime | None = None
    lat: float | None = None
    lon: float | None = None
    cog_deg: float | None = None
    sog_kn: float | None = None  # latest reading
    sog_smoothed_kn: float | None = None  # time-weighted mean over the window
    age_s: float | None = None
    flagged: list[FlaggedFix] = field(default_factory=list)
    error: str | None = None
    track: Track = field(default_factory=lambda: Track([]))


def clean_fixes(fixes: list[Fix], max_speed_kn: float) -> tuple[list[Fix], list[FlaggedFix]]:
    """Drop impossible fixes and implied jumps faster than max_speed_kn; report each one."""
    kept: list[Fix] = []
    flagged: list[FlaggedFix] = []
    for f in fixes:
        if not (-90 <= f.lat <= 90 and -180 <= f.lon <= 180):
            flagged.append(FlaggedFix(f, "position out of range"))
            continue
        if f.sog_kn is not None and (f.sog_kn < 0 or f.sog_kn > max_speed_kn):
            flagged.append(FlaggedFix(f, f"speed {f.sog_kn:.1f} kn above {max_speed_kn:.0f} kn"))
            continue
        if kept:
            prev = kept[-1]
            hours = (f.time - prev.time).total_seconds() / 3600
            d = distance_nm(prev.lat, prev.lon, f.lat, f.lon)
            if hours <= 0 or d / hours > max_speed_kn:
                flagged.append(
                    FlaggedFix(f, f"jump of {d:.1f} nm in {hours * 60:.1f} min from previous fix")
                )
                continue
        kept.append(f)
    return kept, flagged


def smoothed_sog(fixes: list[Fix], end: datetime, window_min: float) -> float | None:
    """Time-weighted mean speed over ground in the window ending at `end`, in knots.

    Each reading counts for the time until the next reading (the last one until
    `end`), so uneven sampling does not bias the mean.
    """
    start = end - timedelta(minutes=window_min)
    pts = [f for f in fixes if f.time >= start and f.time <= end and f.sog_kn is not None]
    if not pts:
        return None
    total = weight = 0.0
    for a, b in zip(pts, [*pts[1:], None], strict=False):
        w = ((b.time if b else end) - a.time).total_seconds() or 1.0
        total += a.sog_kn * w
        weight += w
    return total / weight


def ship_state(
    fixes: list[Fix],
    now: datetime,
    stale_after_min: float,
    window_min: float,
    max_speed_kn: float,
) -> ShipState:
    kept, flagged = clean_fixes(fixes, max_speed_kn)
    if not kept:
        return ShipState("unavailable", flagged=flagged, error="no usable position fixes")
    last = kept[-1]
    age = (now - last.time).total_seconds()
    return ShipState(
        status="fresh" if age <= stale_after_min * 60 else "stale",
        time=last.time,
        lat=last.lat,
        lon=last.lon,
        cog_deg=last.cog_deg,
        sog_kn=last.sog_kn,
        sog_smoothed_kn=smoothed_sog(kept, last.time, window_min),
        age_s=age,
        flagged=flagged,
        track=Track(kept),
    )


class ShipMonitor:
    """Polls sharp-tracker and keeps the last good state when it cannot be reached."""

    def __init__(self, client: ShipClient, stale_after_min, window_min, max_speed_kn):
        self.client = client
        self.stale_after_min = stale_after_min
        self.window_min = window_min
        self.max_speed_kn = max_speed_kn
        self.state = ShipState("unavailable", error="not polled yet")

    def poll(self, now: datetime | None = None) -> ShipState:
        now = now or datetime.now(UTC)
        try:
            fixes = self.client.positions()
        except (httpx.HTTPError, ValueError) as e:
            prev = self.state
            prev.status = "unavailable"
            prev.error = f"position service unavailable: {e}"
            if prev.time is not None:
                prev.age_s = (now - prev.time).total_seconds()
            return prev
        self.state = ship_state(
            fixes, now, self.stale_after_min, self.window_min, self.max_speed_kn
        )
        return self.state
