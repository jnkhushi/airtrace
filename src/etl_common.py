"""Small shared helpers for the three Stage 2 Spark ETL jobs.

Only four things live here so each ETL script stays readable top to bottom:
 * validate the configured Hadoop/Java install,
 * build the local Spark session,
 * write partitioned Parquet without silently destroying an old output,
 * merge this run's measured numbers into results/metrics.json.
"""

from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

from src import config


def _ensure_hadoop_env() -> None:
    """Validate Java/Hadoop configuration and expose it to this process."""
    java_value = os.environ.get("JAVA_HOME")
    if java_value:
        java_home = Path(java_value).expanduser().resolve()
    else:
        java_executable = shutil.which("java")
        if not java_executable:
            raise SystemExit(
                "JAVA_HOME is not set and java was not found on PATH. "
                "Set JAVA_HOME to a JDK installation directory."
            )
        java_home = Path(java_executable).resolve().parent.parent

    java_name = "java.exe" if os.name == "nt" else "java"
    if not (java_home / "bin" / java_name).is_file():
        raise SystemExit(
            f"JAVA_HOME does not contain bin/{java_name}: {java_home}. "
            "Set JAVA_HOME to a valid JDK installation directory."
        )

    hadoop_value = os.environ.get("HADOOP_HOME")
    if not hadoop_value:
        raise SystemExit("HADOOP_HOME is not set. Set it to a Hadoop installation directory.")
    hadoop_home = Path(hadoop_value).expanduser().resolve()
    if not (hadoop_home / "bin").is_dir():
        raise SystemExit(
            f"HADOOP_HOME does not contain a bin directory: {hadoop_home}. "
            "Set HADOOP_HOME to a valid Hadoop installation directory."
        )

    os.environ["JAVA_HOME"] = str(java_home)
    os.environ["HADOOP_HOME"] = str(hadoop_home)
    hadoop_bin = hadoop_home / "bin"
    path_parts = os.environ.get("PATH", "").split(os.pathsep)
    if str(hadoop_bin) not in path_parts:
        os.environ["PATH"] = os.environ.get("PATH", "") + os.pathsep + str(hadoop_bin)


def get_spark(app_name: str, extra_config: dict | None = None):
    """Start a local Spark session with the Stage 1 configuration.

    `extra_config` is only used by the Stage 6 benchmark to size the local
    driver/executor heap; every other caller keeps the original defaults.
    """
    _ensure_hadoop_env()
    from pyspark.sql import SparkSession

    builder = (
        SparkSession.builder.master(config.SPARK_MASTER)
        .appName(app_name)
        .config("spark.sql.shuffle.partitions", str(config.SPARK_SHUFFLE_PARTITIONS))
        # Store and display timestamps in UTC. Local wall-clock times are kept
        # as separate timestamp columns and converted explicitly, so no
        # timezone is ever silently assumed (see the fire and weather ETLs).
        .config("spark.sql.session.timeZone", "UTC")
        # Classic behaviour: an unparseable numeric value becomes null instead
        # of aborting the whole job. The ETLs check and report those nulls.
        .config("spark.sql.ansi.enabled", "false")
        .config("spark.sql.parquet.compression.codec", "snappy")
        .config("spark.ui.enabled", "false")
    )
    for key, value in (extra_config or {}).items():
        builder = builder.config(key, value)
    spark = builder.getOrCreate()
    # The wall-clock labels in the processed tables (D30) are only correct
    # under UTC; a pre-existing session would otherwise keep its own timezone.
    effective_tz = spark.conf.get("spark.sql.session.timeZone", "")
    if effective_tz.upper() != "UTC":
        raise SystemExit(
            f"Spark SQL session timezone is {effective_tz!r}, not 'UTC'. "
            "The processed timestamp columns encode local wall-clock labels "
            "(DECISIONS D30); refusing to run without a UTC session."
        )
    spark.sparkContext.setLogLevel("WARN")
    print(f"Spark {spark.version} | master={spark.sparkContext.master} | app={app_name}")
    return spark


def dir_footprint(path: Path) -> dict:
    """File count and total bytes of a directory tree (for the report)."""
    files = [p for p in Path(path).rglob("*") if p.is_file()]
    return {"files": len(files), "bytes": sum(p.stat().st_size for p in files)}


def write_partitioned(df, target: Path, replace: bool, partitions=("year", "month")) -> dict:
    """Write a DataFrame as partitioned Parquet, protecting any older output.

    Spark writes to a temporary sibling directory first. The old directory is
    renamed to `<name>.__previous-<timestamp>` (never deleted) and only then is
    the new output moved into place, so a crash cannot leave a half-written
    table that looks complete.
    """
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)

    if target.exists() and not replace:
        raise SystemExit(
            f"{target} already exists. Re-run with --replace to keep the current "
            f"output as a timestamped backup and write a new one."
        )

    tmp = target.with_name(target.name + ".__tmp")
    if tmp.exists():
        # This is our own temp name from an interrupted run; a previous output
        # would never have this suffix.
        print(f"removing leftover temporary output {tmp}")
        shutil.rmtree(tmp)

    df.write.mode("overwrite").partitionBy(*partitions).parquet(tmp.as_posix())
    if not (tmp / "_SUCCESS").exists():
        raise SystemExit(f"Spark did not finish writing {tmp} (_SUCCESS is missing)")

    backup = None
    if target.exists():
        stamp = time.strftime("%Y%m%d-%H%M%S")
        backup = target.with_name(f"{target.name}.__previous-{stamp}")
        target.rename(backup)
        print(f"previous output kept as {backup}")

    tmp.rename(target)
    result = {"path": str(target), "previous_output": str(backup) if backup else None}
    result.update(dir_footprint(target))
    return result


def update_metrics(section: str, payload: dict, stage: str = "stage2_etl") -> None:
    """Merge this job's numbers into results/metrics.json under `stage`."""
    path = config.METRICS_PATH
    data = {}
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    data.setdefault(stage, {})[section] = payload
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    print(f"metrics updated: {path} -> {stage}.{section}")


def audit_summary() -> dict:
    """The Stage 1 measured numbers, used to cross-check ETL inputs."""
    path = config.RESULTS_DIR / "data_audit_summary.json"
    return json.loads(path.read_text(encoding="utf-8"))


def read_back(spark, target: Path, label: str, date_column: str):
    """Re-open the written Parquet, print a summary and return (df, count).

    A write is only reported as successful after Spark can read it back and
    the partition columns come back with the expected types.
    """
    target = Path(target)
    df = spark.read.parquet(target.as_posix())
    count = df.count()
    print(f"\n--- read-back {label}: {target} -> {count:,} rows ---")
    df.printSchema()
    df.show(5, truncate=False)
    print(f"date range ({date_column}):", df.selectExpr(
        f"min({date_column})", f"max({date_column})").first())
    partitions = sorted(p.name for p in target.glob("year=*"))
    print(f"partition-year folders: {len(partitions)} -> {partitions}")
    return df, count
