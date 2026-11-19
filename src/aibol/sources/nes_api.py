"""NES-LTER API v3 client and the local Parquet history cache.

The API is only needed before sailing (`aibol build-history`). Predictions read
the cache and never touch the network.
"""

from __future__ import annotations

import io
import json
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path

import httpx
import polars as pl

DEFAULT_URL = "https://nes-lter-api.whoi.edu/api/v3"
PAGE_LIMIT = 1000

EVENT_COLUMNS = {
    "cruise": pl.String,
    "time": pl.Datetime("us", "UTC"),
    "instrument": pl.String,
    "action": pl.String,
    "station": pl.String,
    "cast": pl.String,
    "comment": pl.String,
    "latitude": pl.Float64,
    "longitude": pl.Float64,
}
TRACK_COLUMNS = {
    "cruise": pl.String,
    "time": pl.Datetime("us", "UTC"),
    "latitude": pl.Float64,
    "longitude": pl.Float64,
    "speed_over_ground": pl.Float64,  # knots
}


class NesApi:
    """Thin client for the parts of API v3 that aibol uses."""

    def __init__(self, base_url: str = DEFAULT_URL, client: httpx.Client | None = None):
        self.base_url = base_url.rstrip("/")
        self.client = client or httpx.Client(timeout=60.0, follow_redirects=True)

    def _get(self, path: str, **params) -> httpx.Response:
        params = {k: v for k, v in params.items() if v is not None}
        r = self.client.get(f"{self.base_url}{path}", params=params)
        r.raise_for_status()
        return r

    def fetch(self, dataset: str, **params) -> list[dict]:
        """All rows of a /data/{dataset} query, following next_cursor until done."""
        rows: list[dict] = []
        cursor = None
        while True:
            body = self._get(f"/data/{dataset}", limit=PAGE_LIMIT, cursor=cursor, **params).json()
            rows.extend(body["data"])
            meta = body.get("meta", {})
            cursor = meta.get("next_cursor")
            if not cursor or not body["data"]:
                expected = meta.get("row_count")
                if expected is not None and expected != len(rows):
                    raise RuntimeError(
                        f"{dataset} {params}: API reports {expected} rows, received {len(rows)}"
                    )
                return rows

    def cruises(self) -> list[dict]:
        return self._get("/cruises").json()["cruises"]

    def stations(self) -> list[dict]:
        return self._get("/stations").json()["stations"]

    def file(self, cruise: str, filename: str) -> bytes:
        return self._get(f"/files/{cruise}/{filename}").content


def _frame(rows: list[dict], schema: dict) -> pl.DataFrame:
    if not rows:
        return pl.DataFrame(schema=schema)
    df = pl.DataFrame(rows, infer_schema_length=None)
    out = []
    for name, dtype in schema.items():
        if name not in df.columns:
            out.append(pl.lit(None, dtype=dtype).alias(name))
        elif dtype == pl.Datetime("us", "UTC") and df[name].dtype == pl.String:
            out.append(pl.col(name).str.to_datetime(time_zone="UTC", time_unit="us"))
        else:
            out.append(pl.col(name).cast(dtype))
    return df.select(out)


def fetch_events(api: NesApi, cruise: str) -> pl.DataFrame:
    return _frame(api.fetch("events", cruise=cruise), EVENT_COLUMNS).with_columns(
        pl.lit(cruise).alias("cruise")
    )


def fetch_casts(api: NesApi, cruise: str) -> pl.DataFrame:
    schema = {
        "cruise": pl.String,
        "cast": pl.String,
        "time": pl.Datetime("us", "UTC"),
        "nearest_station": pl.String,
        "max_depth_m": pl.Float64,
    }
    return _frame(api.fetch("casts", cruise=cruise), schema).with_columns(
        pl.lit(cruise).alias("cruise")
    )


def fetch_track(api: NesApi, cruise: str) -> pl.DataFrame:
    """Underway position and speed for a cruise, from the whole-cruise Parquet file."""
    df = pl.read_parquet(io.BytesIO(api.file(cruise, "underway.parquet")))
    df = df.with_columns(pl.lit(cruise).alias("cruise"))
    missing = [c for c in TRACK_COLUMNS if c not in df.columns]
    for c in missing:
        df = df.with_columns(pl.lit(None, dtype=TRACK_COLUMNS[c]).alias(c))
    df = df.select([pl.col(c).cast(t) for c, t in TRACK_COLUMNS.items()])
    return df.drop_nulls(["time", "latitude", "longitude"]).sort("time")


class HistoryCache:
    """Past cruises' events, casts and tracks stored as Parquet in one directory."""

    FILES = ("events", "casts", "track")

    def __init__(self, directory: Path):
        self.dir = Path(directory)

    def path(self, name: str) -> Path:
        return self.dir / f"{name}.parquet"

    def exists(self) -> bool:
        return all(self.path(n).exists() for n in self.FILES)

    def meta(self) -> dict:
        p = self.dir / "meta.json"
        return json.loads(p.read_text()) if p.exists() else {}

    def load(self, name: str) -> pl.DataFrame:
        if not self.path(name).exists():
            raise FileNotFoundError(
                f"history cache has no {name}.parquet in {self.dir}; run `aibol build-history`"
            )
        return pl.read_parquet(self.path(name))

    def build(self, api: NesApi, cruises: Iterable[str], log=print) -> dict:
        frames: dict[str, list[pl.DataFrame]] = {n: [] for n in self.FILES}
        problems: list[str] = []
        done: list[str] = []
        for cruise in cruises:
            for name, fetch in (("events", fetch_events), ("casts", fetch_casts)):
                try:
                    frames[name].append(fetch(api, cruise))
                except (httpx.HTTPError, RuntimeError) as e:
                    problems.append(f"{cruise} {name}: {e}")
            try:
                frames["track"].append(fetch_track(api, cruise))
            except httpx.HTTPError as e:
                problems.append(f"{cruise} track: {e}")
            done.append(cruise)
            log(f"  {cruise}: done")
        self.dir.mkdir(parents=True, exist_ok=True)
        counts = {}
        for name, parts in frames.items():
            parts = [p for p in parts if p.height]
            df = pl.concat(parts, how="vertical_relaxed") if parts else pl.DataFrame()
            df.write_parquet(self.path(name))
            counts[name] = df.height
        try:
            stations = pl.DataFrame(api.stations()).select("station", "latitude", "longitude")
            stations.write_parquet(self.path("stations"))
        except httpx.HTTPError as e:
            problems.append(f"stations: {e}")
        meta = {
            "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "cruises": done,
            "rows": counts,
            "problems": problems,
        }
        (self.dir / "meta.json").write_text(json.dumps(meta, indent=2))
        return meta


def history_cruises(api: NesApi, types: list[str], explicit: list[str] | None) -> list[str]:
    """Cruise ids to cache: the explicit list, or every cruise of the given types with events."""
    if explicit:
        return [c.lower() for c in explicit]
    return [
        c["cruise"]
        for c in api.cruises()
        if c.get("cruise_type") in types and c.get("datasets", {}).get("events")
    ]
