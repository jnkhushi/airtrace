"""Unit tests for the Stage 3 geometry (Checkpoint 2).

Every case is a fixed, hand-checkable coordinate pair or angle - no random or
synthetic observations. The Spark column expressions are evaluated on the same
inputs and compared with the pure-Python reference in src/features_common.py.

Writes results/stage3_geometry_tests.json and exits non-zero if any test fails.

Run from the project root:
    python scripts/test_geometry.py
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pyspark.sql import functions as F

from src import config, etl_common, features_common as geo

CHECKS: list[dict] = []


def check(name: str, ok: bool, detail) -> None:
    CHECKS.append({"check": name, "ok": bool(ok), "detail": detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")


def run(spark) -> list[dict]:
    # ---- reference implementation constants ------------------------------
    one_deg = geo.haversine_km(0.0, 0.0, 0.0, 1.0)
    expected_one_deg = 2 * math.pi * config.EARTH_RADIUS_KM / 360.0
    check(
        "haversine 1 degree of longitude on the equator",
        abs(one_deg - expected_one_deg) < 1e-9,
        f"{one_deg:.8f} km (expected {expected_one_deg:.8f} = 2*pi*R/360)",
    )

    delhi = config.CITIES["Delhi"]
    amritsar = config.CITIES["Amritsar"]
    ref_km = geo.haversine_km(delhi[0], delhi[1], amritsar[0], amritsar[1])
    ref_rev = geo.haversine_km(amritsar[0], amritsar[1], delhi[0], delhi[1])
    check(
        "haversine is symmetric (Delhi <-> Amritsar)",
        abs(ref_km - ref_rev) < 1e-9,
        f"{ref_km:.6f} km",
    )

    # ---- Spark expressions vs the reference ------------------------------
    points = spark.createDataFrame(
        [
            ("equator_1deg", 0.0, 0.0, 0.0, 1.0),
            ("delhi_amritsar", delhi[0], delhi[1], amritsar[0], amritsar[1]),
            ("delhi_gurugram", delhi[0], delhi[1], *config.CITIES["Gurugram"]),
            ("delhi_jaipur", delhi[0], delhi[1], *config.CITIES["Jaipur"]),
        ],
        ["pair", "lat1", "lon1", "lat2", "lon2"],
    ).select(
        "pair", "lat1", "lon1", "lat2", "lon2",
        geo.haversine_km_col(
            F.col("lat1"), F.col("lon1"), F.col("lat2"), F.col("lon2")
        ).alias("spark_km"),
        geo.initial_bearing_deg_col(
            F.col("lat1"), F.col("lon1"), F.col("lat2"), F.col("lon2")
        ).alias("spark_bearing"),
    )

    mismatches = []
    for row in points.collect():
        ref = geo.haversine_km(row.lat1, row.lon1, row.lat2, row.lon2)
        if abs(ref - row.spark_km) > 1e-6:
            mismatches.append((row.pair, ref, row.spark_km))
    check(
        "Spark haversine matches the Python reference (4 city pairs)",
        not mismatches,
        f"max |diff| within 1e-6 km; mismatches={mismatches}",
    )

    bearing_mismatches = []
    for row in points.collect():
        ref = geo.initial_bearing_deg(row.lat1, row.lon1, row.lat2, row.lon2)
        if abs(ref - row.spark_bearing) > 1e-9:
            bearing_mismatches.append((row.pair, ref, row.spark_bearing))
    check(
        "Spark bearing matches the Python reference (4 city pairs)",
        not bearing_mismatches,
        f"mismatches={bearing_mismatches}",
    )

    # ---- cardinal bearings from (0, 0) -----------------------------------
    cardinal = spark.createDataFrame(
        [("north", 0.0, 0.0, 1.0, 0.0), ("east", 0.0, 0.0, 0.0, 1.0),
         ("south", 0.0, 0.0, -1.0, 0.0), ("west", 0.0, 0.0, 0.0, -1.0),
         ("dateline_east", 0.0, 179.5, 0.0, -179.5)],
        ["case", "lat1", "lon1", "lat2", "lon2"],
    ).select(
        "case",
        geo.initial_bearing_deg_col(
            F.col("lat1"), F.col("lon1"), F.col("lat2"), F.col("lon2")
        ).alias("bearing"),
    )
    got = {r["case"]: round(r["bearing"], 6) for r in cardinal.collect()}
    check(
        "cardinal bearings (N=0, E=90, S=180, W=270)",
        got == {"north": 0.0, "east": 90.0, "south": 180.0, "west": 270.0,
                "dateline_east": 90.0},
        got,
    )

    # ---- circular difference and the upwind boundary ---------------------
    diffs = spark.createDataFrame(
        [(350.0, 10.0), (10.0, 350.0), (0.0, 180.0), (359.0, 1.0),
         (0.0, 45.0), (0.0, 45.0001), (315.0, 0.0), (200.0, 0.0)],
        ["bearing", "wind_from"],
    ).select(
        "bearing", "wind_from",
        geo.circular_diff_deg_col(F.col("bearing"), F.col("wind_from")).alias("diff"),
        geo.is_upwind_col(F.col("bearing"), F.col("wind_from")).alias("upwind"),
    )
    rows = {(r.bearing, r.wind_from): (round(r["diff"], 4), r.upwind) for r in diffs.collect()}
    expected_diff = {(350.0, 10.0): 20.0, (10.0, 350.0): 20.0, (0.0, 180.0): 180.0,
                     (359.0, 1.0): 2.0, (0.0, 45.0): 45.0, (0.0, 45.0001): 45.0001,
                     (315.0, 0.0): 45.0, (200.0, 0.0): 160.0}
    check(
        "circular difference uses the short arc (350/10 = 20, not 340)",
        all(rows[k][0] == v for k, v in expected_diff.items()),
        {f"{k[0]}/{k[1]}": rows[k][0] for k in expected_diff},
    )
    expected_upwind = {(350.0, 10.0): True, (10.0, 350.0): True, (0.0, 180.0): False,
                       (359.0, 1.0): True, (0.0, 45.0): True, (0.0, 45.0001): False,
                       (315.0, 0.0): True, (200.0, 0.0): False}
    check(
        "upwind flag matches at and around the 45 degree boundary",
        all(rows[k][1] == v for k, v in expected_upwind.items()),
        {f"{k[0]}/{k[1]}": rows[k][1] for k in expected_upwind},
    )

    # ---- null wind stays null, never False -------------------------------
    null_case = spark.createDataFrame(
        [(90.0, None)], "bearing double, wind_from double"
    ).select(
        geo.is_upwind_col(F.col("bearing"), F.col("wind_from")).alias("upwind")
    ).first()
    check(
        "unknown wind direction -> null upwind flag",
        null_case["upwind"] is None,
        null_case["upwind"],
    )

    # ---- 300 km radius boundary -----------------------------------------
    km_per_deg = math.pi * config.EARTH_RADIUS_KM / 180.0
    lat_at_300 = 300.0 / km_per_deg  # along the meridian from (0, 0)
    boundary = spark.createDataFrame(
        [("exactly_300", 0.0, 0.0, lat_at_300, 0.0),
         ("outside_300", 0.0, 0.0, lat_at_300 + 1e-4, 0.0)],
        ["case", "lat1", "lon1", "lat2", "lon2"],
    ).select(
        "case",
        geo.haversine_km_col(
            F.col("lat1"), F.col("lon1"), F.col("lat2"), F.col("lon2")
        ).alias("km"),
    )
    boundary_rows = {r["case"]: r["km"] for r in boundary.collect()}
    check(
        "300 km boundary is inclusive within 1e-3 km",
        abs(boundary_rows["exactly_300"] - 300.0) < 1e-3
        and boundary_rows["exactly_300"] <= config.RADIUS_KM
        and boundary_rows["outside_300"] > config.RADIUS_KM,
        {k: round(v, 9) for k, v in boundary_rows.items()},
    )

    # ---- circular mean (D9) ---------------------------------------------
    mean_350_10, r_350_10 = geo.circular_mean_deg([350.0, 10.0])
    mean_all, r_all = geo.circular_mean_deg([0.0, 90.0, 180.0, 270.0])
    check(
        "circular mean of 350 and 10 is 0 with R=cos(10 deg)",
        geo.circular_diff_deg(mean_350_10, 0.0) < 1e-9
        and abs(r_350_10 - math.cos(math.radians(10))) < 1e-12,
        f"mean={mean_350_10:.9f} (=0 within 1e-9), R={r_350_10:.9f}",
    )
    check(
        "circular mean of four cardinals has R=0 (direction undefined)",
        abs(r_all) < 1e-12,
        f"mean={mean_all:.6f}, R={r_all:.3e}",
    )

    return CHECKS


def main() -> int:
    spark = etl_common.get_spark("airtrace-stage3-geometry-tests")
    checks = run(spark)
    spark.stop()
    payload = {"checks": checks, "all_passed": all(c["ok"] for c in checks)}
    out = config.RESULTS_DIR / "stage3_geometry_tests.json"
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"\nwrote {out}")
    print("ALL GEOMETRY TESTS PASSED" if payload["all_passed"] else "GEOMETRY TESTS FAILED")
    return 0 if payload["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
