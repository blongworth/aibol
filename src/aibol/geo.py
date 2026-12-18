"""Great-circle distance. Adapted from taffrail's eta.py."""

from __future__ import annotations

import math

EARTH_RADIUS_NM = 3440.065


def distance_nm(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle (haversine) distance in nautical miles."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dlat = p2 - p1
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_NM * math.asin(math.sqrt(min(1.0, a)))


def along(lat1: float, lon1: float, lat2: float, lon2: float, nm: float) -> tuple[float, float]:
    """The point `nm` nautical miles from the first point toward the second, on the
    great circle between them. At or past the second point, the second point."""
    total = distance_nm(lat1, lon1, lat2, lon2)
    if total <= 0 or nm >= total:
        return lat2, lon2
    if nm <= 0:
        return lat1, lon1
    d = total / EARTH_RADIUS_NM  # angular distance
    f = nm / total
    p1, l1, p2, l2 = map(math.radians, (lat1, lon1, lat2, lon2))
    a = math.sin((1 - f) * d) / math.sin(d)
    b = math.sin(f * d) / math.sin(d)
    x = a * math.cos(p1) * math.cos(l1) + b * math.cos(p2) * math.cos(l2)
    y = a * math.cos(p1) * math.sin(l1) + b * math.cos(p2) * math.sin(l2)
    z = a * math.sin(p1) + b * math.sin(p2)
    return math.degrees(math.atan2(z, math.hypot(x, y))), math.degrees(math.atan2(y, x))
