"""Shared loading for the model research scripts (read-only use of aibol)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from aibol.cli import _stations_and_names  # noqa: E402
from aibol.config import load_config  # noqa: E402
from aibol.events.visits import transit_legs  # noqa: E402
from aibol.history import load_history  # noqa: E402
from aibol.model.recency import cruise_starts  # noqa: E402
from aibol.sources.nes_api import HistoryCache  # noqa: E402

CFG_PATH = Path.home() / "Projects/lter/aibol-data/cruises/ar106/aibol.toml"


def load():
    import os

    os.chdir(CFG_PATH.parent)
    cfg = load_config(CFG_PATH)
    stations, names = _stations_and_names(cfg)
    cache = HistoryCache(cfg.paths.history)
    history = load_history(cache, names, stations, cfg.thresholds.station_radius_nm)
    return cfg, stations, names, cache, history


def legs_by_cruise(history, stations, r):
    return {
        c: [lg for lg in transit_legs(log.visits, stations, r, activities=log.activities)]
        for c, log in history.items()
    }


__all__ = ["load", "legs_by_cruise", "cruise_starts"]
