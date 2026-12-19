"""Recency weighting: past cruises count less the older they are.

A past cruise's transit legs and tows are weighted 0.5 ** (age / half-life), where
age is the time from the cruise's start to the prediction time (never negative).
"""

from __future__ import annotations

from datetime import datetime

from aibol.events.visits import CruiseLog

YEAR_S = 365.25 * 86400


def cruise_start(log: CruiseLog) -> datetime | None:
    """The earliest activity start or station arrival; None when the log has neither."""
    times = [a.start for a in log.activities if a.start is not None]
    times += [v.arrival for v in log.visits if v.arrival is not None]
    return min(times) if times else None


def cruise_starts(history: dict[str, CruiseLog]) -> dict[str, datetime]:
    """Start time of each past cruise that has one."""
    starts = {c: cruise_start(lg) for c, lg in history.items()}
    return {c: t for c, t in starts.items() if t is not None}


def recency_weights(
    starts: dict[str, datetime], now: datetime, half_life_y: float
) -> dict[str, float]:
    """Weight of each past cruise at `now`: 1 at age 0, halving every `half_life_y` years."""
    return {
        c: 0.5 ** (max((now - t).total_seconds(), 0.0) / YEAR_S / half_life_y)
        for c, t in starts.items()
    }


def effective_n(weights: list[float]) -> float:
    """Kish effective sample size, (sum w)^2 / sum w^2; 0 for no weights."""
    s2 = sum(w * w for w in weights)
    return sum(weights) ** 2 / s2 if s2 > 0 else 0.0
