"""Read-only Stage 3 verification.

1. Re-run the geometry unit tests from scripts/test_geometry.py.
2. Re-hash every raw file and the 439-file fire corpus; compare with Stage 1.
3. Compare the Stage 2 Parquet inventory with the snapshot taken before the
   Stage 3 run (file list, sizes, per-file SHA-256).
4. Rebuild the city-fire pairs and reconcile every count and FRP sum with the
   written fire tables (both variants).
5. Re-check the weather alignment (local dates, circular daily mean, the
   19,800 s label-vs-instant offsets) and the daily-feature invariants.
6. Recompute the lags from the written table and prove no future value leaks.

Writes results/stage3_validation.json; exits non-zero on any failure.

Run from the project root:
    python scripts/verify_stage3.py
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from pyspark.sql import Window
from pyspark.sql import functions as F

import test_geometry
from src import config, etl_common, features_common as geo, join_features as jf

CHECKS: list[dict] = []


def check(name: str, ok: bool, detail) -> None:
    CHECKS.append({"check": name, "ok": bool(ok), "detail": detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")


def sha256(path: Path) -> str:
    return jf.sha256(path)


def main() -> int:
    summary = etl_common.audit_summary()
    metrics = json.loads(config.METRICS_PATH.read_text(encoding="utf-8"))
    s3 = metrics["stage3_features"]["features"]
    s2 = metrics["stage2_etl"]

    spark = etl_common.get_spark("airtrace-stage3-verify")
    CHECKS.extend(test_geometry.run(spark))

    # ---- 1. raw files and fire corpus unchanged ---------------------------
    mismatches = [
        rel for rel, meta in summary["files"].items()
        if sha256(config.PROJECT_ROOT / rel) != meta["sha256"]
    ]
    check("raw AQI/weather hashes unchanged", not mismatches,
          f"{len(summary['files'])} files, mismatches={mismatches}")

    fire_files = sorted(p for p in config.RAW_FIRES_DIR.glob("firms_*.csv"))
    corpus = hashlib.sha256("".join(
        f"{p.name}:{sha256(p)}\n" for p in fire_files
    ).encode()).hexdigest()
    check("fire corpus hash unchanged", corpus == summary["fires"]["corpus_sha256"],
          f"{len(fire_files)} files, {corpus}")

    # ---- 2. Stage 2 Parquet inventory unchanged --------------------------
    snap = json.loads((config.RESULTS_DIR / "stage3_input_snapshot.json").read_text())
    current = jf.stage2_inventory()
    inv_ok = True
    for name in ("fires", "aqi", "weather"):
        if snap[name] != current[name]:
            inv_ok = False
    check("Stage 2 Parquet inventory unchanged (files, bytes, SHA-256)",
          inv_ok, {k: current[k]["files"] for k in current})

    fires = spark.read.parquet(config.PROCESSED_FIRES.as_posix())
    aqi = spark.read.parquet(config.PROCESSED_AQI.as_posix())
    weather_hourly = spark.read.parquet(config.PROCESSED_WEATHER.as_posix())
    check("Stage 2 row counts unchanged",
          fires.count() == s2["fires"]["rows_out"]
          and aqi.count() == s2["aqi"]["rows_out"]
          and weather_hourly.count() == s2["weather"]["rows_out"],
          {"fires": fires.count(), "aqi": aqi.count(), "weather": weather_hourly.count()})

    s2_val = json.loads((config.RESULTS_DIR / "stage2_validation.json").read_text())
    check("Stage 2 validation still all_passed", bool(s2_val["all_passed"]),
          f"{len(s2_val['checks'])} checks")

    # ---- 3. written tables: shape, keys, cities --------------------------
    base = config.PROCESSED_FEATURES
    fa = spark.read.parquet((base / "fire_city_daily_all_types").as_posix())
    fb = spark.read.parquet((base / "fire_city_daily_type0").as_posix())
    wa = spark.read.parquet((base / "city_weather_daily").as_posix())
    xa = spark.read.parquet((base / "city_daily_features_all_types").as_posix())
    xb = spark.read.parquet((base / "city_daily_features_type0").as_posix())

    grid = 6 * 2192
    tables = {"fire_city_daily_all_types": fa, "fire_city_daily_type0": fb,
              "city_weather_daily": wa, "city_daily_features_all_types": xa,
              "city_daily_features_type0": xb}
    for name, df in tables.items():
        n = df.count()
        dupes = n - df.select("City", "Date").distinct().count()
        cities = {r["City"] for r in df.select("City").distinct().collect()}
        check(f"{name}: {grid:,} rows, unique keys, six cities",
              n == grid and dupes == 0 and cities == set(config.CITIES),
              f"rows={n}, dupes={dupes}, cities={len(cities)}")

    per_city_days = {
        r["City"]: r["days"] for r in wa.groupBy("City").agg(
            F.countDistinct("Date").alias("days")).collect()
    }
    check("every city has 2,192 feature dates",
          set(per_city_days.values()) == {2192}, per_city_days)

    # ---- 4. fire reconciliation against a fresh pair build ---------------
    pairs = jf.build_pairs(fires, spark).persist()
    window = (F.col("date_ist") >= F.lit(config.FEATURE_START).cast("date")) & (
        F.col("date_ist") <= F.lit(config.FEATURE_END).cast("date"))
    pw = pairs.filter(window)
    n_pairs = pw.count()
    n_pairs_b = pw.filter(F.col("type") == config.FIRE_TYPE_VEGETATION).count()
    n_fires_window = fires.filter(
        (F.col("date_ist") >= F.lit(config.FEATURE_START).cast("date"))
        & (F.col("date_ist") <= F.lit(config.FEATURE_END).cast("date"))).count()
    check("in-window detections = Stage 2 total minus the 142 on 2021-01-01",
          n_fires_window == s2["fires"]["rows_out"] - 142,
          f"{n_fires_window:,} detections")

    sum_a = fa.agg(F.sum("fires_total_300km")).first()[0]
    sum_b = fb.agg(F.sum("fires_total_300km")).first()[0]
    check("Variant A counts reconcile with the pair table",
          int(sum_a) == n_pairs, f"{int(sum_a):,} vs {n_pairs:,}")
    check("Variant B counts reconcile with type == 0 pairs",
          int(sum_b) == n_pairs_b, f"{int(sum_b):,} vs {n_pairs_b:,}")

    up_a = fa.agg(F.sum("fires_upwind_300km")).first()[0]
    up_pairs = pw.filter(F.col("upwind") == True).count()
    check("Variant A upwind counts reconcile", int(up_a) == up_pairs,
          f"{int(up_a):,} vs {up_pairs:,}")

    frp_total_pairs = pw.agg(F.sum("frp")).first()[0]
    frp_total_tbl = fa.agg(F.sum("frp_total_300km_sum")).first()[0]
    check("Variant A total FRP reconciles",
          abs(float(frp_total_pairs) - float(frp_total_tbl)) < 1e-6,
          f"{frp_total_pairs:.2f} MW vs {frp_total_tbl:.2f} MW")

    frp_up_pairs = pw.filter(F.col("upwind") == True).agg(F.sum("frp")).first()[0]
    frp_up_tbl = fa.agg(F.sum("frp_upwind_300km_sum")).first()[0]
    check("Variant A upwind FRP reconciles",
          abs(float(frp_up_pairs) - float(frp_up_tbl)) < 1e-6,
          f"{frp_up_pairs:.2f} MW vs {frp_up_tbl:.2f} MW")

    bad_geo = pw.filter(
        (F.col("distance_km") < 0) | (F.col("bearing_deg") < 0)
        | (F.col("bearing_deg") >= 360)).count()
    near = pw.filter(F.col("distance_km") > config.RADIUS_KM).count()
    check("no negative distances, bearings in [0, 360), all pairs <= 300 km",
          bad_geo == 0 and near == 0, f"bad={bad_geo}, beyond radius={near}")

    unmatched = pw.filter(F.col("wind_from_deg").isNull()).count()
    check("every in-window pair has a wind direction", unmatched == 0,
          f"{unmatched} unmatched of {n_pairs:,}")

    # ---- 5. variant relation --------------------------------------------
    joined = fa.select("City", "Date", F.col("fires_total_300km").alias("a")).join(
        fb.select("City", "Date", F.col("fires_total_300km").alias("b")),
        on=["City", "Date"])
    violations = joined.filter(F.col("b") > F.col("a")).count()
    check("Variant B is a subset of Variant A on every city-day",
          violations == 0, f"{violations} violating city-days")

    for name, df in [("A", fa), ("B", fb)]:
        tot, up, non, unk, matched = (
            F.col("fires_total_300km"), F.col("fires_upwind_300km"),
            F.col("fires_nonupwind_300km"), F.col("fires_wind_unknown_300km"),
            F.col("fires_wind_matched_300km"))
        bad = df.filter(
            (up > matched) | (matched > tot)
            | (F.coalesce(up, F.lit(0)) + F.coalesce(non, F.lit(0)) + unk != tot)
        ).count()
        check(f"Variant {name}: upwind <= matched <= total and counts sum",
              bad == 0, f"{bad} violating city-days")

        frp_bad = df.filter(
            (F.abs(F.coalesce(F.col("frp_upwind_300km_sum"), F.lit(0.0))
                   + F.coalesce(F.col("frp_nonupwind_300km_sum"), F.lit(0.0))
                   - F.col("frp_total_300km_sum"))
             > 1e-6 * F.greatest(F.col("frp_total_300km_sum"), F.lit(1.0)))
        ).count()
        check(f"Variant {name}: upwind + non-upwind FRP = total FRP",
              frp_bad == 0, f"{frp_bad} violating city-days")

        zero_mean = df.filter(
            (F.col("fires_total_300km") == 0) & F.col("frp_mean_300km").isNotNull()
        ).count()
        check(f"Variant {name}: zero-fire days have null mean/max FRP",
              zero_mean == 0, f"{zero_mean} violating city-days")

    check("no fire table claims unknown wind inside the window",
          fa.filter(F.col("fires_wind_unknown_300km") > 0).count() == 0,
          "0 unknown-wind city-days")

    # ---- 6. weather alignment -------------------------------------------
    check("weather daily: every city-day has 24 hours and a valid direction",
          wa.filter(~F.col("weather_complete")).count() == 0,
          f"{wa.count():,} city-days")

    hourly_dupes = weather_hourly.count() - weather_hourly.select(
        "City", "time_local").distinct().count()
    check("no duplicate (City, hour) weather rows", hourly_dupes == 0,
          f"{hourly_dupes} duplicates")

    fire_shift = fires.filter(
        F.unix_timestamp("acq_ts_ist") - F.unix_timestamp("acq_ts_utc") != 19800
    ).count()
    weather_shift = weather_hourly.filter(
        F.unix_timestamp("ts_utc") - F.unix_timestamp("time_local") != -19800
    ).count()
    check("UTC/IST offsets are exactly +19,800 s (fires) and -19,800 s (weather)",
          fire_shift == 0 and weather_shift == 0,
          f"fire mismatches={fire_shift}, weather mismatches={weather_shift}")

    # Recompute three fixed city-days from the 24 hourly values in Python.
    samples = [("Delhi", "2019-11-04"), ("Amritsar", "2018-10-20"),
               ("Chandigarh", "2020-01-15")]
    rows = wa.select("City", "Date", "temperature_mean_c", "rh_mean_pct",
                     "wind_speed_mean_kmh", "precip_sum_mm",
                     "wind_dir_from_deg", "wind_dir_vector_strength")
    bad_samples = []
    for city, day in samples:
        hourly = weather_hourly.filter(
            (F.col("City") == city) & (F.col("date_local") == F.lit(day).cast("date"))
        ).select("wind_direction_10m", "wind_speed_10m", "temperature_2m",
                 "relative_humidity_2m", "precipitation").collect()
        if len(hourly) != 24:
            bad_samples.append((city, day, f"{len(hourly)} hours"))
            continue
        dirs = [r["wind_direction_10m"] for r in hourly]
        mean_dir, r_len = geo.circular_mean_deg(dirs)
        got = rows.filter(
            (F.col("City") == city) & (F.col("Date") == F.lit(day).cast("date"))
        ).first()
        expected = {
            "temperature_mean_c": sum(r["temperature_2m"] for r in hourly) / 24,
            "rh_mean_pct": sum(r["relative_humidity_2m"] for r in hourly) / 24,
            "wind_speed_mean_kmh": sum(r["wind_speed_10m"] for r in hourly) / 24,
            "precip_sum_mm": sum(r["precipitation"] for r in hourly),
        }
        mism = {k: (v, got[k]) for k, v in expected.items() if abs(v - got[k]) > 1e-6}
        if mism or geo.circular_diff_deg(mean_dir, got["wind_dir_from_deg"]) > 1e-6:
            bad_samples.append((city, day, mism, mean_dir, got["wind_dir_from_deg"]))
    check("three sample city-days match a Python recomputation of the 24 hours",
          not bad_samples, f"samples={samples}, bad={bad_samples}")

    # ---- 7. AQI join and lags -------------------------------------------
    present = xa.filter(F.col("aqi_row_present")).count()
    check("AQI rows joined once each (8,336)", present == s2["aqi"]["rows_out"],
          f"{present} joined")

    pm_missing = xa.filter(
        F.col("aqi_row_present") & F.col("pm25_ugm3").isNull()).count()
    check("PM2.5 nulls inside joined AQI rows = 413",
          pm_missing == s2["aqi"]["null_counts"]["PM2.5"], f"{pm_missing}")

    fake_pm = xa.filter(~F.col("aqi_row_present") & F.col("pm25_ugm3").isNotNull()).count()
    check("no PM2.5 value where no AQI row exists", fake_pm == 0, f"{fake_pm} rows")

    by_city = Window.partitionBy("City").orderBy("Date")
    w7 = by_city.rowsBetween(-7, -1)
    def lag_mismatches(df, stored: str, expected) -> int:
        # A window expression cannot sit inside filter(), so the expected
        # value is materialised as a column first.
        return df.withColumn("_expected", expected).filter(
            ~F.col(stored).eqNullSafe(F.col("_expected"))
        ).count()

    lag_bad = 0
    for lag in config.FIRE_LAGS:
        for col_name in ["fires_total_300km", "fires_upwind_300km",
                         "frp_total_300km_sum", "frp_upwind_300km_sum"]:
            lag_bad += lag_mismatches(
                xa, f"{col_name}_lag{lag}",
                F.lag(col_name, lag).over(by_city))
    for lag in config.PM25_LAGS:
        lag_bad += lag_mismatches(
            xa, f"pm25_ugm3_lag{lag}", F.lag("pm25_ugm3", lag).over(by_city))
    seven = F.count("pm25_ugm3").over(w7) == 7
    lag_bad += lag_mismatches(
        xa, "pm25_ugm3_roll7_mean_lag1",
        F.when(seven, F.avg("pm25_ugm3").over(w7)))
    check("every lag column equals the earlier calendar day (no future leak)",
          lag_bad == 0, f"{lag_bad} mismatching cells")

    first_days = xa.groupBy("City").agg(F.min("Date").alias("Date"))
    first = xa.join(first_days, on=["City", "Date"]).filter(
        F.col("fires_total_300km_lag1").isNotNull()
    ).count()
    check("first day of each city has null fire lags", first == 0,
          f"{first} first-days with a lag value")

    check("2015-01-01 is flagged as an incomplete fire day",
          xa.filter((F.col("Date") == F.lit("2015-01-01").cast("date"))
                    & F.col("fire_coverage_complete")).count() == 0
          and xa.filter((F.col("Date") != F.lit("2015-01-01").cast("date"))
                        & ~F.col("fire_coverage_complete")).count() == 0,
          "only 2015-01-01 flagged")

    pairs.unpersist()
    spark.stop()

    payload = {"checks": CHECKS, "all_passed": all(c["ok"] for c in CHECKS)}
    out = config.RESULTS_DIR / "stage3_validation.json"
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"\nwrote {out}")
    print("ALL STAGE 3 CHECKS PASSED" if payload["all_passed"]
          else "SOME STAGE 3 CHECKS FAILED")
    return 0 if payload["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
