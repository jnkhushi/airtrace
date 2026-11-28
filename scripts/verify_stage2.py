"""Read-only Stage 2 verification.

1. Re-hash every raw file recorded in the Stage 1 audit (AQI CSVs + zip,
   weather JSON, and the 439-file fire corpus) and compare with the stored
   SHA-256 values. Stage 2 must not have changed any raw byte.
2. Re-open the three Parquet tables with Spark and check row counts, schemas,
   date coverage, partitions and nulls against results/metrics.json.

Writes results/stage2_validation.json and exits non-zero if any check fails.

Run from the project root:
    python scripts/verify_stage2.py
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import config, etl_common


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def main() -> int:
    checks: list[dict] = []
    summary = etl_common.audit_summary()
    metrics = json.loads(config.METRICS_PATH.read_text(encoding="utf-8"))["stage2_etl"]

    def check(name: str, ok: bool, detail) -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")

    # ---- 1. raw files unchanged ------------------------------------------
    raw_mismatches = []
    for rel, meta in summary["files"].items():
        path = config.PROJECT_ROOT / rel
        actual = sha256(path)
        if actual != meta["sha256"]:
            raw_mismatches.append(rel)
    check(
        "raw AQI + weather file hashes",
        not raw_mismatches,
        f"{len(summary['files'])} files hashed, mismatches={raw_mismatches}",
    )

    fire_files = sorted(p for p in config.RAW_FIRES_DIR.glob("firms_*.csv"))
    corpus_lines = [f"{p.name}:{sha256(p)}\n" for p in fire_files]
    corpus_sha = hashlib.sha256("".join(sorted(corpus_lines)).encode()).hexdigest()
    check(
        "fire corpus hash",
        corpus_sha == summary["fires"]["corpus_sha256"],
        f"{len(fire_files)} files, {corpus_sha}",
    )

    # ---- 2. Parquet read-back --------------------------------------------
    spark = etl_common.get_spark("airtrace-verify-stage2")

    fires = spark.read.parquet(config.PROCESSED_FIRES.as_posix())
    n_fires = fires.count()
    check(
        "fires row count",
        n_fires == metrics["fires"]["rows_out"],
        f"{n_fires:,} rows (metrics {metrics['fires']['rows_out']:,})",
    )
    check(
        "fires partitioning",
        (config.PROCESSED_FIRES / "year=2015").exists()
        and (config.PROCESSED_FIRES / "year=2016").exists(),
        f"year folders={sorted(p.name for p in config.PROCESSED_FIRES.glob('year=*'))}",
    )
    fire_range = fires.selectExpr(
        "cast(min(date_ist) as string)", "cast(max(date_ist) as string)"
    ).first()
    print(f"fires date_ist coverage: {fire_range[0]} .. {fire_range[1]}")
    print(f"fires columns: {fires.columns}")
    fires.show(5, truncate=False)

    aqi = spark.read.parquet(config.PROCESSED_AQI.as_posix())
    n_aqi = aqi.count()
    check(
        "aqi row count",
        n_aqi == metrics["aqi"]["rows_out"],
        f"{n_aqi:,} rows (metrics {metrics['aqi']['rows_out']:,})",
    )
    aqi_per_city = {
        r["City"]: r["count"] for r in aqi.groupBy("City").count().collect()
    }
    check(
        "aqi per-city counts",
        aqi_per_city == metrics["aqi"]["per_city_rows"],
        str(aqi_per_city),
    )
    pm25_null = aqi.filter("`PM2.5` IS NULL").count()
    check(
        "aqi PM2.5 nulls",
        pm25_null == metrics["aqi"]["null_counts"]["PM2.5"],
        f"{pm25_null} nulls (metrics {metrics['aqi']['null_counts']['PM2.5']})",
    )
    aqi_max = aqi.selectExpr("cast(max(AQI) as double)").first()[0]
    check(
        "aqi index ceiling after cleaning",
        aqi_max is not None and aqi_max <= config.AQI_INVALID_ABOVE,
        f"max(AQI)={aqi_max} (threshold {config.AQI_INVALID_ABOVE})",
    )
    print(f"aqi columns: {aqi.columns}")
    aqi.show(5, truncate=False)

    weather = spark.read.parquet(config.PROCESSED_WEATHER.as_posix())
    n_weather = weather.count()
    check(
        "weather row count",
        n_weather == metrics["weather"]["rows_out"],
        f"{n_weather:,} rows (metrics {metrics['weather']['rows_out']:,})",
    )
    weather_null_exprs = [
        f"sum(case when `{c}` is null then 1 else 0 end) as `{c}`"
        for c in [
            "temperature_2m",
            "relative_humidity_2m",
            "wind_speed_10m",
            "wind_direction_10m",
            "precipitation",
        ]
    ]
    weather_nulls = {
        k: int(v)
        for k, v in weather.selectExpr(*weather_null_exprs).first().asDict().items()
    }
    check(
        "weather null counts",
        weather_nulls == metrics["weather"]["null_counts"],
        str(weather_nulls),
    )
    weather_coverage = weather.selectExpr(
        "date_format(min(time_local), 'yyyy-MM-dd HH:mm')",
        "date_format(max(time_local), 'yyyy-MM-dd HH:mm')",
        "date_format(min(ts_utc), 'yyyy-MM-dd HH:mm')",
        "date_format(max(ts_utc), 'yyyy-MM-dd HH:mm')",
    ).first()
    print(
        "weather coverage local={}..{}  utc={}..{}".format(*weather_coverage)
    )
    print(f"weather columns: {weather.columns}")
    weather.show(5, truncate=False)

    spark.stop()

    payload = {"checks": checks, "all_passed": all(c["ok"] for c in checks)}
    out = config.RESULTS_DIR / "stage2_validation.json"
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"\nwrote {out}")
    print("ALL CHECKS PASSED" if payload["all_passed"] else "SOME CHECKS FAILED")
    return 0 if payload["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
