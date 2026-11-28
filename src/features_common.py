"""Great-circle geometry for Stage 3, in Spark columns and pure Python.

Every function exists twice: a Column-based version used by the Spark job and a
plain-Python reference used by scripts/test_geometry.py to prove the column
expressions are right on known inputs. The two implementations are written
independently enough that a typo in one is caught by the comparison.

Conventions:
 * distance is great-circle (haversine) in km with the IUGG mean radius;
 * bearing is the initial great-circle bearing from point 1 to point 2,
  compass degrees (0 = north, 90 = east), normalised to [0, 360);
 * the circular difference is |((a - b + 180) mod 360) - 180|, so 350 and 10
  differ by 20 degrees, never 340.
"""

from __future__ import annotations

import math

from pyspark.sql import Column
from pyspark.sql import functions as F

from src import config


# ---------------------------------------------------------------- pure Python

def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = config.EARTH_RADIUS_KM
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = phi2 - phi1
    dlam = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


def initial_bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dlam = math.radians(lon2 - lon1)
    y = math.sin(dlam) * math.cos(phi2)
    x = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(dlam)
    return math.degrees(math.atan2(y, x)) % 360.0


def circular_diff_deg(a: float, b: float) -> float:
    return abs((a - b + 180.0) % 360.0 - 180.0)


def circular_mean_deg(directions: list[float]) -> tuple[float, float]:
    """Return (mean direction in compass degrees, mean vector length R)."""
    if not directions:
        raise ValueError("circular_mean_deg needs at least one direction")
    east = sum(math.sin(math.radians(d)) for d in directions) / len(directions)
    north = sum(math.cos(math.radians(d)) for d in directions) / len(directions)
    return math.degrees(math.atan2(east, north)) % 360.0, math.hypot(east, north)


# ------------------------------------------------------------------- Spark

def haversine_km_col(lat1: Column, lon1: Column, lat2: Column, lon2: Column) -> Column:
    dphi = F.radians(lat2 - lat1)
    dlam = F.radians(lon2 - lon1)
    a = (
        F.sin(dphi / 2) ** 2
        + F.cos(F.radians(lat1)) * F.cos(F.radians(lat2)) * F.sin(dlam / 2) ** 2
    )
    return 2 * F.lit(config.EARTH_RADIUS_KM) * F.asin(F.sqrt(a))


def initial_bearing_deg_col(
    lat1: Column, lon1: Column, lat2: Column, lon2: Column
) -> Column:
    dlam = F.radians(lon2 - lon1)
    y = F.sin(dlam) * F.cos(F.radians(lat2))
    x = (
        F.cos(F.radians(lat1)) * F.sin(F.radians(lat2))
        - F.sin(F.radians(lat1)) * F.cos(F.radians(lat2)) * F.cos(dlam)
    )
    return F.pmod(F.degrees(F.atan2(y, x)), F.lit(360.0))


def circular_diff_deg_col(a: Column, b: Column) -> Column:
    return F.abs(F.pmod(a - b + 180.0, 360.0) - 180.0)


def is_upwind_col(
    bearing: Column, wind_from: Column, half_angle: float | None = None
) -> Column:
    """True/False, or null when the wind direction is unknown (never 0)."""
    limit = config.UPWIND_HALF_ANGLE_DEG if half_angle is None else half_angle
    return circular_diff_deg_col(bearing, wind_from) <= F.lit(limit)
