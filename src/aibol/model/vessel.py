"""Which ship a cruise was on, and which history samples a distribution uses.

A cruise's vessel is the letters that start its id (ar104 -> ar). A distribution
uses only the current vessel's samples (past cruises on it plus the current
cruise) when there are at least min_samples of them; otherwise it uses all ships,
with the current vessel's past samples weighted vessel_weight.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

SAME_VESSEL = "same vessel"
ALL_SHIPS = "all ships"


def vessel_of(cruise: str | None) -> str | None:
    """The letters that start a cruise id, lowercased; None when there are none."""
    m = re.match(r"[a-z]+", (cruise or "").strip().lower())
    return m.group(0) if m else None


@dataclass
class Pool:
    keep: list[int]  # indices of the samples used
    weights: list[float]  # one per kept sample
    label: str | None  # SAME_VESSEL, ALL_SHIPS, or None when no vessel is known
    n_same_vessel: int  # past samples on the current vessel


def pool(
    cruises: list[str | None],
    current: list[bool],
    vessel: str | None,
    min_samples: int,
    vessel_weight: float = 2.0,
    current_weight: float = 3.0,
) -> Pool:
    """Choose the samples and weights for one distribution.

    `cruises` and `current` describe each sample: its cruise id and whether it is
    from the current cruise (which counts as the current vessel).
    """
    past_same = [
        not c and vessel is not None and vessel_of(k) == vessel
        for k, c in zip(cruises, current, strict=True)
    ]
    n_same = sum(past_same)
    if vessel is None:
        weights = [current_weight if c else 1.0 for c in current]
        return Pool(list(range(len(current))), weights, None, 0)
    same = [i for i, c in enumerate(current) if c or past_same[i]]
    if len(same) >= min_samples:
        weights = [current_weight if current[i] else 1.0 for i in same]
        return Pool(same, weights, SAME_VESSEL, n_same)
    weights = [
        current_weight if c else vessel_weight if s else 1.0
        for c, s in zip(current, past_same, strict=True)
    ]
    return Pool(list(range(len(current))), weights, ALL_SHIPS, n_same)
