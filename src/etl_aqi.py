"""Stage 2 ETL - CPCB/Kaggle city-day air quality -> partitioned Parquet.

Input : data/raw/aqi/city_day.csv  (29,531 rows, 26 cities)
Output: data/processed/aqi/year=YYYY/month=MM/*.parquet  (six study cities)

Only the daily city-level table is used. city_hour, station_day and
station_hour are audited in Stage 1 but deliberately not mixed in here: a
daily row per city is the grain the model needs, and blending grains would
double-count the same measurements (D3, DATASET_METHODOLOGY 1).

Cleaning rules (all measured and printed):
 * keep the six configured cities (Chandigarh included, short coverage and all);
 * negative concentrations are invalid -> set to null, keep the row; the count
   is reported per column (Stage 1 measured zero negative values);
 * AQI > 500 is outside the CPCB scale -> set AQI and its bucket to null, keep
   the row, because PM2.5 on that day can still be valid (D14);
 * PM2.5 and every other pollutant keep their missing values as null.

Run from the project root:
    python src/etl_aqi.py [--replace]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pyspark.sql import functions as F
from pyspark.sql.types import (
    DateType,
    DoubleType,
    StringType,
    StructField,
    StructType,
)

from src import config, etl_common

AQI_SCHEMA = StructType(
    [
        StructField("City", StringType()),
        StructField("Date", DateType()),
        StructField("PM2.5", DoubleType()),
        StructField("PM10", DoubleType()),
        StructField("NO", DoubleType()),
        StructField("NO2", DoubleType()),
        StructField("NOx", DoubleType()),
        StructField("NH3", DoubleType()),
        StructField("CO", DoubleType()),
        StructField("SO2", DoubleType()),
        StructField("O3", DoubleType()),
        StructField("Benzene", DoubleType()),
        StructField("Toluene", DoubleType()),
        StructField("Xylene", DoubleType()),
        StructField("AQI", DoubleType()),
        StructField("AQI_Bucket", StringType()),
    ]
)
POLLUTANTS = [
    "PM2.5", "PM10", "NO", "NO2", "NOx", "NH3",
    "CO", "SO2", "O3", "Benzene", "Toluene", "Xylene",
]

# The Kaggle city strings already match config.CITIES exactly (Stage 1 check).
# This explicit map documents that no spelling variant is being merged in.
CITY_ALIASES = {
    "Delhi": "Delhi",
    "Gurugram": "Gurugram",
    "Amritsar": "Amritsar",
    "Chandigarh": "Chandigarh",
    "Jaipur": "Jaipur",
    "Lucknow": "Lucknow",
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replace",
        action="store_true",
        help="keep the current output as a timestamped backup and write a new one",
    )
    args = parser.parse_args()

    summary = etl_common.audit_summary()
    expected_total = summary["aqi"]["tables"]["city_day.csv"]["rows"]
    expected_six = sum(
        year["rows"]
        for city in summary["aqi"]["six_city_year"].values()
        for year in city.values()
    )

    spark = etl_common.get_spark("airtrace-etl-aqi")
    raw = (
        spark.read.schema(AQI_SCHEMA)
        .option("header", True)
        .option("mode", "FAILFAST")
        .csv((config.RAW_AQI_DIR / "city_day.csv").as_posix())
    )
    rows_in = raw.count()
    print(f"rows read from city_day.csv: {rows_in:,} (Stage 1: {expected_total:,})")
    if rows_in != expected_total:
        raise SystemExit("input row count does not match the Stage 1 audit")

    bad_dates = raw.filter(F.col("Date").isNull()).count()
    if bad_dates:
        raise SystemExit(f"{bad_dates} rows have an unparseable Date")

    # Normalise case/whitespace, then keep the six configured cities. The map
    # above is explicit so no unrelated spelling is silently folded in.
    alias_expr = None
    for source, target in CITY_ALIASES.items():
        cond = F.upper(F.trim(F.col("City"))) == source.upper()
        alias_expr = F.when(cond, F.lit(target)) if alias_expr is None else alias_expr.when(cond, F.lit(target))
    normalised = raw.withColumn("City", alias_expr.otherwise(F.col("City")))

    six = normalised.filter(F.col("City").isin(*config.CITIES))
    rows_six = six.count()
    print(f"rows for the six study cities: {rows_six:,} (Stage 1: {expected_six:,})")
    if rows_six != expected_six:
        raise SystemExit("six-city row count does not match the Stage 1 audit")
    other_cities = rows_in - rows_six
    print(f"rows for the other 20 cities not carried into this table: {other_cities:,}")

    per_city_in = {
        r["City"]: int(r["count"]) for r in six.groupBy("City").count().collect()
    }

    # Count negative readings per column, then null them (never drop the row).
    neg_exprs = [
        F.sum(F.when(F.col(f"`{c}`") < 0, 1).otherwise(0)).alias(c)
        for c in POLLUTANTS + ["AQI"]
    ]
    negatives = {k: int(v) for k, v in six.select(neg_exprs).first().asDict().items()}
    print(f"negative readings per column: {negatives}")
    cleaned = six
    for col_name in POLLUTANTS + ["AQI"]:
        cleaned = cleaned.withColumn(
            col_name, F.when(F.col(f"`{col_name}`") < 0, None).otherwise(F.col(f"`{col_name}`"))
        )

    # AQI index rule only. It is NOT applied to PM2.5/PM10 or any pollutant.
    aqi_over = cleaned.filter(F.col("AQI") > config.AQI_INVALID_ABOVE).count()
    print(f"AQI > {config.AQI_INVALID_ABOVE}: {aqi_over:,} rows -> AQI and bucket nulled, row kept")
    cleaned = cleaned.withColumn(
        "AQI", F.when(F.col("AQI") > config.AQI_INVALID_ABOVE, None).otherwise(F.col("AQI"))
    ).withColumn(
        "AQI_Bucket",
        F.when(F.col("AQI").isNull(), None).otherwise(F.col("AQI_Bucket")),
    )

    # Missing-value summary after cleaning, for the report and metrics.
    null_exprs = [
        F.sum(F.when(F.col(f"`{c}`").isNull(), 1).otherwise(0)).alias(c)
        for c in cleaned.columns
    ]
    null_counts = {k: int(v) for k, v in cleaned.select(null_exprs).first().asDict().items()}
    null_pct = {k: round(100.0 * v / rows_six, 2) for k, v in null_counts.items()}
    print("null counts after cleaning:", null_counts)
    print("null percentages:", null_pct)

    # City coordinates come from config.py (a lookup, not a measurement). They
    # let Stage 3 join fires without re-hardcoding coordinates.
    coords = spark.createDataFrame(
        [(city, lat, lon) for city, (lat, lon) in config.CITIES.items()],
        ["City", "city_lat", "city_lon"],
    )
    out = (
        cleaned.join(coords, on="City", how="left")
        .withColumn("year", F.year("Date"))
        .withColumn("month", F.month("Date"))
        .select(
            "City",
            "Date",
            # Backticks are required: an unquoted PM2.5 is parsed by Spark as
            # struct field "5" of a column called "PM2".
            *[F.col(f"`{c}`") for c in POLLUTANTS],
            "AQI",
            "AQI_Bucket",
            "city_lat",
            "city_lon",
            "year",
            "month",
        )
    )

    rows_out = out.count()
    if rows_out != rows_six:
        raise SystemExit("cleaning changed the number of rows; it must not")
    if out.filter(F.col("city_lat").isNull()).count():
        raise SystemExit("a row did not match a configured city coordinate")

    per_city_out = {
        r["City"]: int(r["count"]) for r in out.groupBy("City").count().collect()
    }
    pm25_by_city = {
        r["City"]: int(r["pm25_null"])
        for r in out.groupBy("City")
        .agg(F.sum(F.when(F.col("`PM2.5`").isNull(), 1).otherwise(0)).alias("pm25_null"))
        .collect()
    }

    written = etl_common.write_partitioned(out, config.PROCESSED_AQI, replace=args.replace)
    df_back, read_count = etl_common.read_back(
        spark, config.PROCESSED_AQI, "aqi", "Date"
    )
    if read_count != rows_out:
        raise SystemExit(f"read-back count {read_count:,} != written {rows_out:,}")

    payload = {
        "rows_in_total_table": rows_in,
        "rows_six_cities": rows_six,
        "rows_other_cities_not_kept": other_cities,
        "rows_out": rows_out,
        "per_city_rows": per_city_out,
        "per_city_pm25_nulls": pm25_by_city,
        "negative_counts_nulled": negatives,
        "aqi_over_500_nulled": aqi_over,
        "null_counts": null_counts,
        "null_percent": null_pct,
        "output": written,
        "partitioning": ["year", "month"],
    }
    etl_common.update_metrics("aqi", payload)

    spark.stop()
    print(f"\nDONE aqi: {rows_in:,} rows in, {rows_out:,} six-city rows out")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
