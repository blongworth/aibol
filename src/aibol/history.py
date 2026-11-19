"""Turn the cached past-cruise data into per-cruise event logs."""

from __future__ import annotations

import polars as pl

from aibol.events.normalize import Event, Normalizer
from aibol.events.track import Fix, Track
from aibol.events.visits import CruiseLog, process_cruise
from aibol.sources.nes_api import HistoryCache
from aibol.sources.stations import StationTable


def events_from_frame(df: pl.DataFrame) -> list[Event]:
    return [
        Event(
            time=r["time"],
            instrument=r["instrument"] or "",
            action=r["action"] or "",
            station=r["station"],
            cast=r["cast"],
            latitude=r["latitude"],
            longitude=r["longitude"],
            comment=r["comment"],
            cruise=r["cruise"],
        )
        for r in df.sort("time").iter_rows(named=True)
        if r["time"] is not None
    ]


def track_from_frame(df: pl.DataFrame) -> Track:
    return Track(
        [
            Fix(r["time"], r["latitude"], r["longitude"], r["speed_over_ground"])
            for r in df.iter_rows(named=True)
        ]
    )


def load_history(
    cache: HistoryCache,
    normalizer: Normalizer,
    stations: StationTable,
    radius_nm: float,
    exclude: set[str] | None = None,
) -> dict[str, CruiseLog]:
    """One CruiseLog per cached cruise (minus `exclude`), with tracks where cached."""
    events = cache.load("events")
    track = cache.load("track")
    exclude = exclude or set()
    logs = {}
    for cruise in events["cruise"].unique().sort().to_list():
        if cruise in exclude:
            continue
        ev = events_from_frame(events.filter(pl.col("cruise") == cruise))
        tr = track_from_frame(track.filter(pl.col("cruise") == cruise)) if track.height else None
        logs[cruise] = process_cruise(ev, normalizer, stations, tr, radius_nm)
    return logs
