"""Stage 2 ETL - NASA FIRMS fire detections -> partitioned Parquet.

Input : data/raw/fires/firms_*.csv  (439 verified chunks, 1,427,538 rows)
Output: data/processed/fires/year=YYYY/month=MM/*.parquet

Rules implemented (see docs/DECISIONS.md D5, D19, D20, D24):
 * acquisition date/time are UTC; acq_time has no leading zero, so it is
   zero-padded before parsing;
 * acq_ts_utc is the true UTC instant; acq_ts_ist is the IST wall clock
   encoded in a timestamp under the UTC session, not a second instant (D30);
   Stage 3 joins on date_ist;
 * confidence is stored lowercase by FIRMS; it is trimmed/uppercased and only
   N and H are kept (L is the algorithm's weakest class);
 * every observed `type` value is preserved - the `type == 0` filter is
   provisional and belongs to the Stage 2 sensitivity comparison, not here;
 * duplicates are removed exactly and then on (lat, lon, UTC timestamp,
   satellite);
 * the IST day is derived with an explicit +05:30 shift, and year/month come
   from that local day, matching the AQI and weather tables.

Run from the project root:
    python src/etl_fires.py [--replace]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pyspark.sql import functions as F
from pyspark.sql.types import (
    DoubleType,
    IntegerType,
    StringType,
    StructField,
    StructType,
)

from src import config, etl_common

# The exact 15-column web header measured in Stage 1 (14 documented web
# columns plus the trailing lowercase `type`).
FIRE_SCHEMA = StructType(
    [
        StructField("latitude", DoubleType()),
        StructField("longitude", DoubleType()),
        StructField("bright_ti4", DoubleType()),
        StructField("scan", DoubleType()),
        StructField("track", DoubleType()),
        StructField("acq_date", StringType()),
        StructField("acq_time", IntegerType()),
        StructField("satellite", StringType()),
        StructField("instrument", StringType()),
        StructField("confidence", StringType()),
        StructField("version", IntegerType()),
        StructField("bright_ti5", DoubleType()),
        StructField("frp", DoubleType()),
        StructField("daynight", StringType()),
        StructField("type", IntegerType()),
    ]
)

ALLOWED_CONFIDENCE = ("L", "N", "H")


def count_by(df, column: str) -> dict:
    """Collect a small group-by result (a handful of categories)."""
    rows = df.groupBy(column).count().collect()
    return {r[column]: int(r["count"]) for r in rows}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replace",
        action="store_true",
        help="keep the current output as a timestamped backup and write a new one",
    )
    args = parser.parse_args()

    summary = etl_common.audit_summary()
    expected_rows = summary["fires"]["rows"]
    expected_files = summary["fires"]["files"]

    files = sorted(p for p in config.RAW_FIRES_DIR.glob("firms_*.csv"))
    if len(files) != expected_files:
        raise SystemExit(
            f"expected {expected_files} fire chunk files from Stage 1, found {len(files)}"
        )
    print(f"input files: {len(files)} chunk CSVs (manifest excluded by the firms_* pattern)")

    spark = etl_common.get_spark("airtrace-etl-fires")
    # FAILFAST: a malformed row stops the job instead of being dropped silently.
    raw = (
        spark.read.schema(FIRE_SCHEMA)
        .option("header", True)
        .option("mode", "FAILFAST")
        .csv([p.as_posix() for p in files])
    )
    rows_in = raw.count()
    print(f"rows read: {rows_in:,} (Stage 1 measured {expected_rows:,})")
    if rows_in != expected_rows:
        raise SystemExit(
            "input row count does not match the Stage 1 audit; refusing to continue"
        )

    # acq_time is an integer such as 744 meaning 07:44 (leading zero dropped by
    # the publisher). Zero-pad to 4 digits before parsing as a UTC timestamp.
    parsed = raw.withColumn(
        "acq_time_utc", F.lpad(F.col("acq_time").cast("string"), 4, "0")
    ).withColumn(
        "acq_ts_utc",
        F.to_timestamp(
            F.concat_ws(" ", F.col("acq_date"), F.col("acq_time_utc")),
            "yyyy-MM-dd HHmm",
        ),
    )

    bad_ts = parsed.filter(F.col("acq_ts_utc").isNull()).count()
    if bad_ts:
        raise SystemExit(f"{bad_ts} rows have an unparseable acquisition timestamp")

    west, south, east, north = config.FIRES_BBOX
    outside = parsed.filter(
        (F.col("latitude") < south)
        | (F.col("latitude") > north)
        | (F.col("longitude") < west)
        | (F.col("longitude") > east)
    ).count()
    if outside:
        raise SystemExit(f"{outside} rows fall outside the requested bbox")

    # Confidence is stored lowercase; normalise before filtering or counting.
    parsed = parsed.withColumn("confidence", F.upper(F.trim(F.col("confidence"))))
    unknown = parsed.filter(~F.col("confidence").isin(*ALLOWED_CONFIDENCE)).count()
    if unknown:
        raise SystemExit(f"{unknown} rows have a confidence outside L/N/H")

    # Parsing is reused by several counts below; keep it on disk if memory runs out.
    parsed.persist()
    conf_counts = count_by(parsed, "confidence")

    # Duplicate policy (D20): exact rows first, then one detection per
    # (position, UTC instant, satellite) so overlapping orbits cannot double-count.
    deduped = parsed.dropDuplicates()
    exact_removed = rows_in - deduped.count()
    deduped = deduped.dropDuplicates(
        ["latitude", "longitude", "acq_ts_utc", "satellite"]
    )
    key_removed = rows_in - exact_removed - deduped.count()
    print(
        f"duplicates removed: exact={exact_removed:,} key=(lat,lon,ts,satellite)={key_removed:,}"
    )

    # UTC -> IST (+05:30). A 23:00 UTC detection becomes 04:30 IST next day.
    # acq_ts_ist is a wall-clock label (acq_ts_utc + 05:30 stored as a
    # UTC-session timestamp), not the same instant as acq_ts_utc (D30).
    localised = deduped.withColumn(
        "acq_ts_ist", F.from_utc_timestamp(F.col("acq_ts_utc"), "Asia/Kolkata")
    )
    localised = localised.withColumn("date_utc", F.to_date("acq_ts_utc")).withColumn(
        "date_ist", F.to_date("acq_ts_ist")
    )
    shifted = localised.filter(F.col("date_ist") != F.col("date_utc")).count()
    print(f"detections whose IST calendar day differs from the UTC day: {shifted:,}")

    kept = localised.filter(F.col("confidence").isin(*config.FIRE_CONFIDENCE_CLASSES))
    rows_out = kept.count()
    low_excluded = conf_counts.get("L", 0)
    print(
        f"confidence counts: N={conf_counts.get('N', 0):,} "
        f"H={conf_counts.get('H', 0):,} L={low_excluded:,} "
        f"-> excluded L={low_excluded:,}, retained={rows_out:,}"
    )
    if rows_out != conf_counts.get("N", 0) + conf_counts.get("H", 0):
        raise SystemExit("retained rows do not equal the N+H counts")

    out = kept.select(
        "latitude",
        "longitude",
        "bright_ti4",
        "bright_ti5",
        "scan",
        "track",
        "frp",
        "satellite",
        "instrument",
        "version",
        "confidence",
        "daynight",
        "type",
        "acq_time_utc",
        "acq_ts_utc",
        "acq_ts_ist",
        "date_utc",
        "date_ist",
        F.year("date_ist").alias("year"),
        F.month("date_ist").alias("month"),
    )

    # `type` is intentionally NOT filtered: the within-collection product
    # version is unverified, so all observed values are kept for the Stage 2
    # sensitivity comparison required by D5.
    type_counts = count_by(out, "type")
    per_year = count_by(out, "year")

    written = etl_common.write_partitioned(
        out, config.PROCESSED_FIRES, replace=args.replace
    )
    df_back, read_count = etl_common.read_back(
        spark, config.PROCESSED_FIRES, "fires", "date_ist"
    )
    if read_count != rows_out:
        raise SystemExit(f"read-back count {read_count:,} != written {rows_out:,}")

    print("\nnull counts in the written table (all columns):")
    null_exprs = [
        F.sum(F.when(F.col(f"`{c}`").isNull(), 1).otherwise(0)).alias(c)
        for c in df_back.columns
    ]
    nulls = {k: int(v) for k, v in df_back.select(null_exprs).first().asDict().items()}
    print(nulls)

    payload = {
        "rows_in": rows_in,
        "input_files": len(files),
        "confidence_counts": conf_counts,
        "excluded_low_confidence": low_excluded,
        "rows_out": rows_out,
        "duplicates": {"exact_removed": exact_removed, "key_removed": key_removed},
        "timestamp": {
            "acquisition_timezone": "UTC",
            "local_timezone": "Asia/Kolkata",
            "offset": "+05:30",
            "rows_shifted_to_next_ist_day": shifted,
        },
        "type_counts_all_values_kept": type_counts,
        "per_year": per_year,
        "null_counts": nulls,
        "output": written,
        "partitioning": ["year", "month"],
    }
    etl_common.update_metrics("fires", payload)

    parsed.unpersist()
    spark.stop()
    print(
        f"\nDONE fires: {rows_in:,} in -> {rows_out:,} out "
        f"({low_excluded:,} low-confidence excluded)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
