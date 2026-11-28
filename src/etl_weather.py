"""Stage 2 ETL - Open-Meteo hourly weather JSON -> partitioned Parquet.

Input : data/raw/weather/<City>.json  (six files, 52,608 hours each)
Output: data/processed/weather/year=YYYY/month=MM/*.parquet

The response stores six parallel hourly arrays under `hourly`; Spark explodes
them in one pass, so no data is collected to the driver. Timestamps are local
wall-clock IST (the response says so). They are kept as `time_local` and also
converted to `ts_utc` with an explicit Asia/Kolkata conversion - never treated
as UTC by accident. `time_local` is a wall-clock label, not the detection
instant; `ts_utc` is the instant and `date_local` is the Stage 3 join key
(D30).

Returned model-grid coordinates (`model_lat`, `model_lon`) and elevation are
kept separate from the coordinates requested for the city
(`requested_lat`, `requested_lon`).

Run from the project root:
    python src/etl_weather.py [--replace]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pyspark.sql import functions as F
from pyspark.sql.types import (
    ArrayType,
    DoubleType,
    LongType,
    StringType,
    StructField,
    StructType,
)

from src import config, etl_common

VARIABLES = [
    "temperature_2m",
    "relative_humidity_2m",
    "wind_speed_10m",
    "wind_direction_10m",
    "precipitation",
]

WEATHER_SCHEMA = StructType(
    [
        StructField("latitude", DoubleType()),
        StructField("longitude", DoubleType()),
        StructField("elevation", DoubleType()),
        StructField("utc_offset_seconds", LongType()),
        StructField("timezone", StringType()),
        StructField(
            "hourly",
            StructType(
                [StructField("time", ArrayType(StringType()))]
                + [StructField(v, ArrayType(DoubleType())) for v in VARIABLES]
            ),
        ),
        StructField(
            "_request",
            StructType(
                [
                    StructField("city", StringType()),
                    StructField("latitude", DoubleType()),
                    StructField("longitude", DoubleType()),
                    StructField("start", StringType()),
                    StructField("end", StringType()),
                    StructField("timezone", StringType()),
                ]
            ),
        ),
    ]
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replace",
        action="store_true",
        help="keep the current output as a timestamped backup and write a new one",
    )
    args = parser.parse_args()

    summary = etl_common.audit_summary()
    expected = summary["weather"]["cities"]
    expected_per_city = {city: int(v["rows"]) for city, v in expected.items()}
    expected_total = sum(expected_per_city.values())

    files = sorted(config.RAW_WEATHER_DIR.glob("*.json"))
    if len(files) != len(config.CITIES):
        raise SystemExit(
            f"expected {len(config.CITIES)} weather files, found {len(files)}"
        )
    print(f"input files: {len(files)} JSON responses")

    spark = etl_common.get_spark("airtrace-etl-weather")
    raw = (
        spark.read.schema(WEATHER_SCHEMA)
        .option("multiLine", True)
        .json([p.as_posix() for p in files])
    )
    documents = raw.count()
    print(f"JSON documents read: {documents}")

    # The conversion below uses a literal zone, so prove every file agrees.
    zones = {
        (r["response_timezone"], r["request_timezone"])
        for r in raw.select(
            F.col("timezone").alias("response_timezone"),
            F.col("_request.timezone").alias("request_timezone"),
        )
        .distinct()
        .collect()
    }
    print(f"timezones declared by the six responses: {sorted(zones)}")
    if zones != {("Asia/Kolkata", "Asia/Kolkata")}:
        raise SystemExit(f"unexpected timezone(s) in weather files: {sorted(zones)}")

    # One row per (city, hour): posexplode gives the array index, which is
    # reused to pick the matching value from each parallel variable array.
    stacked = raw.select(
        F.col("_request.city").alias("City"),
        F.col("_request.latitude").alias("requested_lat"),
        F.col("_request.longitude").alias("requested_lon"),
        F.col("latitude").alias("model_lat"),
        F.col("longitude").alias("model_lon"),
        F.col("elevation").alias("model_elevation_m"),
        F.col("utc_offset_seconds"),
        F.posexplode("hourly.time").alias("array_index", "time_text"),
        *[F.col(f"hourly.{v}").alias(f"{v}_arr") for v in VARIABLES],
    )

    expanded = stacked.select(
        "City",
        "requested_lat",
        "requested_lon",
        "model_lat",
        "model_lon",
        "model_elevation_m",
        "utc_offset_seconds",
        "time_text",
        "array_index",
        *[
            F.element_at(F.col(f"{v}_arr"), F.col("array_index") + 1).alias(v)
            for v in VARIABLES
        ],
    )

    expanded = expanded.withColumn(
        "time_local", F.to_timestamp(F.col("time_text"), "yyyy-MM-dd'T'HH:mm")
    )
    bad_ts = expanded.filter(F.col("time_local").isNull()).count()
    if bad_ts:
        raise SystemExit(f"{bad_ts} hourly timestamps could not be parsed")

    # Local wall clock -> true UTC instant. time_local stays a wall-clock label;
    # ts_utc is the instant and date_local is the join key (D30).
    expanded = expanded.withColumn(
        "ts_utc", F.to_utc_timestamp(F.col("time_local"), "Asia/Kolkata")
    )

    rows_out = expanded.count()
    print(f"hourly rows after flattening: {rows_out:,} (Stage 1: {expected_total:,})")
    if rows_out != expected_total:
        raise SystemExit("flattened row count does not match the Stage 1 audit")

    per_city = {
        r["City"]: int(r["count"])
        for r in expanded.groupBy("City").count().collect()
    }
    print(f"rows per city: {per_city}")
    for city, n in per_city.items():
        if n != expected_per_city.get(city):
            raise SystemExit(f"{city}: {n} rows, expected {expected_per_city.get(city)}")

    duplicates = rows_out - expanded.select("City", "time_local").distinct().count()
    print(f"duplicate (City, time_local) rows: {duplicates}")

    null_exprs = [
        F.sum(F.when(F.col(f"`{v}`").isNull(), 1).otherwise(0)).alias(v)
        for v in VARIABLES
    ]
    nulls = {k: int(v) for k, v in expanded.select(null_exprs).first().asDict().items()}
    print(f"null counts per variable: {nulls}")

    # Model grid cell vs requested city point: report the largest offsets.
    offsets = {
        r["City"]: {
            "lat_offset_deg": round(r["dlat"], 5),
            "lon_offset_deg": round(r["dlon"], 5),
        }
        for r in expanded.groupBy("City")
        .agg(
            F.max(F.abs(F.col("model_lat") - F.col("requested_lat"))).alias("dlat"),
            F.max(F.abs(F.col("model_lon") - F.col("requested_lon"))).alias("dlon"),
        )
        .collect()
    }
    print(f"max |model - requested| coordinate offsets: {offsets}")

    out = (
        expanded.withColumn("date_local", F.to_date("time_local"))
        .withColumn("year", F.year("date_local"))
        .withColumn("month", F.month("date_local"))
        .select(
            "City",
            "time_local",
            "ts_utc",
            "date_local",
            *VARIABLES,
            "model_lat",
            "model_lon",
            "model_elevation_m",
            "requested_lat",
            "requested_lon",
            "utc_offset_seconds",
            "year",
            "month",
        )
    )
    out.cache()
    if out.count() != rows_out:
        raise SystemExit("selecting output columns changed the row count")

    # Format inside Spark: a timestamp collected into Python is re-rendered in
    # the operating system's timezone, which would mislabel these values.
    coverage = out.selectExpr(
        "date_format(min(time_local), 'yyyy-MM-dd HH:mm') AS first_local",
        "date_format(max(time_local), 'yyyy-MM-dd HH:mm') AS last_local",
        "date_format(min(ts_utc), 'yyyy-MM-dd HH:mm') AS first_utc",
        "date_format(max(ts_utc), 'yyyy-MM-dd HH:mm') AS last_utc",
    ).first()
    print(f"coverage: {dict(coverage.asDict())}")

    written = etl_common.write_partitioned(
        out, config.PROCESSED_WEATHER, replace=args.replace
    )
    df_back, read_count = etl_common.read_back(
        spark, config.PROCESSED_WEATHER, "weather", "date_local"
    )
    if read_count != rows_out:
        raise SystemExit(f"read-back count {read_count:,} != written {rows_out:,}")

    payload = {
        "json_documents": documents,
        "rows_out": rows_out,
        "rows_per_city": per_city,
        "duplicate_city_timestamps": duplicates,
        "null_counts": nulls,
        "timezone": "Asia/Kolkata (wall clock kept in time_local; ts_utc derived)",
        "coverage": {k: str(v) for k, v in coverage.asDict().items()},
        "coordinate_offsets_model_vs_requested": offsets,
        "units": {
            "temperature_2m": "degC",
            "relative_humidity_2m": "%",
            "wind_speed_10m": "km/h",
            "wind_direction_10m": "degrees (from)",
            "precipitation": "mm",
        },
        "output": written,
        "partitioning": ["year", "month"],
    }
    etl_common.update_metrics("weather", payload)

    out.unpersist()
    spark.stop()
    print(f"\nDONE weather: {rows_out:,} hourly rows written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
