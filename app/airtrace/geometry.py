"""Great-circle helpers used only for dashboard visuals and checks.

The production geometry lives in ``src/features_common.py`` and the Stage 3
tables are the source of truth. These functions let the Upwind Explorer draw
the 300 km disk, the +/-45 degree cone and a wind arrow without importing
PySpark into the web process.
"""

from __future__ import annotations

import math

import numpy as np

from app.airtrace import settings as S

_COMPASS_16 = (
    "N",
    "NNE",
    "NE",
    "ENE",
    "E",
    "ESE",
    "SE",
    "SSE",
    "S",
    "SSW",
    "SW",
    "WSW",
    "W",
    "WNW",
    "NW",
    "NNW",
)


def haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance in km; accepts scalars or numpy arrays."""
    lat1 = np.radians(np.asarray(lat1, dtype=float))
    lat2 = np.radians(np.asarray(lat2, dtype=float))
    dphi = lat2 - lat1
    dlam = np.radians(np.asarray(lon2, dtype=float) - np.asarray(lon1, dtype=float))
    a = np.sin(dphi / 2.0) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlam / 2.0) ** 2
    a = np.clip(a, 0.0, 1.0)
    out = 2.0 * S.EARTH_RADIUS_KM * np.arcsin(np.sqrt(a))
    return float(out) if np.ndim(out) == 0 else out


def initial_bearing_deg(lat1, lon1, lat2, lon2):
    """Initial compass bearing from point 1 to point 2, in [0, 360)."""
    phi1 = np.radians(np.asarray(lat1, dtype=float))
    phi2 = np.radians(np.asarray(lat2, dtype=float))
    dlam = np.radians(np.asarray(lon2, dtype=float) - np.asarray(lon1, dtype=float))
    y = np.sin(dlam) * np.cos(phi2)
    x = np.cos(phi1) * np.sin(phi2) - np.sin(phi1) * np.cos(phi2) * np.cos(dlam)
    out = np.degrees(np.arctan2(y, x)) % 360.0
    return float(out) if np.ndim(out) == 0 else out


def circular_diff_deg(a, b):
    """Shortest angular difference, in [0, 180] degrees."""
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    out = np.abs((a - b + 180.0) % 360.0 - 180.0)
    return float(out) if np.ndim(out) == 0 else out


def destination_point(lat: float, lon: float, bearing_deg: float, distance_km: float) -> tuple[float, float]:
    """Point reached from (lat, lon) along a great circle."""
    phi1 = math.radians(lat)
    lam1 = math.radians(lon)
    theta = math.radians(bearing_deg)
    delta = distance_km / S.EARTH_RADIUS_KM
    phi2 = math.asin(
        math.sin(phi1) * math.cos(delta)
        + math.cos(phi1) * math.sin(delta) * math.cos(theta)
    )
    lam2 = lam1 + math.atan2(
        math.sin(theta) * math.sin(delta) * math.cos(phi1),
        math.cos(delta) - math.sin(phi1) * math.sin(phi2),
    )
    return math.degrees(phi2), (math.degrees(lam2) + 540.0) % 360.0 - 180.0


def compass_label(bearing_deg: float) -> str:
    if bearing_deg is None or np.isnan(bearing_deg):
        return "unknown"
    index = int((float(bearing_deg) % 360.0) / 22.5 + 0.5) % 16
    return _COMPASS_16[index]


def opposite_bearing(bearing_deg: float) -> float:
    return (float(bearing_deg) + 180.0) % 360.0


def cone_polygon(
    lat: float,
    lon: float,
    wind_from_deg: float,
    *,
    radius_km: float = S.RADIUS_KM,
    half_angle_deg: float = S.UPWIND_HALF_ANGLE_DEG,
    steps: int = 24,
) -> tuple[list[float], list[float]]:
    """Closed lon/lat polygon from the city out along the upwind cone."""
    lons = [lon]
    lats = [lat]
    for step in range(steps + 1):
        bearing = wind_from_deg - half_angle_deg + (2.0 * half_angle_deg) * step / steps
        plat, plon = destination_point(lat, lon, bearing, radius_km)
        lats.append(plat)
        lons.append(plon)
    lons.append(lon)
    lats.append(lat)
    return lons, lats