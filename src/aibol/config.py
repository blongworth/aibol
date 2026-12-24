"""Configuration loaded from aibol.toml. Every setting has a default.

Units are in the field names: _min minutes, _s seconds, _nm nautical miles,
_kn knots.
"""

from __future__ import annotations

import logging
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from aibol.model.vessel import vessel_of

DEFAULT_CONFIG_FILE = Path("aibol.toml")
log = logging.getLogger(__name__)


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


ELOG_FIELDS = (
    "time",
    "instrument",
    "action",
    "station",
    "cast",
    "latitude",
    "longitude",
    "comment",
)


class ElogSettings(_Section):
    """[sources.elog]: where the live event log comes from, and how to read it."""

    kind: Literal["psi", "http", "csv"] = "psi"
    url: str = ""  # psi: the elogd server; http: the endpoint
    path: Path | None = None  # csv: the export file
    logbook: str = ""  # psi: the logbook name, as in the URL
    format: Literal["auto", "csv", "xml", "html"] = "auto"
    window_days: int = Field(2, ge=1)
    poll_min_s: float = Field(60.0, ge=0)
    timezone: str | None = None  # for entry times without an offset
    time_format: str = ""  # strptime format for times that are not ISO 8601
    username: str = ""  # empty: guest access
    password_env: str = "AIBOL_ELOG_PASSWORD"
    password_file: Path | None = None
    # Event field → ELOG attribute name, or a list of names tried in order.
    fields: dict[str, str | list[str]] = {}

    @model_validator(mode="before")
    @classmethod
    def _no_password(cls, data):
        if isinstance(data, dict) and "password" in data:
            raise ValueError(
                "do not put the ELOG password in the settings: "
                "use password_env (an environment variable) or password_file"
            )
        return data

    @field_validator("fields")
    @classmethod
    def _known_fields(cls, v: dict) -> dict:
        unknown = sorted(set(v) - set(ELOG_FIELDS))
        if unknown:
            raise ValueError(f"unknown field(s) {unknown}: use {', '.join(ELOG_FIELDS)}")
        return v

    @field_validator("timezone")
    @classmethod
    def _zone(cls, v: str | None) -> str | None:
        if v:
            from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

            try:
                ZoneInfo(v)
            except (ZoneInfoNotFoundError, ValueError) as e:
                raise ValueError(f"unknown time zone {v!r}") from e
        return v or None

    @model_validator(mode="after")
    def _needs_location(self) -> ElogSettings:
        if self.kind in ("psi", "http") and not self.url:
            raise ValueError(f"kind = {self.kind!r} needs url")
        if self.kind == "csv" and self.path is None:
            raise ValueError("kind = 'csv' needs path")
        return self


class Sources(_Section):
    ship_url: str = "http://localhost:8000"
    elog_url: str | None = None
    elog_csv: Path | None = None
    elog: ElogSettings | None = None
    nes_api_url: str = "https://nes-lter-api.whoi.edu/api/v3"
    timeout_s: float = Field(20.0, gt=0)

    @model_validator(mode="after")
    def _one_elog(self) -> Sources:
        if self.elog is not None and (self.elog_url or self.elog_csv):
            raise ValueError(
                "set either [sources.elog] or sources.elog_url/elog_csv, not both: "
                "move the old setting into [sources.elog]"
            )
        return self


class Paths(_Section):
    plan: Path = Path("plan/events.csv")
    history: Path = Path("data/history")
    out: Path = Path("out")
    instruments: Path | None = None  # None: use the packaged mapping table


class Thresholds(_Section):
    ship_stale_min: float = Field(10.0, gt=0)
    elog_stale_min: float = Field(30.0, gt=0)
    schedule_stale_min: float = Field(15.0, gt=0)
    min_samples: int = Field(5, ge=1)
    station_radius_nm: float = Field(1.0, gt=0)
    coord_conflict_nm: float = Field(2.0, gt=0)
    on_station_kn: float = Field(2.0, gt=0)
    stopped_kn: float = Field(1.0, ge=0)
    max_speed_kn: float = Field(20.0, gt=0)
    sog_window_min: float = Field(30.0, gt=0)
    # Plausible tow speeds made good, for history samples and planned tows.
    tow_speed_min_kn: float = Field(1.5, gt=0)
    tow_speed_max_kn: float = Field(7.0, gt=0)

    @model_validator(mode="after")
    def _tow_range(self) -> Thresholds:
        if self.tow_speed_min_kn >= self.tow_speed_max_kn:
            raise ValueError("tow_speed_min_kn must be less than tow_speed_max_kn")
        return self


class Model(_Section):
    current_weight: float = Field(3.0, gt=0)  # current cruise's activity durations
    # Current cruise's transit legs and tows count this much each ...
    current_transit_weight: float = Field(10.0, gt=0)
    # ... and each past cruise's 0.5 ** (age in years / this).
    recency_half_life_y: float = Field(1.0, gt=0)
    # Duration samples from the activity's own station count this much more (1: off).
    station_weight: float = Field(1.0, ge=1)
    # Transit legs between the same two stations, same direction, count this much more (1: off).
    leg_weight: float = Field(1.0, ge=1)
    # Retired: history is weighted by age, not vessel. Accepted so old settings files load.
    vessel_weight: float | None = Field(None, exclude=True)
    n_runs: int = Field(2000, ge=10)
    seed: int = 42
    max_duration_min: float = Field(600.0, gt=0)
    default_transit_kn: float = Field(9.0, gt=0)
    # Expected starts entered by users count fully this far ahead or more ...
    manual_full_h: float = Field(12.0, ge=0)
    # ... and not at all this close, with a linear change between.
    manual_zero_h: float = Field(2.0, ge=0)
    history_cruise_types: list[str] = ["NES-LTER"]
    history_cruises: list[str] = []  # empty: every cruise of the types above

    @model_validator(mode="after")
    def _retired(self) -> Model:
        if self.vessel_weight is not None:
            log.warning(
                "[model] vessel_weight is no longer used; "
                "history is weighted by age (recency_half_life_y)"
            )
        return self


class Display(_Section):
    timezone: str = "America/New_York"
    display_count: int = Field(3, ge=1, le=20)
    # Times on the page are rounded to this many minutes (1: not rounded). schedule.json is exact.
    round_min: int = Field(5, ge=1, le=60)

    @field_validator("round_min")
    @classmethod
    def _divides_hour(cls, v: int) -> int:
        if 60 % v:
            raise ValueError("must divide 60 evenly (1, 2, 3, 4, 5, 6, 10, 12, 15, 20, 30 or 60)")
        return v


class Run(_Section):
    poll_s: float = Field(60.0, gt=0)
    predict_every_s: float = Field(300.0, gt=0)
    plan_check_s: float = Field(2.0, gt=0)  # re-predict this soon after the events list changes
    host: str = "0.0.0.0"
    port: int = Field(8080, ge=1, le=65535)
    allow_edits: bool = True  # the #edit page may replace the events list
    lock_timeout_s: float = Field(120.0, ge=30)  # an edit lock not renewed this long expires


class Config(_Section):
    cruise: str = ""
    vessel: str = ""
    sources: Sources = Sources()
    paths: Paths = Paths()
    thresholds: Thresholds = Thresholds()
    model: Model = Model()
    display: Display = Display()
    run: Run = Run()

    @property
    def current_vessel(self) -> str | None:
        """The `vessel` setting, else the letters that start `cruise`; None when neither."""
        return vessel_of(self.vessel) or vessel_of(self.cruise)


def load_config(path: Path | None = None) -> Config:
    """Load settings from a TOML file; a missing default file gives defaults."""
    if path is None:
        path = DEFAULT_CONFIG_FILE
        if not path.exists():
            return Config()
    with open(path, "rb") as f:
        return Config.model_validate(tomllib.load(f))
