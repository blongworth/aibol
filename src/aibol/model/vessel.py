"""Which ship a cruise was on: the letters that start its id (ar104 -> ar).

Shown in the model summary only; history is weighted by age, not vessel.
"""

from __future__ import annotations

import re


def vessel_of(cruise: str | None) -> str | None:
    """The letters that start a cruise id, lowercased; None when there are none."""
    m = re.match(r"[a-z]+", (cruise or "").strip().lower())
    return m.group(0) if m else None
