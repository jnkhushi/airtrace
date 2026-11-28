"""Stage 3 - upwind fire features, weather alignment and city-day features.

Inputs (read-only):
  data/processed/fires/    1,246,402 N/H detections, all `type` values
  data/processed/weather/  315,648 hourly rows, 6 cities x 2,192 days x 24 h
  data/processed/aqi/      8,336 city-day rows (PM2.5, PM10, NO2, AQI)

Outputs (new, never overwriting anything from Stage 2):
  data/processed/features/fire_city_daily_all_types/
  data/processed/features/fire_city_daily_type0/
  data/processed/features/city_weather_daily/
  data/processed/features/city_daily_features_all_types/
  data/processed/features/city_daily_features_type0/

Method (DECISIONS D8/D9/D30, and the Stage 3 entry recorded as D32/D33):
 * two variants: A = every retained detection, B = `type == 0` only. Both use
   identical geometry and aggregation; B is provisional, not proven correct.
 * per-city bounding box (conservative padding), then exact haversine <= 300 km;
 * initial great-circle bearing city -> fire, compass degrees in [0, 360);
 * each detection is matched to the city weather hour that CONTAINS it:
   `date_ist = date_local` and `hour(acq_ts_ist) = hour(time_local)`. Both are
   wall-clock labels evaluated inside Spark under the UTC session (D30); no
   timestamp is collected into Python.
 * upwind when the circular difference between bearing and the hour's
   wind-from direction is <= 45 degrees (pmod, not subtraction);
 * unknown wind stays null: never silently "not upwind";
 * daily weather uses the D9 vector mean for direction (R recorded) and
   arithmetic mean/sum for the other variables;
 * the feature grid is every city x every date 2015-01-01..2020-12-31, so a
   fire count of 0 is a true zero from a complete archive, not missing data;
 * IST 2021-01-01 (142 detections, no weather row) is outside the window and
   is reported as excluded.

Run from the project root:
    python src/join_features.py [--replace]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pyspark.sql import DataFrame, Window
from pyspark.sql import functions as F

from src import config, etl_common, features_common as geo

KM_PER_DEG_LAT_LOWER_BOUND = 110.0  # 1 deg of latitude is always >= 110.57 km


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def stage2_inventory() -> dict:
    """File-level fingerprint of the three Stage 2 tables (integrity baseline)."""
    inventory = {}
    for name, path in [
        ("fires", config.PROCESSED_FIRES),
        ("aqi", config.PROCESSED_AQI),
        ("weather", config.PROCESSED_WEATHER),
    ]:
        files = sorted(p for p in Path(path).rglob("*") if p.is_file())
        inventory[name] = {
            "files": len(files),
            "bytes": sum(p.stat().st_size for p in files),
            "sha256": {
                p.relative_to(path).as_posix(): sha256(p) for p in files
            },
        }
    return inventory


def city_frame(spark) -> DataFrame:
    """Six cities with a conservative degree padding for the 300 km disk."""
    rows = []
    for city, (lat, lon) in config.CITIES.items():
        pad_lat = config.RADIUS_KM / KM_PER_DEG_LAT_LOWER_BOUND
        max_abs_lat = min(89.0, abs(lat) + pad_lat)
        pad_lon = config.RADIUS_KM / (
            111.320 * math.cos(math.radians(max_abs_lat))
        )
        rows.append((city, float(lat), float(lon), pad_lat, pad_lon))
    return spark.createDataFrame(
        rows, ["City", "clat", "clon", "pad_lat", "pad_lon"]
    )


def build_pairs(fires: DataFrame, spark) -> DataFrame:
    """Every (city, detection) pair within RADIUS_KM, with geometry and wind."""
    weather = (
        spark.read.parquet(config.PROCESSED_WEATHER.as_posix())
        .select(
            F.col("City").alias("w_City"),
            F.col("date_local"),
            F.hour("time_local").alias("hour_local"),
            F.col("wind_direction_10m").alias("wind_from_deg"),
            F.col("wind_speed_10m"),
        )
    )

    cities = F.broadcast(city_frame(spark))
    candidates = fires.select(
        "latitude", "longitude", "frp", "type", "date_ist",
        F.hour("acq_ts_ist").alias("hour_ist"),
    ).crossJoin(cities).filter(
        (F.abs(F.col("latitude") - F.col("clat")) <= F.col("pad_lat"))
        & (F.abs(F.col("longitude") - F.col("clon")) <= F.col("pad_lon"))
    )

    pairs = (
        candidates.withColumn(
            "distance_km",
            geo.haversine_km_col(
                F.col("clat"), F.col("clon"), F.col("latitude"), F.col("longitude")
            ),
        )
        .withColumn(
            "bearing_deg",
            geo.initial_bearing_deg_col(
                F.col("clat"), F.col("clon"), F.col("latitude"), F.col("longitude")
            ),
        )
        .filter(F.col("distance_km") <= F.lit(config.RADIUS_KM))
    )

    pairs = pairs.join(
        F.broadcast(weather),
        (pairs.City == weather.w_City)
        & (pairs.date_ist == weather.date_local)
        & (pairs.hour_ist == weather.hour_local),
        "left",
    ).drop("w_City", "date_local", "hour_local")

    return pairs.withColumn(
        "upwind", geo.is_upwind_col(F.col("bearing_deg"), F.col("wind_from_deg"))
    ).withColumn(
        "frp_over_distance",
        F.col("frp") / F.greatest(F.col("distance_km"), F.lit(1.0)),
    )


def fire_daily(pairs: DataFrame) -> DataFrame:
    """Aggregate pairs to (City, date_ist). Counts are pairs, i.e. detections."""
    agg = pairs.groupBy("City", F.col("date_ist").alias("Date")).agg(
        F.count("*").alias("fires_total_300km"),
        F.count("wind_from_deg").alias("fires_wind_matched_300km"),
        F.sum(F.when(F.col("upwind") == True, 1).otherwise(0)).alias("_n_up"),
        F.sum(F.when(F.col("upwind") == False, 1).otherwise(0)).alias("_n_nonup"),
        F.sum("frp").alias("frp_total_300km_sum"),
        F.sum(F.when(F.col("upwind") == True, F.col("frp"))).alias("_frp_up"),
        F.sum(F.when(F.col("upwind") == False, F.col("frp"))).alias("_frp_nonup"),
        F.sum(
            F.when(F.col("upwind") == True, F.col("frp_over_distance"))
        ).alias("_frp_up_w"),
        F.avg("frp").alias("frp_mean_300km"),
        F.max("frp").alias("frp_max_300km"),
    )

    # Zero fires is a true zero (complete archive). Fires present but no wind
    # match -> upwind/non-upwind are unknown (null), never 0.
    total = F.col("fires_total_300km")
    matched = F.col("fires_wind_matched_300km")
    zero = total == 0
    unknown_case = (total > 0) & (matched == 0)

    return (
        agg.withColumn(
            "fires_wind_unknown_300km", total - matched
        )
        .withColumn(
            "fires_upwind_300km",
            F.when(zero, F.lit(0).cast("long")).when(unknown_case, F.lit(None).cast("long"))
            .otherwise(F.col("_n_up").cast("long")),
        )
        .withColumn(
            "fires_nonupwind_300km",
            F.when(zero, F.lit(0).cast("long")).when(unknown_case, F.lit(None).cast("long"))
            .otherwise(F.col("_n_nonup").cast("long")),
        )
        .withColumn(
            "frp_upwind_300km_sum",
            F.when(zero, F.lit(0.0)).when(unknown_case, F.lit(None).cast("double"))
            .otherwise(F.coalesce(F.col("_frp_up"), F.lit(0.0))),
        )
        .withColumn(
            "frp_nonupwind_300km_sum",
            F.when(zero, F.lit(0.0)).when(unknown_case, F.lit(None).cast("double"))
            .otherwise(F.coalesce(F.col("_frp_nonup"), F.lit(0.0))),
        )
        .withColumn(
            "frp_upwind_weighted_300km",
            F.when(zero, F.lit(0.0)).when(unknown_case, F.lit(None).cast("double"))
            .otherwise(F.coalesce(F.col("_frp_up_w"), F.lit(0.0))),
        )
        .drop("_n_up", "_n_nonup", "_frp_up", "_frp_nonup", "_frp_up_w")
        .withColumn("fire_coverage_complete", F.col("Date") != F.lit(config.FEATURE_START).cast("date"))
    )


def weather_daily(spark) -> DataFrame:
    hourly = spark.read.parquet(config.PROCESSED_WEATHER.as_posix())
    rad = F.radians("wind_direction_10m")
    agg = hourly.groupBy("City", F.col("date_local").alias("Date")).agg(
        F.count("*").alias("weather_hours_present"),
        F.count("wind_direction_10m").alias("wind_dir_valid_hours"),
        F.avg("temperature_2m").alias("temperature_mean_c"),
        F.avg("relative_humidity_2m").alias("rh_mean_pct"),
        F.avg("wind_speed_10m").alias("wind_speed_mean_kmh"),
        F.sum("precipitation").alias("precip_sum_mm"),
        F.avg(F.sin(rad)).alias("_east"),
        F.avg(F.cos(rad)).alias("_north"),
    )
    return (
        agg.withColumn(
            "wind_dir_from_deg",
            F.pmod(F.degrees(F.atan2(F.col("_east"), F.col("_north"))), F.lit(360.0)),
        )
        .withColumn(
            "wind_dir_vector_strength",
            F.sqrt(F.col("_east") ** 2 + F.col("_north") ** 2),
        )
        .drop("_east", "_north")
        .withColumn(
            "weather_complete",
            (F.col("weather_hours_present") == 24) & (F.col("wind_dir_valid_hours") == 24),
        )
    )


def date_grid(spark) -> DataFrame:
    dates = spark.sql(
        f"SELECT explode(sequence(to_date('{config.FEATURE_START}'), "
        f"to_date('{config.FEATURE_END}'), interval 1 day)) AS Date"
    )
    cities = spark.createDataFrame(
        [(c,) for c in config.CITIES], ["City"]
    )
    return cities.crossJoin(dates).select(
        "City", "Date", F.year("Date").alias("year"), F.month("Date").alias("month")
    )


def aqi_daily(spark) -> DataFrame:
    return spark.read.parquet(config.PROCESSED_AQI.as_posix()).select(
        "City", "Date",
        F.col("`PM2.5`").alias("pm25_ugm3"),
        F.col("`PM10`").alias("pm10_ugm3"),
        F.col("NO2").alias("no2_ugm3"),
        F.col("AQI").alias("aqi"),
        F.col("AQI_Bucket").alias("aqi_bucket"),
        F.lit(True).alias("aqi_row_present"),
    )


def lag_features(df: DataFrame) -> DataFrame:
    """Lags over the complete grid: no future dates, nulls never become 0."""
    by_city = Window.partitionBy("City").orderBy("Date")
    w7 = by_city.rowsBetween(-7, -1)

    for lag in config.FIRE_LAGS:
        for col_name in [
            "fires_total_300km",
            "fires_upwind_300km",
            "frp_total_300km_sum",
            "frp_upwind_300km_sum",
        ]:
            df = df.withColumn(f"{col_name}_lag{lag}", F.lag(col_name, lag).over(by_city))
    for lag in config.PM25_LAGS:
        df = df.withColumn(f"pm25_ugm3_lag{lag}", F.lag("pm25_ugm3", lag).over(by_city))

    # Strict 7-day trailing mean: only when all seven previous days exist.
    seven_present = F.count("pm25_ugm3").over(w7) == 7
    return df.withColumn(
        "pm25_ugm3_roll7_mean_lag1",
        F.when(seven_present, F.avg("pm25_ugm3").over(w7)),
    )


def fire_daily_filled(grid: DataFrame, daily: DataFrame) -> DataFrame:
    joined = grid.join(daily, on=["City", "Date"], how="left")
    total = F.coalesce(F.col("fires_total_300km"), F.lit(0)).cast("long")
    matched = F.coalesce(F.col("fires_wind_matched_300km"), F.lit(0)).cast("long")
    return (
        joined.withColumn("fires_total_300km", total)
        .withColumn("fires_wind_matched_300km", matched)
        .withColumn(
            "fires_wind_unknown_300km",
            F.coalesce(
                F.col("fires_wind_unknown_300km"),
                F.lit(0).cast("long"),
            ),
        )
        .withColumn(
            "fires_upwind_300km",
            F.when(F.col("fires_total_300km") == 0, F.lit(0).cast("long")).otherwise(
                F.col("fires_upwind_300km")
            ),
        )
        .withColumn(
            "fires_nonupwind_300km",
            F.when(F.col("fires_total_300km") == 0, F.lit(0).cast("long")).otherwise(
                F.col("fires_nonupwind_300km")
            ),
        )
        .withColumn(
            "frp_total_300km_sum",
            F.coalesce(F.col("frp_total_300km_sum"), F.lit(0.0)),
        )
        .withColumn(
            "frp_upwind_300km_sum",
            F.when(F.col("fires_total_300km") == 0, F.lit(0.0)).otherwise(
                F.col("frp_upwind_300km_sum")
            ),
        )
        .withColumn(
            "frp_nonupwind_300km_sum",
            F.when(F.col("fires_total_300km") == 0, F.lit(0.0)).otherwise(
                F.col("frp_nonupwind_300km_sum")
            ),
        )
        .withColumn(
            "frp_upwind_weighted_300km",
            F.when(F.col("fires_total_300km") == 0, F.lit(0.0)).otherwise(
                F.col("frp_upwind_weighted_300km")
            ),
        )
    )


def write_table(df: DataFrame, name: str, expected_rows: int, replace: bool) -> dict:
    target = config.PROCESSED_FEATURES / name
    # coalesce: 13k rows -> one Parquet file per year/month partition (73).
    written = etl_common.write_partitioned(
        df.coalesce(1), target, replace=replace, partitions=("year", "month")
    )
    read_back = df.sparkSession.read.parquet(target.as_posix())
    n = read_back.count()
    if n != expected_rows:
        raise SystemExit(f"{name}: read-back {n} != written {expected_rows}")
    return written


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replace", action="store_true",
                        help="keep the current feature output as a timestamped backup")
    args = parser.parse_args()

    metrics = json.loads(config.METRICS_PATH.read_text(encoding="utf-8"))["stage2_etl"]
    spark = etl_common.get_spark("airtrace-stage3-join-features")

    # Integrity baseline before any Stage 3 write.
    snapshot = stage2_inventory()
    snap_path = config.RESULTS_DIR / "stage3_input_snapshot.json"
    snap_path.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
    print(f"Stage 2 inventory snapshot: {snap_path}")

    fires = spark.read.parquet(config.PROCESSED_FIRES.as_posix())
    n_fires = fires.count()
    if n_fires != metrics["fires"]["rows_out"]:
        raise SystemExit(f"fire rows {n_fires} != Stage 2 {metrics['fires']['rows_out']}")
    print(f"fires: {n_fires:,} rows; types {dict((r['type'], r['count']) for r in fires.groupBy('type').count().collect())}")

    pairs = build_pairs(fires, spark).persist()
    n_all = pairs.count()
    n_b = pairs.filter(F.col("type") == config.FIRE_TYPE_VEGETATION).count()
    bad_geo = pairs.filter(
        (F.col("distance_km") < 0)
        | (F.col("bearing_deg") < 0)
        | (F.col("bearing_deg") >= 360)
        | F.col("distance_km").isNull()
        | F.col("bearing_deg").isNull()
    ).count()
    if bad_geo:
        raise SystemExit(f"{bad_geo} pairs have an invalid distance or bearing")
    print(f"city-fire pairs within {config.RADIUS_KM} km: all={n_all:,} type0={n_b:,} "
          f"(invalid geometry: 0)")

    in_window = (F.col("Date") >= F.lit(config.FEATURE_START).cast("date")) & (
        F.col("Date") <= F.lit(config.FEATURE_END).cast("date")
    )
    daily_all = fire_daily(pairs)
    daily_b = fire_daily(pairs.filter(F.col("type") == config.FIRE_TYPE_VEGETATION))
    n_excluded_all = int(
        daily_all.filter(~in_window).agg(F.sum("fires_total_300km")).first()[0] or 0
    )
    n_excluded_b = int(
        daily_b.filter(~in_window).agg(F.sum("fires_total_300km")).first()[0] or 0
    )
    print(f"pairs outside {config.FEATURE_START}..{config.FEATURE_END}: "
          f"all={n_excluded_all} type0={n_excluded_b}")
    daily_all = daily_all.filter(in_window)
    daily_b = daily_b.filter(in_window)

    w_daily = weather_daily(spark)
    bad_weather = w_daily.filter(~F.col("weather_complete")).count()
    if bad_weather:
        raise SystemExit(f"{bad_weather} city-days have incomplete weather")

    grid = date_grid(spark)
    n_grid = grid.count()
    expected_grid = 6 * 2192
    if n_grid != expected_grid:
        raise SystemExit(f"grid {n_grid} != {expected_grid}")

    aqi = aqi_daily(spark)
    base = (
        grid.join(w_daily, on=["City", "Date"], how="left")
        .join(aqi, on=["City", "Date"], how="left")
        .withColumn("aqi_row_present", F.coalesce(F.col("aqi_row_present"), F.lit(False)))
    )

    outputs = {}
    features_by_variant = {}
    outputs["city_weather_daily"] = w_daily.withColumn(
        "year", F.year("Date")
    ).withColumn("month", F.month("Date"))
    for label, daily in [("all_types", daily_all), ("type0", daily_b)]:
        fire_tbl = fire_daily_filled(grid, daily).withColumn("variant", F.lit(label))
        outputs[f"fire_city_daily_{label}"] = fire_tbl

        feats = (
            base.join(
                fire_tbl.drop("year", "month", "variant"),
                on=["City", "Date"],
                how="left",
            )
            .withColumn("variant", F.lit(label))
        )
        # left join above can only duplicate if fire_tbl had duplicate keys;
        # that is asserted below before writing.
        feats = lag_features(feats)
        features_by_variant[label] = feats

    fire_cols = [
        "fires_total_300km", "fires_upwind_300km", "fires_nonupwind_300km",
        "fires_wind_unknown_300km", "fires_wind_matched_300km",
        "frp_total_300km_sum", "frp_upwind_300km_sum",
        "frp_nonupwind_300km_sum", "frp_upwind_weighted_300km",
        "frp_mean_300km", "frp_max_300km", "fire_coverage_complete",
    ]
    weather_cols = [
        "weather_hours_present", "weather_complete", "wind_speed_mean_kmh",
        "wind_dir_from_deg", "wind_dir_vector_strength", "wind_dir_valid_hours",
        "temperature_mean_c", "rh_mean_pct", "precip_sum_mm",
    ]
    aqi_cols = ["pm25_ugm3", "pm10_ugm3", "no2_ugm3", "aqi", "aqi_bucket",
                "aqi_row_present"]
    lag_cols = [
        f"{c}_lag{l}" for l in config.FIRE_LAGS
        for c in ["fires_total_300km", "fires_upwind_300km",
                  "frp_total_300km_sum", "frp_upwind_300km_sum"]
    ] + [f"pm25_ugm3_lag{l}" for l in config.PM25_LAGS] + ["pm25_ugm3_roll7_mean_lag1"]

    for label, feats in features_by_variant.items():
        outputs[f"city_daily_features_{label}"] = feats.select(
            "City", "Date", "year", "month", "variant",
            *fire_cols, *weather_cols, *aqi_cols, *lag_cols,
        )

    written = {}
    for name, df in outputs.items():
        n = df.count()
        if n != n_grid:
            raise SystemExit(f"{name}: {n} rows, expected {n_grid}")
        dupes = n - df.select("City", "Date").distinct().count()
        if dupes:
            raise SystemExit(f"{name}: {dupes} duplicate (City, Date) keys")
        cities = {r["City"] for r in df.select("City").distinct().collect()}
        if cities != set(config.CITIES):
            raise SystemExit(f"{name}: city set {cities} != configured six")
        written[name] = write_table(df, name, n_grid, args.replace)
        print(f"wrote {name}: {n:,} rows, {written[name]['files']} files, "
              f"{written[name]['bytes']:,} bytes")

    # Reconciliation against the probe measured at Checkpoint 1.
    pairs_in_window = pairs.filter(
        (F.col("date_ist") >= F.lit(config.FEATURE_START).cast("date"))
        & (F.col("date_ist") <= F.lit(config.FEATURE_END).cast("date"))
    ).count()
    sum_a = outputs["fire_city_daily_all_types"].agg(
        F.sum("fires_total_300km")).first()[0]
    sum_b = outputs["fire_city_daily_type0"].agg(
        F.sum("fires_total_300km")).first()[0]
    print(f"pairs in window={pairs_in_window:,}; sum daily A={int(sum_a):,} B={int(sum_b):,}")
    if int(sum_a) != pairs_in_window or int(sum_b) != n_b - n_excluded_b:
        raise SystemExit("daily counts do not reconcile with the pair table")

    per_city_pairs = {
        r["City"]: int(r["count"]) for r in pairs.groupBy("City").count().collect()
    }
    per_city_in_window = {
        r["City"]: int(r["n"]) for r in daily_all.groupBy("City")
        .agg(F.sum("fires_total_300km").alias("n")).collect()
    }
    totals = {}
    for label in ("all_types", "type0"):
        tbl = outputs[f"fire_city_daily_{label}"]
        row = tbl.agg(
            F.sum("fires_total_300km").alias("fires"),
            F.sum("fires_upwind_300km").alias("upwind"),
            F.sum("fires_wind_unknown_300km").alias("unknown_wind"),
            F.sum("frp_total_300km_sum").alias("frp"),
            F.sum("frp_upwind_300km_sum").alias("frp_upwind"),
            F.sum(F.when(F.col("fires_nonupwind_300km").isNull(), 1).otherwise(0)).alias("days_upwind_unknown"),
        ).first()
        totals[label] = {k: (None if v is None else round(float(v), 3))
                         for k, v in row.asDict().items()}
    print("per-city pairs (all):", per_city_pairs)
    print("totals:", totals)

    # Sanity views for the report (SPEC Stage 3): seasonal shape and 10 rows.
    monthly = outputs["fire_city_daily_all_types"].groupBy("month").agg(
        F.round(F.avg("fires_total_300km"), 2).alias("mean_fires_per_city_day"),
        F.sum("fires_total_300km").alias("fires"),
    ).orderBy("month")
    monthly.show()
    sample = outputs["city_daily_features_all_types"].filter(
        (F.col("City") == "Delhi") & (F.col("year") == 2019) & (F.col("month") == 11)
    ).orderBy("Date").limit(10).toPandas()
    sample.to_csv(config.RESULTS_DIR / "stage3_samples_delhi_nov2019.csv", index=False)
    print(sample[["Date", "fires_total_300km", "fires_upwind_300km",
                  "frp_upwind_300km_sum", "wind_dir_from_deg", "pm25_ugm3"]].to_string(index=False))

    payload = {
        "fires_input": n_fires,
        "pairs_within_radius": {"all_types": n_all, "type0": n_b},
        "pairs_in_window": pairs_in_window,
        "pairs_excluded_outside_window": {"all_types": n_excluded_all, "type0": n_excluded_b},
        "per_city_pairs_all": per_city_pairs,
        "per_city_pairs_in_window_all": per_city_in_window,
        "totals_in_window": totals,
        "grid_rows": n_grid,
        "cities": list(config.CITIES),
        "window": [config.FEATURE_START, config.FEATURE_END],
        "radius_km": config.RADIUS_KM,
        "upwind_half_angle_deg": config.UPWIND_HALF_ANGLE_DEG,
        "earth_radius_km": config.EARTH_RADIUS_KM,
        "matching": "hour containing the detection: date_ist=date_local and hour(acq_ts_ist)=hour(time_local)",
        "daily_counts_reconcile": {"all_types": int(sum_a), "type0": int(sum_b)},
        "outputs": written,
        "partitioning": ["year", "month"],
        "files_per_table": {k: v["files"] for k, v in written.items()},
    }
    etl_common.update_metrics("features", payload, stage="stage3_features")
    pairs.unpersist()
    spark.stop()
    print("\nDONE stage 3 features")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
