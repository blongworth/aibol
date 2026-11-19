"""Known NES-LTER stations: name lookup and nearest-station matching."""

from __future__ import annotations

import re
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

import polars as pl

from aibol.geo import distance_nm


@dataclass(frozen=True)
class Station:
    name: str
    lat: float
    lon: float


class StationTable:
    def __init__(self, stations: list[Station]):
        self.stations = stations
        self._by_key = {s.name.lower(): s for s in stations}

    @classmethod
    def from_frame(cls, df: pl.DataFrame) -> StationTable:
        return cls(
            [
                Station(r["station"], float(r["latitude"]), float(r["longitude"]))
                for r in df.drop_nulls(["latitude", "longitude"]).iter_rows(named=True)
            ]
        )

    @classmethod
    def packaged(cls) -> StationTable:
        """Station snapshot shipped with aibol (works offline)."""
        ref = resources.files("aibol.data").joinpath("stations.csv")
        with resources.as_file(ref) as p:
            return cls.from_frame(pl.read_csv(p))

    @classmethod
    def load(cls, history_dir: Path | None = None) -> StationTable:
        """Stations from the history cache when present, else the packaged snapshot."""
        if history_dir is not None and (Path(history_dir) / "stations.parquet").exists():
            return cls.from_frame(pl.read_parquet(Path(history_dir) / "stations.parquet"))
        return cls.packaged()

    def lookup(self, name: str | None) -> Station | None:
        """Exact name match, ignoring case and surrounding spaces."""
        if not name:
            return None
        return self._by_key.get(name.strip().lower())

    def nearest(self, lat: float, lon: float, radius_nm: float) -> Station | None:
        best, best_d = None, radius_nm
        for s in self.stations:
            d = distance_nm(lat, lon, s.lat, s.lon)
            if d <= best_d:
                best, best_d = s, d
        return best

    def resolve(
        self, name: str | None, lat: float | None, lon: float | None, radius_nm: float
    ) -> Station | None:
        """Station for a logged event.

        An exact name wins. Free text ("L5 underway", "Between L6 and d6a") or a
        missing name falls back to the nearest station within radius_nm of the
        event position. Free text with no position resolves only when it starts
        with a known station name.
        """
        s = self.lookup(name)
        if s:
            return s
        if lat is not None and lon is not None:
            return self.nearest(lat, lon, radius_nm)
        if name:
            first = re.split(r"[\s,;]+", name.strip())[0]
            return self.lookup(first) if first.lower() != "between" else None
        return None
