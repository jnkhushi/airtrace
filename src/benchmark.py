"""Stage 6: reproducible Spark vs Pandas benchmark on the real Airtrace tables.

The script measures read, transformation, aggregation, join, write and
CSV-vs-Parquet costs on the Stage 2/3 Parquet outputs and writes every number
it prints to results/benchmark/ plus results/benchmark.csv. It never writes
into data/processed, data/raw or any earlier results file: derived copies live
under data/benchmark/ and reports under results/benchmark/.

Fairness rules implemented here:
 * identical input rows for both frameworks (same Parquet paths, same filters),
 * one untimed warm-up per task, three timed repetitions, median/min/max kept,
 * Spark is lazy, so every timed Spark task ends in an action; pandas reads are
   eager and are timed as the whole read,
 * DataFrame caching is only used for pure-compute and write tasks; the
   scalability job reads from Parquet in both frameworks,
 * Spark and pandas outputs are compared row by row before results are written.

Run:  python -m src.benchmark
This is a local[4] single-machine benchmark, not a cluster benchmark.
"""

from __future__ import annotations

import ctypes
import datetime as dt
import gc
import hashlib
import json
import logging
import math
import os
import platform
import shutil
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from src import config
from src.etl_common import get_spark
from src.stage4_common import backup_copy, save_figure, write_csv

PROJECT_ROOT = config.PROJECT_ROOT
BENCH_DATA = config.DATA_DIR / "benchmark"
BENCH_RESULTS = config.RESULTS_DIR / "benchmark"
CHECKPOINTS = BENCH_DATA / "checkpoints"
FORMATS = BENCH_DATA / "formats"
SPARK_FORMATS = BENCH_DATA / "formats_spark"
PARTITIONED = BENCH_DATA / "partitioned"
LOG_DIR = BENCH_RESULTS / "logs"
FIGURES = config.FIGURES_DIR

REPS = 3
WARMUPS = 1
RADIUS_KM = float(config.RADIUS_KM)
EARTH_RADIUS_KM = float(config.EARTH_RADIUS_KM)
SPARK_EXTRA = {"spark.driver.memory": "4g"}
SLICES = [(n, date(2015, 1, 1), date(2014 + n, 12, 31)) for n in config.BENCHMARK_YEAR_SLICES]

DATASETS = {
    "fires_all": config.PROCESSED_FIRES,
    "aqi_all": config.PROCESSED_AQI,
    "weather_all": config.PROCESSED_WEATHER,
    "features_all": config.PROCESSED_FEATURES / "city_daily_features_all_types",
    "forecasting_a_operational": config.PROCESSED_DIR / "forecasting" / "scenario_a_operational",
}

FIRE_COLUMNS = [
    "latitude", "longitude", "bright_ti4", "bright_ti5", "scan", "track", "frp",
    "satellite", "instrument", "version", "confidence", "daynight", "type",
    "acq_time_utc", "acq_ts_utc", "acq_ts_ist", "date_utc", "date_ist",
]
AQI_COLUMNS = [
    "City", "Date", "PM2.5", "PM10", "NO", "NO2", "NOx", "NH3", "CO", "SO2",
    "O3", "Benzene", "Toluene", "Xylene", "AQI", "AQI_Bucket", "city_lat", "city_lon",
]
FORMAT_DATASETS = ("fires_2019", "aqi_all", "features_all")
FORMAT_SCALARS = {
    "fires_2019": ("date_ist", "frp"),
    "aqi_all": ("Date", "PM2.5"),
    "features_all": ("Date", "pm25_ugm3"),
}

RAW: list[dict] = []
MEMORY: list[dict] = []
QUALITY: list[dict] = []
WRITE_SIZES: dict[tuple[str, str, str], list[int]] = {}
WRITE_FILES: dict[tuple[str, str], Path] = {}
INPUT_ROWS: dict[str, int] = {}
CHECKPOINT_NAMES: set[str] = set()
SCALING_MEMORY: dict[tuple[str, str], dict] = {}

LOGGER = logging.getLogger("stage6")


# ---------------------------------------------------------------------------
# small utilities
# ---------------------------------------------------------------------------
def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def ensure_dirs() -> None:
    for path in (BENCH_DATA, BENCH_RESULTS, CHECKPOINTS, FORMATS, SPARK_FORMATS,
                 PARTITIONED, LOG_DIR, FIGURES):
        path.mkdir(parents=True, exist_ok=True)


def setup_logging() -> None:
    log_path = LOG_DIR / "benchmark.log"
    handler_file = logging.FileHandler(log_path, mode="w", encoding="utf-8")
    handler_stdout = logging.StreamHandler(sys.stdout)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    handler_file.setFormatter(fmt)
    handler_stdout.setFormatter(fmt)
    LOGGER.setLevel(logging.INFO)
    LOGGER.addHandler(handler_file)
    LOGGER.addHandler(handler_stdout)
    LOGGER.propagate = False
    LOGGER.info("Stage 6 benchmark log: %s", log_path)


def write_json(path: Path, payload: dict) -> dict:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    backup = backup_copy(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
    tmp.replace(path)
    return {"path": str(path), "previous_backup": str(backup) if backup else None}


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _skip_earlier(rel: str) -> bool:
    return (
        "results/benchmark" in rel
        or rel.endswith("results/benchmark.csv")
        or "stage6_" in rel
        or "__previous" in rel
        or "__pre_stage5" in rel
    )


def earlier_hashes() -> dict[str, str]:
    """SHA-256 of every earlier input/result tree, excluding Stage 6 outputs."""
    combined: dict[str, str] = {}
    roots = [config.RAW_DIR, config.PROCESSED_DIR, PROJECT_ROOT / "models", config.RESULTS_DIR]
    for root in roots:
        if not root.exists():
            continue
        for path in sorted(Path(root).rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(PROJECT_ROOT).as_posix()
            if _skip_earlier(rel):
                continue
            combined[rel] = file_sha256(path)
    return combined


def spark_footprint(path: Path) -> dict:
    files = [p for p in Path(path).rglob("*")
             if p.is_file() and p.name != "_SUCCESS" and not p.name.endswith(".crc")]
    return {"files": len(files), "bytes": sum(p.stat().st_size for p in files)}


class _ProcessMemoryCounters(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_ulong),
        ("PageFaultCount", ctypes.c_ulong),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def process_memory(pid: int | None = None) -> dict | None:
    """Working-set bytes of this process or another PID on Windows.

    HANDLE is 64-bit: without explicit argtypes/restype ctypes truncates the
    pseudo-handle from GetCurrentProcess() and GetProcessMemoryInfo fails.
    """
    try:
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(_ProcessMemoryCounters), wintypes.DWORD]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL

        if pid is None:
            handle = kernel32.GetCurrentProcess()
            close = False
        else:
            handle = kernel32.OpenProcess(0x0400 | 0x0010, False, int(pid))
            close = True
            if not handle:
                return None
        counters = _ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(_ProcessMemoryCounters)
        ok = psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb)
        if close:
            kernel32.CloseHandle(handle)
        if not ok:
            return None
        return {
            "working_set_bytes": int(counters.WorkingSetSize),
            "peak_working_set_bytes": int(counters.PeakWorkingSetSize),
        }
    except Exception:
        return None


def spark_pid(spark) -> int | None:
    try:
        name = str(spark.sparkContext._jvm.java.lang.management.ManagementFactory
                   .getRuntimeMXBean().getName())
        return int(name.split("@")[0])
    except Exception:
        return None


def spark_heap(spark) -> dict:
    runtime = spark.sparkContext._jvm.java.lang.Runtime.getRuntime()
    total = int(runtime.totalMemory())
    free = int(runtime.freeMemory())
    return {
        "heap_total_bytes": total,
        "heap_used_bytes": total - free,
        "heap_max_bytes": int(runtime.maxMemory()),
    }


def pandas_memory_bytes(frame: pd.DataFrame) -> int:
    return int(frame.memory_usage(deep=True).sum())


def scol(name: str):
    """Spark column reference that treats dots as part of the name (PM2.5)."""
    from pyspark.sql import functions as F

    return F.col("`" + name.replace("`", "``") + "`")


# ---------------------------------------------------------------------------
# timing protocol
# ---------------------------------------------------------------------------
def _record(experiment: str, task: str, dataset: str, framework: str, phase: str,
            rep: int, seconds: float, rows_in: int | None, rows_out: int | None,
            slice_years: str, detail: str, notes: str) -> None:
    RAW.append({
        "timestamp": now_iso(),
        "experiment": experiment,
        "task": task,
        "dataset": dataset,
        "slice_years": slice_years,
        "detail": detail,
        "framework": framework,
        "phase": phase,
        "rep": rep,
        "seconds": float(seconds),
        "rows_in": None if rows_in is None else int(rows_in),
        "rows_out": None if rows_out is None else int(rows_out),
        "notes": notes,
    })


def run_task(experiment: str, task: str, dataset: str, framework: str, fn,
             slice_years: str = "", detail: str = "", notes: str = "",
             reps: int = REPS, warmups: int = WARMUPS):
    """Cold read, untimed warm-up(s), then `reps` timed runs. Returns last value."""
    label = f"{experiment}/{task}/{dataset}/{framework}"
    if slice_years:
        label += f"/{slice_years}y"
    if detail:
        label += f"/{detail}"
    LOGGER.info("run %s", label)

    start = time.perf_counter()
    out = fn()
    cold = time.perf_counter() - start
    _record(experiment, task, dataset, framework, "cold", 0, cold,
            out.get("rows_in"), out.get("rows_out"), slice_years, detail, notes)

    for index in range(warmups):
        start = time.perf_counter()
        out = fn()
        _record(experiment, task, dataset, framework, "warmup", index,
                time.perf_counter() - start, out.get("rows_in"), out.get("rows_out"),
                slice_years, detail, notes + (" | warm-up" if notes else "warm-up"))

    timed: list[float] = []
    for index in range(reps):
        start = time.perf_counter()
        out = fn()
        seconds = time.perf_counter() - start
        timed.append(seconds)
        _record(experiment, task, dataset, framework, "timed", index, seconds,
                out.get("rows_in"), out.get("rows_out"), slice_years, detail, notes)

    LOGGER.info("done %s: cold %.3fs median %.3fs min %.3fs max %.3fs",
                label, cold, float(np.median(timed)), min(timed), max(timed))
    return out["value"]


def build_aggregated(raw: list[dict]) -> pd.DataFrame:
    frame = pd.DataFrame(raw)
    keys = ["experiment", "task", "dataset", "slice_years", "detail", "framework"]
    rows = []
    for key, group in frame.groupby(keys, dropna=False, sort=True):
        timed = group[group["phase"] == "timed"]
        cold = group[group["phase"] == "cold"]
        warm = group[group["phase"] == "warmup"]
        rows.append({
            "experiment": key[0],
            "task": key[1],
            "dataset": key[2],
            "slice_years": key[3],
            "detail": key[4],
            "framework": key[5],
            "reps": int(len(timed)),
            "cold_s": float(cold["seconds"].iloc[0]) if len(cold) else None,
            "warmup_median_s": float(warm["seconds"].median()) if len(warm) else None,
            "median_s": float(timed["seconds"].median()) if len(timed) else None,
            "min_s": float(timed["seconds"].min()) if len(timed) else None,
            "max_s": float(timed["seconds"].max()) if len(timed) else None,
            "rows_in": int(timed["rows_in"].max()) if timed["rows_in"].notna().any() else None,
            "rows_out": int(timed["rows_out"].max()) if timed["rows_out"].notna().any() else None,
            "notes": next((n for n in timed["notes"] if n), ""),
        })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# checkpoints and equivalence
# ---------------------------------------------------------------------------
def save_checkpoint(name: str, value) -> None:
    if name in CHECKPOINT_NAMES:
        raise SystemExit(f"checkpoint {name} written twice")
    CHECKPOINT_NAMES.add(name)
    if isinstance(value, pd.DataFrame):
        frame = value.copy()
    elif isinstance(value, dict):
        frame = pd.DataFrame([value])
    else:
        raise TypeError(f"unsupported checkpoint type {type(value)}")
    info = write_csv(frame, CHECKPOINTS / f"{name}.csv")
    LOGGER.info("checkpoint %s -> %s rows (%s bytes)",
                name, info["rows"], info["bytes"])


def _series_kind(series: pd.Series) -> str:
    if pd.api.types.is_datetime64_any_dtype(series):
        return "date"
    if pd.api.types.is_bool_dtype(series):
        return "bool"
    if pd.api.types.is_integer_dtype(series):
        return "int"
    if pd.api.types.is_float_dtype(series):
        return "float"
    sample = series.dropna()
    if len(sample) and isinstance(sample.iloc[0], (dt.date, dt.datetime, pd.Timestamp)):
        return "date"
    return "str"


def compare_frames(pandas_frame: pd.DataFrame, spark_frame: pd.DataFrame,
                   atol: float = 1e-6, rtol: float = 1e-9) -> dict:
    result = {
        "rows_pandas": int(len(pandas_frame)),
        "rows_spark": int(len(spark_frame)),
        "rows_equal": bool(len(pandas_frame) == len(spark_frame)),
        "columns_match": bool(list(pandas_frame.columns) == list(spark_frame.columns)),
        "numeric_max_abs_diff": 0.0,
        "numeric_mismatch_columns": "",
        "exact_mismatch_columns": "",
        "ok": True,
    }
    if not result["columns_match"] or not result["rows_equal"]:
        result["ok"] = False
        return result
    numeric_bad: list[str] = []
    exact_bad: list[str] = []
    max_diff = 0.0
    for column in pandas_frame.columns:
        left = pandas_frame[column].reset_index(drop=True)
        right = spark_frame[column].reset_index(drop=True)
        kind_left, kind_right = _series_kind(left), _series_kind(right)
        if kind_left != kind_right:
            exact_bad.append(column)
            continue
        if kind_left in ("int", "float"):
            lf = left.astype("float64")
            rf = right.astype("float64")
            null_left, null_right = lf.isna(), rf.isna()
            if int((null_left != null_right).sum()):
                exact_bad.append(column)
                continue
            diff = (lf - rf).abs().max()
            diff = 0.0 if pd.isna(diff) else float(diff)
            scale = max(1.0, float(lf.abs().max() or 0.0))
            tol = atol + rtol * scale
            if diff > tol:
                numeric_bad.append(column)
                max_diff = max(max_diff, diff)
        else:
            if kind_left == "date":
                lf = pd.to_datetime(left, errors="coerce")
                rf = pd.to_datetime(right, errors="coerce")
                same = lf.eq(rf) | (lf.isna() & rf.isna())
            elif kind_left == "bool":
                lf = left.astype("boolean")
                rf = right.astype("boolean")
                same = lf.eq(rf) | (lf.isna() & rf.isna())
            else:
                lf = left.astype("string").fillna("<NA>")
                rf = right.astype("string").fillna("<NA>")
                same = lf.eq(rf)
            if not bool(same.all()):
                exact_bad.append(column)
    result["numeric_max_abs_diff"] = max_diff
    result["numeric_mismatch_columns"] = ",".join(numeric_bad)
    result["exact_mismatch_columns"] = ",".join(exact_bad)
    result["ok"] = not numeric_bad and not exact_bad
    return result


def compare_all_checkpoints() -> pd.DataFrame:
    bases = sorted({p.name.rsplit("__", 1)[0] for p in CHECKPOINTS.glob("*__*.csv")})
    rows = []
    for base in bases:
        pandas_path = CHECKPOINTS / f"{base}__pandas.csv"
        spark_path = CHECKPOINTS / f"{base}__spark.csv"
        if not pandas_path.exists() or not spark_path.exists():
            rows.append({"task": base, "ok": False, "rows_pandas": None,
                         "rows_spark": None, "rows_equal": False,
                         "columns_match": False, "numeric_max_abs_diff": None,
                         "numeric_mismatch_columns": "",
                         "exact_mismatch_columns": "missing checkpoint"})
            continue
        left = pd.read_csv(pandas_path)
        right = pd.read_csv(spark_path)
        check = compare_frames(left, right)
        check["task"] = base
        rows.append(check)
    frame = pd.DataFrame(rows)
    write_csv(frame, BENCH_RESULTS / "equivalence.csv")
    bad = frame[~frame["ok"]]
    if len(bad):
        LOGGER.error("equivalence failures: %s", bad["task"].tolist())
        raise SystemExit(f"framework outputs differ for {len(bad)} task(s); see equivalence.csv")
    LOGGER.info("equivalence: %d/%d checkpoint pairs matched", len(frame), len(frame))
    return frame


# ---------------------------------------------------------------------------
# read benchmark
# ---------------------------------------------------------------------------
def pandas_force_read(path: Path) -> dict:
    frame = pd.read_parquet(path)
    return {"value": frame, "rows_in": int(len(frame)), "rows_out": int(len(frame))}


def spark_force_read(spark, path: Path) -> dict:
    from pyspark.sql import functions as F

    frame = spark.read.parquet(path.as_posix())
    exprs = [F.count(scol(column)).alias(f"c{index}")
             for index, column in enumerate(frame.columns)]
    exprs.append(F.count(F.lit(1)).alias("__rows"))
    row = frame.agg(*exprs).first()
    rows = int(row["__rows"])
    return {"value": frame, "rows_in": rows, "rows_out": rows}


def run_read_benchmark(spark) -> None:
    for name, path in DATASETS.items():
        path = Path(path)
        frame = run_task("read", "read_all_columns", name, "pandas",
                         lambda p=path: pandas_force_read(p),
                         notes=f"pd.read_parquet({path.name})")
        INPUT_ROWS[name] = int(len(frame))
        MEMORY.append({
            "dataset": name,
            "framework": "pandas",
            "metric": "deep_bytes",
            "bytes": pandas_memory_bytes(frame),
            "rows": int(len(frame)),
            "notes": "DataFrame.memory_usage(deep=True) after the timed reads",
        })
        rss = process_memory(None)
        if rss:
            MEMORY.append({
                "dataset": name,
                "framework": "pandas",
                "metric": "process_working_set_bytes",
                "bytes": rss["working_set_bytes"],
                "rows": int(len(frame)),
                "notes": "whole Python process after the timed reads",
            })
        del frame
        gc.collect()

        spark_df = run_task("read", "read_all_columns", name, "spark",
                            lambda s=spark, p=path: spark_force_read(s, p),
                            notes="read.parquet + count of every column")
        spark_df.persist()
        cached_rows = int(spark_df.count())
        heap = spark_heap(spark)
        pid = spark_pid(spark)
        jvm_rss = process_memory(pid) if pid else None
        MEMORY.append({
            "dataset": name,
            "framework": "spark",
            "metric": "jvm_heap_used_bytes",
            "bytes": heap["heap_used_bytes"],
            "rows": cached_rows,
            "notes": f"JVM heap after persist+count; heap max {heap['heap_max_bytes']}",
        })
        if jvm_rss:
            MEMORY.append({
                "dataset": name,
                "framework": "spark",
                "metric": "jvm_working_set_bytes",
                "bytes": jvm_rss["working_set_bytes"],
                "rows": cached_rows,
                "notes": f"java.exe working set after persist; peak {jvm_rss['peak_working_set_bytes']}",
            })
        spark_df.unpersist()
        del spark_df
        gc.collect()


# ---------------------------------------------------------------------------
# pandas / Spark working sets for compute-only tasks
# ---------------------------------------------------------------------------
def load_pandas_tables() -> dict:
    fires = pd.read_parquet(config.PROCESSED_FIRES,
                            columns=["date_ist", "frp", "confidence"])
    aqi = pd.read_parquet(config.PROCESSED_AQI,
                          columns=["City", "Date", "PM2.5"])
    weather = pd.read_parquet(
        config.PROCESSED_WEATHER,
        columns=["City", "date_local", "temperature_2m", "relative_humidity_2m",
                 "wind_speed_10m", "precipitation"])
    features = pd.read_parquet(
        config.PROCESSED_FEATURES / "city_daily_features_all_types",
        columns=["City", "Date", "pm25_ugm3", "fires_total_300km",
                 "wind_speed_mean_kmh", "frp_total_300km_sum"])
    fires["date_ist"] = pd.to_datetime(fires["date_ist"])
    aqi["Date"] = pd.to_datetime(aqi["Date"])
    weather["date_local"] = pd.to_datetime(weather["date_local"])
    features["Date"] = pd.to_datetime(features["Date"])
    return {"fires": fires, "aqi": aqi, "weather": weather, "features": features}


def load_spark_tables(spark) -> dict:
    fires = spark.read.parquet(config.PROCESSED_FIRES.as_posix()).select(
        "date_ist", "frp", "confidence")
    aqi_raw = spark.read.parquet(config.PROCESSED_AQI.as_posix())
    aqi = aqi_raw.select("City", "Date", scol("PM2.5"))
    weather = spark.read.parquet(config.PROCESSED_WEATHER.as_posix()).select(
        "City", "date_local", "temperature_2m", "relative_humidity_2m",
        "wind_speed_10m", "precipitation")
    features_raw = spark.read.parquet(
        (config.PROCESSED_FEATURES / "city_daily_features_all_types").as_posix())
    features = features_raw.select(
        "City", "Date", "pm25_ugm3", "fires_total_300km",
        "wind_speed_mean_kmh", "frp_total_300km_sum")
    tables = {"fires": fires, "aqi": aqi, "weather": weather, "features": features}
    for name, frame in tables.items():
        frame.persist()
        rows = int(frame.count())
        LOGGER.info("cached Spark table %s: %s rows", name, rows)
        MEMORY.append({
            "dataset": f"{name}_compute_subset",
            "framework": "spark",
            "metric": "jvm_heap_used_bytes",
            "bytes": spark_heap(spark)["heap_used_bytes"],
            "rows": rows,
            "notes": "JVM heap after caching the columns used by compute tasks",
        })
    return tables


# ---------------------------------------------------------------------------
# aggregation tasks
# ---------------------------------------------------------------------------
def pandas_agg_fires_by_date(frame: pd.DataFrame) -> dict:
    out = (frame.groupby("date_ist", as_index=False)
           .agg(fires=("frp", "size"), frp_sum=("frp", "sum"),
                frp_mean=("frp", "mean")))
    out["date_ist"] = pd.to_datetime(out["date_ist"]).dt.strftime("%Y-%m-%d")
    out = out.sort_values("date_ist").reset_index(drop=True)
    return {"value": out, "rows_in": int(len(frame)), "rows_out": int(len(out))}


def pandas_agg_aqi_city_month(frame: pd.DataFrame) -> dict:
    work = frame.copy()
    work["year"] = work["Date"].dt.year
    work["month"] = work["Date"].dt.month
    work["exceed"] = (work["PM2.5"] > config.PM25_STANDARD_24H_UGM3).astype("int64")
    out = (work.groupby(["City", "year", "month"], as_index=False)
           .agg(days=("PM2.5", "size"), pm25_mean=("PM2.5", "mean"),
                pm25_max=("PM2.5", "max"), exceed_days=("exceed", "sum")))
    out = out.sort_values(["City", "year", "month"]).reset_index(drop=True)
    return {"value": out, "rows_in": int(len(frame)), "rows_out": int(len(out))}


def pandas_agg_weather_city_day(frame: pd.DataFrame) -> dict:
    out = (frame.groupby(["City", "date_local"], as_index=False)
           .agg(hours=("temperature_2m", "size"),
                temp_mean=("temperature_2m", "mean"),
                rh_mean=("relative_humidity_2m", "mean"),
                wind_mean=("wind_speed_10m", "mean"),
                precip_sum=("precipitation", "sum")))
    out["date_local"] = pd.to_datetime(out["date_local"]).dt.strftime("%Y-%m-%d")
    out = out.sort_values(["City", "date_local"]).reset_index(drop=True)
    return {"value": out, "rows_in": int(len(frame)), "rows_out": int(len(out))}


def pandas_agg_features_city_month(frame: pd.DataFrame) -> dict:
    work = frame.copy()
    work["year"] = work["Date"].dt.year
    work["month"] = work["Date"].dt.month
    out = (work.groupby(["City", "year", "month"], as_index=False)
           .agg(days=("pm25_ugm3", "size"), pm25_mean=("pm25_ugm3", "mean"),
                fires_mean=("fires_total_300km", "mean"),
                frp_sum=("frp_total_300km_sum", "sum")))
    out = out.sort_values(["City", "year", "month"]).reset_index(drop=True)
    return {"value": out, "rows_in": int(len(frame)), "rows_out": int(len(out))}


def run_aggregates(pandas_tables: dict, spark_tables: dict) -> None:
    from pyspark.sql import functions as F

    fires_pd, aqi_pd = pandas_tables["fires"], pandas_tables["aqi"]
    weather_pd, features_pd = pandas_tables["weather"], pandas_tables["features"]
    fires_sdf = spark_tables["fires"]
    aqi_sdf = spark_tables["aqi"]
    weather_sdf = spark_tables["weather"]
    features_sdf = spark_tables["features"]

    out_pd = run_task("aggregate", "fires_by_date", "fires_all", "pandas",
                      lambda: pandas_agg_fires_by_date(fires_pd),
                      notes="groupBy date_ist: rows, sum(frp), mean(frp)")
    out_sdf = run_task("aggregate", "fires_by_date", "fires_all", "spark",
                       lambda: _spark_group_frame(
                           fires_sdf.groupBy("date_ist").agg(
                               F.count(F.lit(1)).alias("fires"),
                               F.sum("frp").alias("frp_sum"),
                               F.avg("frp").alias("frp_mean")
                           ).orderBy("date_ist"), "date_ist", ["date_ist"]),
                       notes="groupBy date_ist: rows, sum(frp), mean(frp)")
    save_checkpoint("agg_fires_by_date__pandas", out_pd)
    save_checkpoint("agg_fires_by_date__spark", out_sdf)

    out_pd = run_task("aggregate", "aqi_city_month", "aqi_all", "pandas",
                      lambda: pandas_agg_aqi_city_month(aqi_pd),
                      notes="groupBy City,year,month; PM2.5 mean/max; days > 60")
    aqi_work = (aqi_sdf
                .withColumn("year", F.year("Date"))
                .withColumn("month", F.month("Date"))
                .withColumn("exceed", F.when(scol("PM2.5") > F.lit(config.PM25_STANDARD_24H_UGM3), 1).otherwise(0)))
    out_sdf = run_task("aggregate", "aqi_city_month", "aqi_all", "spark",
                       lambda: _spark_group_frame(
                           aqi_work.groupBy("City", "year", "month").agg(
                               F.count(F.lit(1)).alias("days"),
                               F.avg(scol("PM2.5")).alias("pm25_mean"),
                               F.max(scol("PM2.5")).alias("pm25_max"),
                               F.sum("exceed").alias("exceed_days")
                           ).orderBy("City", "year", "month")),
                       notes="groupBy City,year,month; PM2.5 mean/max; days > 60")
    save_checkpoint("agg_aqi_city_month__pandas", out_pd)
    save_checkpoint("agg_aqi_city_month__spark", out_sdf)

    out_pd = run_task("aggregate", "weather_city_day", "weather_all", "pandas",
                      lambda: pandas_agg_weather_city_day(weather_pd),
                      notes="groupBy City,date_local; mean T/RH/wind, precip sum")
    out_sdf = run_task("aggregate", "weather_city_day", "weather_all", "spark",
                       lambda: _spark_group_frame(
                           weather_sdf.groupBy("City", "date_local").agg(
                               F.count(F.lit(1)).alias("hours"),
                               F.avg("temperature_2m").alias("temp_mean"),
                               F.avg("relative_humidity_2m").alias("rh_mean"),
                               F.avg("wind_speed_10m").alias("wind_mean"),
                               F.coalesce(F.sum("precipitation"), F.lit(0.0)).alias("precip_sum")
                           ).orderBy("City", "date_local"), "date_local", ["date_local"]),
                       notes="groupBy City,date_local; mean T/RH/wind, precip sum")
    save_checkpoint("agg_weather_city_day__pandas", out_pd)
    save_checkpoint("agg_weather_city_day__spark", out_sdf)

    out_pd = run_task("aggregate", "features_city_month", "features_all", "pandas",
                      lambda: pandas_agg_features_city_month(features_pd),
                      notes="groupBy City,year,month; PM2.5/fires/FRP")
    feat_work = (features_sdf
                 .withColumn("year", F.year("Date"))
                 .withColumn("month", F.month("Date")))
    out_sdf = run_task("aggregate", "features_city_month", "features_all", "spark",
                       lambda: _spark_group_frame(
                           feat_work.groupBy("City", "year", "month").agg(
                               F.count(F.lit(1)).alias("days"),
                               F.avg("pm25_ugm3").alias("pm25_mean"),
                               F.avg("fires_total_300km").alias("fires_mean"),
                               F.sum("frp_total_300km_sum").alias("frp_sum")
                           ).orderBy("City", "year", "month")),
                       notes="groupBy City,year,month; PM2.5/fires/FRP")
    save_checkpoint("agg_features_city_month__pandas", out_pd)
    save_checkpoint("agg_features_city_month__spark", out_sdf)


def _spark_group_frame(frame, date_column: str | None = None,
                       date_columns: list[str] | None = None):
    date_columns = date_columns or []
    pdf = frame.toPandas()
    for column in date_columns:
        pdf[column] = pd.to_datetime(pdf[column]).dt.strftime("%Y-%m-%d")
    if date_columns:
        # Match the pandas checkpoint's City-then-date order; sorting by the
        # date alone interleaves cities, so the positional equivalence check
        # would compare different rows.
        sort_keys = (["City"] if "City" in pdf.columns else []) + date_columns
        pdf = pdf.sort_values(sort_keys).reset_index(drop=True)
    return {"value": pdf, "rows_in": None, "rows_out": int(len(pdf))}


# ---------------------------------------------------------------------------
# filter / transform tasks
# ---------------------------------------------------------------------------
def pandas_filter_fires(frame: pd.DataFrame) -> dict:
    mask = (frame["date_ist"].dt.year == 2019) & (frame["frp"] >= 1.0)
    sub = frame.loc[mask, ["frp", "confidence"]]
    result = {
        "rows": int(len(sub)),
        "frp_sum": float(sub["frp"].sum()),
        "frp_mean": float(sub["frp"].mean()),
        "high_confidence_rows": int((sub["confidence"] == "H").sum()),
    }
    return {"value": result, "rows_in": int(len(frame)), "rows_out": result["rows"]}


def pandas_filter_features(frame: pd.DataFrame) -> dict:
    mask = (frame["Date"].dt.month.isin([10, 11, 12, 1])
            & (frame["pm25_ugm3"] > config.PM25_STANDARD_24H_UGM3)
            & (frame["wind_speed_mean_kmh"] < 10.0))
    sub = frame.loc[mask, ["pm25_ugm3"]]
    result = {
        "rows": int(len(sub)),
        "pm25_mean": float(sub["pm25_ugm3"].mean()),
        "pm25_sum": float(sub["pm25_ugm3"].sum()),
    }
    return {"value": result, "rows_in": int(len(frame)), "rows_out": result["rows"]}


def run_filters(pandas_tables: dict, spark_tables: dict) -> None:
    from pyspark.sql import functions as F

    fires_pd, features_pd = pandas_tables["fires"], pandas_tables["features"]
    fires_sdf, features_sdf = spark_tables["fires"], spark_tables["features"]
    fires_rows = int(fires_sdf.count())
    features_rows = int(features_sdf.count())

    out_pd = run_task("filter", "fires_2019_frp_ge_1", "fires_all", "pandas",
                      lambda: pandas_filter_fires(fires_pd),
                      notes="date_ist year 2019 AND frp >= 1; count/sum/mean + confidence")
    out_sdf = run_task("filter", "fires_2019_frp_ge_1", "fires_all", "spark",
                       lambda: _spark_scalar(
                           fires_sdf.filter((F.year("date_ist") == 2019) & (F.col("frp") >= 1.0))
                           .agg(F.count(F.lit(1)).alias("rows"),
                                F.sum("frp").alias("frp_sum"),
                                F.avg("frp").alias("frp_mean"),
                                F.sum(F.when(F.col("confidence") == "H", 1).otherwise(0)).alias("high_confidence_rows"))
                           .first(), fires_rows),
                       notes="date_ist year 2019 AND frp >= 1; count/sum/mean + confidence")
    save_checkpoint("filter_fires_2019__pandas", out_pd)
    save_checkpoint("filter_fires_2019__spark", out_sdf)

    out_pd = run_task("filter", "features_winter_exceedance", "features_all", "pandas",
                      lambda: pandas_filter_features(features_pd),
                      notes="Oct-Jan AND PM2.5 > 60 AND wind < 10 km/h")
    out_sdf = run_task("filter", "features_winter_exceedance", "features_all", "spark",
                       lambda: _spark_scalar(
                           features_sdf.filter(
                               F.month("Date").isin(10, 11, 12, 1)
                               & (features_sdf["pm25_ugm3"] > F.lit(config.PM25_STANDARD_24H_UGM3))
                               & (F.col("wind_speed_mean_kmh") < 10.0))
                           .agg(F.count(F.lit(1)).alias("rows"),
                                F.avg("pm25_ugm3").alias("pm25_mean"),
                                F.sum("pm25_ugm3").alias("pm25_sum"))
                           .first(), features_rows),
                       notes="Oct-Jan AND PM2.5 > 60 AND wind < 10 km/h")
    save_checkpoint("filter_features_winter__pandas", out_pd)
    save_checkpoint("filter_features_winter__spark", out_sdf)


def _spark_scalar(row, rows_in: int) -> dict:
    result = {key: (None if row[key] is None else row[key]) for key in row.asDict()}
    return {"value": result, "rows_in": int(rows_in), "rows_out": int(result.get("rows", 0))}


# ---------------------------------------------------------------------------
# join task (weather daily x AQI daily)
# ---------------------------------------------------------------------------
def run_join(pandas_tables: dict, spark_tables: dict) -> None:
    from pyspark.sql import functions as F

    weather_daily = pandas_agg_weather_city_day(pandas_tables["weather"])["value"]
    aqi_daily = pandas_tables["aqi"].copy()

    weather_sdf = spark_tables["weather"]
    aqi_sdf = spark_tables["aqi"]
    weather_daily_sdf = (weather_sdf.groupBy("City", "date_local").agg(
        F.avg("temperature_2m").alias("temp_mean"),
        F.coalesce(F.sum("precipitation"), F.lit(0.0)).alias("precip_sum"))
        .cache())
    aqi_daily_sdf = aqi_sdf.select("City", "Date", scol("PM2.5")).cache()
    weather_daily_sdf.count()
    aqi_daily_sdf.count()

    def pandas_join() -> dict:
        left = weather_daily.copy()
        left["date_local"] = pd.to_datetime(left["date_local"])
        right = aqi_daily.copy()
        merged = left.merge(right, left_on=["City", "date_local"],
                            right_on=["City", "Date"], how="inner")
        result = {
            "rows": int(len(merged)),
            "pm25_mean": float(merged["PM2.5"].mean()),
            "temp_mean": float(merged["temp_mean"].mean()),
            "precip_sum": float(merged["precip_sum"].sum()),
        }
        return {"value": result, "rows_in": int(len(left) + len(right)),
                "rows_out": result["rows"]}

    def spark_join() -> dict:
        joined = weather_daily_sdf.join(
            aqi_daily_sdf,
            (weather_daily_sdf["City"] == aqi_daily_sdf["City"])
            & (weather_daily_sdf["date_local"] == aqi_daily_sdf["Date"]),
            "inner")
        row = joined.agg(
            F.count(F.lit(1)).alias("rows"),
            F.avg(scol("PM2.5")).alias("pm25_mean"),
            F.avg(joined["temp_mean"]).alias("temp_mean"),
            F.sum(F.coalesce(joined["precip_sum"], F.lit(0.0))).alias("precip_sum"),
        ).first()
        plain = _spark_scalar(row, 0)["value"]
        return {"value": plain, "rows_in": None, "rows_out": int(plain["rows"])}

    out_pd = run_task("join", "weather_aqi_inner", "weather_all+aqi_all", "pandas",
                      pandas_join, notes="inner join on City+date; PM2.5/temp means, precip sum")
    out_sdf = run_task("join", "weather_aqi_inner", "weather_all+aqi_all", "spark",
                       spark_join, notes="inner join on City+date; PM2.5/temp means, precip sum")
    save_checkpoint("join_weather_aqi__pandas", out_pd)
    save_checkpoint("join_weather_aqi__spark", out_sdf)

    weather_daily_sdf.unpersist()
    aqi_daily_sdf.unpersist()


# ---------------------------------------------------------------------------
# scalability job: fire detections -> city-day proximity aggregates
# ---------------------------------------------------------------------------
def pandas_city_fire_aggregate(fires: pd.DataFrame) -> pd.DataFrame:
    lat = np.radians(fires["latitude"].to_numpy(dtype="float64"))
    lon = fires["longitude"].to_numpy(dtype="float64")
    date_values = fires["date_ist"].to_numpy()
    frp = fires["frp"].to_numpy(dtype="float64")
    parts = []
    for city, (city_lat, city_lon) in config.CITIES.items():
        city_lat_rad = math.radians(city_lat)
        dlat = lat - city_lat_rad
        dlon = np.radians(lon - city_lon)
        a = np.sin(dlat / 2.0) ** 2 + math.cos(city_lat_rad) * np.cos(lat) * np.sin(dlon / 2.0) ** 2
        distance = 2.0 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(np.minimum(a, 1.0)))
        mask = distance <= RADIUS_KM
        if not mask.any():
            continue
        parts.append(pd.DataFrame({
            "City": city,
            "date_ist": date_values[mask],
            "frp": frp[mask],
        }))
    combined = pd.concat(parts, ignore_index=True)
    out = (combined.groupby(["City", "date_ist"], as_index=False)
           .agg(fires_within_300km=("frp", "size"),
                frp_sum_300km=("frp", "sum"),
                frp_max_300km=("frp", "max")))
    out["date_ist"] = pd.to_datetime(out["date_ist"]).dt.strftime("%Y-%m-%d")
    return out.sort_values(["City", "date_ist"]).reset_index(drop=True)


def pandas_scaling_job(path: Path, start: date, end: date) -> dict:
    fires = pd.read_parquet(
        path, columns=["date_ist", "latitude", "longitude", "frp"],
        filters=[("date_ist", ">=", start), ("date_ist", "<=", end)])
    out = pandas_city_fire_aggregate(fires)
    return {"value": out, "rows_in": int(len(fires)), "rows_out": int(len(out))}


def spark_scaling_job(spark, path: Path, start: date, end: date, rows_in: int,
                      cities_df) -> dict:
    from pyspark.sql import functions as F
    from pyspark.sql.functions import broadcast

    fires = (spark.read.parquet(path.as_posix())
             .select("date_ist", "latitude", "longitude", "frp")
             .filter((F.col("date_ist") >= F.lit(start)) & (F.col("date_ist") <= F.lit(end))))
    pairs = fires.crossJoin(broadcast(cities_df))
    lat1 = F.radians(F.col("latitude"))
    lat2 = F.radians(F.col("city_lat"))
    dlat = lat2 - lat1
    dlon = F.radians(F.col("city_lon") - F.col("longitude"))
    a = (F.sin(dlat / F.lit(2.0)) * F.sin(dlat / F.lit(2.0))
         + F.cos(lat1) * F.cos(lat2)
         * F.sin(dlon / F.lit(2.0)) * F.sin(dlon / F.lit(2.0)))
    distance = F.lit(2.0 * EARTH_RADIUS_KM) * F.asin(F.sqrt(F.least(a, F.lit(1.0))))
    within = pairs.filter(distance <= F.lit(RADIUS_KM))
    grouped = (within.groupBy("City", "date_ist")
               .agg(F.count(F.lit(1)).alias("fires_within_300km"),
                    F.sum("frp").alias("frp_sum_300km"),
                    F.max("frp").alias("frp_max_300km"))
               .orderBy("City", "date_ist"))
    pdf = grouped.toPandas()
    pdf["date_ist"] = pd.to_datetime(pdf["date_ist"]).dt.strftime("%Y-%m-%d")
    pdf = pdf.sort_values(["City", "date_ist"]).reset_index(drop=True)
    return {"value": pdf, "rows_in": int(rows_in), "rows_out": int(len(pdf))}


def run_scaling(spark) -> None:
    from pyspark.sql import functions as F

    cities_df = spark.createDataFrame(
        [(city, float(lat), float(lon)) for city, (lat, lon) in config.CITIES.items()],
        ["City", "city_lat", "city_lon"])

    for years, start, end in SLICES:
        fire_rows = int(spark.read.parquet(config.PROCESSED_FIRES.as_posix())
                        .filter((F.col("date_ist") >= F.lit(start))
                                & (F.col("date_ist") <= F.lit(end))).count())
        label = str(years)
        out_pd = run_task(
            "scaling", "fires_to_city_day", "fires_all", "pandas",
            lambda s=start, e=end: pandas_scaling_job(config.PROCESSED_FIRES, s, e),
            slice_years=label,
            notes=f"read {years}y slice, 300 km proximity to 6 cities, city-day counts/FRP")
        SCALING_MEMORY[(label, "pandas")] = {
            "process": process_memory(None),
            "frame_bytes": pandas_memory_bytes(out_pd),
        }
        save_checkpoint(f"scaling_{years}y__pandas", out_pd)

        out_sdf = run_task(
            "scaling", "fires_to_city_day", "fires_all", "spark",
            lambda s=start, e=end, n=fire_rows: spark_scaling_job(
                spark, config.PROCESSED_FIRES, s, e, n, cities_df),
            slice_years=label,
            notes=f"read {years}y slice, broadcast 6 cities, 300 km filter, city-day counts/FRP")
        heap = spark_heap(spark)
        pid = spark_pid(spark)
        SCALING_MEMORY[(label, "spark")] = {
            "jvm_heap": heap,
            "jvm_rss": process_memory(pid) if pid else None,
        }
        save_checkpoint(f"scaling_{years}y__spark", out_sdf)
        del out_pd, out_sdf
        gc.collect()


# ---------------------------------------------------------------------------
# CSV vs Parquet: derived copies, writes, reads, schema quality
# ---------------------------------------------------------------------------
def format_frames() -> dict[str, pd.DataFrame]:
    fires = pd.read_parquet(
        config.PROCESSED_FIRES, columns=FIRE_COLUMNS,
        filters=[("date_ist", ">=", date(2019, 1, 1)),
                 ("date_ist", "<=", date(2019, 12, 31))])
    aqi = pd.read_parquet(config.PROCESSED_AQI, columns=AQI_COLUMNS)
    features = pd.read_parquet(config.PROCESSED_FEATURES / "city_daily_features_all_types")
    features = features.drop(columns=["year", "month"])
    return {"fires_2019": fires, "aqi_all": aqi, "features_all": features}


def build_csv_read_kwargs(frame: pd.DataFrame) -> dict:
    parse_dates: list[str] = []
    dtype: dict[str, str] = {}
    for column in frame.columns:
        kind = _series_kind(frame[column])
        if kind == "date":
            parse_dates.append(column)
        elif kind == "bool":
            dtype[column] = "boolean"
        elif kind == "int":
            dtype[column] = "Int64"
        elif kind == "float":
            dtype[column] = "float64"
        else:
            dtype[column] = "string"
    return {"parse_dates": parse_dates, "dtype": dtype}


def _scalar_from_frame(frame: pd.DataFrame, dataset: str) -> dict:
    date_column, numeric_column = FORMAT_SCALARS[dataset]
    dates = pd.to_datetime(frame[date_column], errors="coerce")
    numeric = pd.to_numeric(frame[numeric_column], errors="coerce")
    return {
        "rows": int(len(frame)),
        "nonnull_dates": int(dates.notna().sum()),
        "numeric_sum": float(numeric.sum()),
    }


def compare_csv_parquet(dataset: str, csv_frame: pd.DataFrame,
                        parquet_frame: pd.DataFrame) -> dict:
    result = {
        "dataset": dataset,
        "rows_csv": int(len(csv_frame)),
        "rows_parquet": int(len(parquet_frame)),
        "columns_csv": int(csv_frame.shape[1]),
        "columns_parquet": int(parquet_frame.shape[1]),
        "null_count_mismatches": 0,
        "numeric_max_abs_diff": 0.0,
        "date_mismatches": 0,
        "string_mismatches": 0,
        "boolean_mismatches": 0,
        "notes": "CSV read back with an explicit dtype/date schema derived from Parquet",
    }
    if list(csv_frame.columns) != list(parquet_frame.columns):
        result["notes"] += " | column lists differ"
        return result
    for column in csv_frame.columns:
        left = csv_frame[column].reset_index(drop=True)
        right = parquet_frame[column].reset_index(drop=True)
        kind = _series_kind(right)
        result["null_count_mismatches"] += int(left.isna().sum() != right.isna().sum())
        if kind == "date":
            lf = pd.to_datetime(left, errors="coerce")
            rf = pd.to_datetime(right, errors="coerce")
            same = lf.eq(rf) | (lf.isna() & rf.isna())
            result["date_mismatches"] += int((~same).sum())
        elif kind == "bool":
            lf = left.astype("boolean")
            rf = right.astype("boolean")
            same = lf.eq(rf) | (lf.isna() & rf.isna())
            result["boolean_mismatches"] += int((~same).sum())
        elif kind in ("int", "float"):
            lf = left.astype("float64")
            rf = right.astype("float64")
            nulls = int((lf.isna() != rf.isna()).sum())
            result["null_count_mismatches"] += nulls
            diff = (lf - rf).abs().max()
            if not pd.isna(diff):
                result["numeric_max_abs_diff"] = max(result["numeric_max_abs_diff"], float(diff))
        else:
            lf = left.astype("string").fillna("<NA>")
            rf = right.astype("string").fillna("<NA>")
            result["string_mismatches"] += int((~lf.eq(rf)).sum())
    return result


def pandas_read_csv_scalar(path: Path, dataset: str, kwargs: dict) -> dict:
    frame = pd.read_csv(path, **kwargs)
    scalar = _scalar_from_frame(frame, dataset)
    return {"value": {"df": frame, "scalar": scalar},
            "rows_in": int(len(frame)), "rows_out": int(len(frame))}


def pandas_read_parquet_scalar(path: Path, dataset: str) -> dict:
    frame = pd.read_parquet(path)
    scalar = _scalar_from_frame(frame, dataset)
    return {"value": {"df": frame, "scalar": scalar},
            "rows_in": int(len(frame)), "rows_out": int(len(frame))}


def spark_read_format_scalar(spark, path: Path, fmt: str, dataset: str,
                             schema) -> dict:
    from pyspark.sql import functions as F

    date_column, numeric_column = FORMAT_SCALARS[dataset]
    if fmt == "csv":
        frame = (spark.read.option("header", True)
                 .option("dateFormat", "yyyy-MM-dd")
                 .option("timestampFormat", "yyyy-MM-dd'T'HH:mm:ss")
                 .schema(schema).csv(path.as_posix()))
    else:
        frame = spark.read.parquet(path.as_posix())
    row = frame.agg(
        F.count(F.lit(1)).alias("rows"),
        F.count(scol(date_column)).alias("nonnull_dates"),
        F.sum(scol(numeric_column)).alias("numeric_sum"),
    ).first()
    scalar = {"rows": int(row["rows"]),
              "nonnull_dates": int(row["nonnull_dates"]),
              "numeric_sum": float(row["numeric_sum"])}
    return {"value": scalar, "rows_in": scalar["rows"], "rows_out": scalar["rows"]}


def run_csv_vs_parquet(spark, frames: dict[str, pd.DataFrame]) -> None:
    from pyspark.sql import functions as F

    spark_dfs = {}
    for dataset, frame in frames.items():
        spark_dfs[dataset] = _to_spark(spark, frame).cache()
        spark_dfs[dataset].count()

    for dataset, frame in frames.items():
        kwargs = build_csv_read_kwargs(frame)
        for fmt in ("csv", "parquet"):
            def pandas_write(fmt=fmt, dataset=dataset, frame=frame):
                index = len(WRITE_SIZES.setdefault(( "pandas", dataset, fmt), []))
                if fmt == "csv":
                    path = FORMATS / dataset / f"csv_rep{index}.csv"
                    path.parent.mkdir(parents=True, exist_ok=True)
                    frame.to_csv(path, index=False, date_format="%Y-%m-%dT%H:%M:%S")
                else:
                    path = FORMATS / dataset / f"parquet_rep{index}.parquet"
                    path.parent.mkdir(parents=True, exist_ok=True)
                    # Spark 4.3 cannot read Parquet TIMESTAMP(NANOS); the real
                    # timestamps have whole-second resolution, so store micros.
                    frame.to_parquet(path, index=False, compression="snappy",
                                     coerce_timestamps="us",
                                     allow_truncated_timestamps=True)
                size = path.stat().st_size
                WRITE_SIZES[("pandas", dataset, fmt)].append(size)
                WRITE_FILES[(dataset, fmt)] = path
                return {"value": {"path": str(path), "bytes": size},
                        "rows_in": int(len(frame)), "rows_out": int(len(frame))}

            run_task("csv_vs_parquet", f"{dataset}_{fmt}_write", dataset, "pandas",
                     pandas_write, notes=f"pandas to_{fmt} of the real {dataset} rows")

            def spark_write(fmt=fmt, dataset=dataset):
                index = len(WRITE_SIZES.setdefault(("spark", dataset, fmt), []))
                target = SPARK_FORMATS / dataset / fmt / f"rep{index}"
                target.mkdir(parents=True, exist_ok=True)
                writer = spark_dfs[dataset].coalesce(1)
                if fmt == "csv":
                    (writer.write.mode("overwrite").option("header", True)
                     .option("dateFormat", "yyyy-MM-dd")
                     .option("timestampFormat", "yyyy-MM-dd'T'HH:mm:ss")
                     .csv(target.as_posix()))
                else:
                    writer.write.mode("overwrite").parquet(target.as_posix())
                footprint = spark_footprint(target)
                WRITE_SIZES[("spark", dataset, fmt)].append(footprint["bytes"])
                rows = int(len(frames[dataset]))
                return {"value": footprint, "rows_in": rows, "rows_out": rows}

            run_task("csv_vs_parquet", f"{dataset}_{fmt}_write", dataset, "spark",
                     spark_write, notes=f"Spark coalesce(1) write of the {dataset} rows")

        csv_path = FORMATS / dataset / "csv_rep4.csv"
        parquet_path = FORMATS / dataset / "parquet_rep4.parquet"

        csv_result = run_task("csv_vs_parquet", f"{dataset}_csv_read", dataset, "pandas",
                              lambda p=csv_path, d=dataset, k=kwargs:
                              pandas_read_csv_scalar(p, d, k),
                              notes="pd.read_csv with explicit dtype/date schema")
        parquet_result = run_task("csv_vs_parquet", f"{dataset}_parquet_read", dataset,
                                  "pandas", lambda p=parquet_path, d=dataset:
                                  pandas_read_parquet_scalar(p, d),
                                  notes="pd.read_parquet")
        QUALITY.append(compare_csv_parquet(dataset, csv_result["df"], parquet_result["df"]))
        save_checkpoint(f"fmt_{dataset}_csv__pandas", csv_result["scalar"])
        save_checkpoint(f"fmt_{dataset}_parquet__pandas", parquet_result["scalar"])

        schema = spark.read.parquet(parquet_path.as_posix()).schema
        spark_csv = run_task("csv_vs_parquet", f"{dataset}_csv_read", dataset, "spark",
                             lambda p=csv_path, d=dataset, s=schema:
                             spark_read_format_scalar(spark, p, "csv", d, s),
                             notes="Spark CSV read with the Parquet-derived schema")
        spark_parquet = run_task("csv_vs_parquet", f"{dataset}_parquet_read", dataset,
                                 "spark", lambda p=parquet_path, d=dataset:
                                 spark_read_format_scalar(spark, p, "parquet", d, None),
                                 notes="Spark Parquet read")
        save_checkpoint(f"fmt_{dataset}_csv__spark", spark_csv)
        save_checkpoint(f"fmt_{dataset}_parquet__spark", spark_parquet)

        LOGGER.info("format quality %s: %s", dataset,
                    {k: v for k, v in QUALITY[-1].items() if k != "dataset"})
        del csv_result, parquet_result, spark_csv, spark_parquet
        gc.collect()

    for dataset in list(spark_dfs):
        spark_dfs[dataset].unpersist()
    del spark_dfs
    gc.collect()


def _to_spark(spark, frame: pd.DataFrame):
    work = frame.copy()
    for column in work.columns:
        if pd.api.types.is_datetime64_any_dtype(work[column]):
            work[column] = work[column].astype("datetime64[us]")
    return spark.createDataFrame(work)


def run_partitioned(spark, frames: dict[str, pd.DataFrame]) -> None:
    from pyspark.sql import functions as F

    features_pdf = frames["features_all"]
    spark_features = _to_spark(spark, features_pdf).cache()
    spark_features.count()

    partition_path = PARTITIONED / "features_by_city"
    unpartitioned_path = PARTITIONED / "features_unpartitioned"

    def write_partitioned():
        (spark_features.write.mode("overwrite").partitionBy("City")
         .parquet(partition_path.as_posix()))
        return {"value": spark_footprint(partition_path), "rows_in": None, "rows_out": None}

    def write_unpartitioned():
        (spark_features.coalesce(1).write.mode("overwrite")
         .parquet(unpartitioned_path.as_posix()))
        return {"value": spark_footprint(unpartitioned_path), "rows_in": None, "rows_out": None}

    part_write = run_task("partitioned", "features_write", "features_all", "spark",
                          write_partitioned, reps=1, warmups=0,
                          notes="partitionBy City (6 partitions)")
    unpart_write = run_task("partitioned", "features_write_unpartitioned", "features_all",
                            "spark", write_unpartitioned, reps=1, warmups=0,
                            notes="coalesce(1), no partition columns")

    csv_path = FORMATS / "features_all" / "csv_rep4.csv"
    csv_kwargs = build_csv_read_kwargs(features_pdf)

    for filtered, city in (("all", None), ("Delhi", "Delhi")):
        pandas_partition = run_task(
            "partitioned", "features_read", "features_all", "pandas",
            lambda c=city: _pandas_read_partition(partition_path, c),
            detail=filtered,
            notes=f"pd.read_parquet(partitioned, filter={filtered})")
        spark_partition = run_task(
            "partitioned", "features_read", "features_all", "spark",
            lambda c=city: _spark_read_partition(spark, partition_path, c),
            detail=filtered,
            notes=f"Spark read partitioned parquet, City filter={filtered}")
        if filtered == "Delhi":
            save_checkpoint("partition_features_delhi__pandas", pandas_partition)
            save_checkpoint("partition_features_delhi__spark", spark_partition)

        run_task("partitioned", "features_read_unpartitioned", "features_all", "pandas",
                 lambda: _pandas_read_partition(unpartitioned_path, city),
                 detail=filtered, notes="single-file Parquet, pandas filter after read")
        run_task("partitioned", "features_read_unpartitioned", "features_all", "spark",
                 lambda c=city: _spark_read_partition(spark, unpartitioned_path, c),
                 detail=filtered, notes="single-file Parquet, Spark filter after read")

        run_task("partitioned", "features_csv_read", "features_all", "pandas",
                 lambda k=csv_kwargs, c=city: _pandas_read_csv_filter(csv_path, k, c),
                 detail=filtered, notes="CSV cannot prune; filter after full read")
        run_task("partitioned", "features_csv_read", "features_all", "spark",
                 lambda c=city: _spark_read_csv_filter(spark, csv_path, spark_features.schema, c),
                 detail=filtered, notes="CSV cannot prune; filter after full read")

    LOGGER.info("partitioned write: %s; unpartitioned: %s", part_write, unpart_write)
    spark_features.unpersist()
    del spark_features
    gc.collect()


def _pandas_read_partition(path: Path, city: str | None) -> dict:
    columns = ["City", "Date", "pm25_ugm3"]
    kwargs = {"columns": columns}
    if city is not None:
        kwargs["filters"] = [("City", "==", city)]
    frame = pd.read_parquet(path, **kwargs)
    scalar = {
        "rows": int(len(frame)),
        "pm25_sum": float(frame["pm25_ugm3"].sum()),
    }
    return {"value": scalar, "rows_in": int(len(frame)), "rows_out": scalar["rows"]}


def _spark_read_partition(spark, path: Path, city: str | None) -> dict:
    from pyspark.sql import functions as F

    frame = spark.read.parquet(path.as_posix()).select("City", "Date", "pm25_ugm3")
    if city is not None:
        frame = frame.filter(F.col("City") == city)
    row = frame.agg(F.count(F.lit(1)).alias("rows"),
                    F.sum("pm25_ugm3").alias("pm25_sum")).first()
    scalar = {"rows": int(row["rows"]), "pm25_sum": float(row["pm25_sum"])}
    return {"value": scalar, "rows_in": scalar["rows"], "rows_out": scalar["rows"]}


def _pandas_read_csv_filter(path: Path, kwargs: dict, city: str | None) -> dict:
    frame = pd.read_csv(path, **kwargs)
    if city is not None:
        frame = frame[frame["City"].astype("string") == city]
    scalar = {"rows": int(len(frame)),
              "pm25_sum": float(pd.to_numeric(frame["pm25_ugm3"], errors="coerce").sum())}
    return {"value": scalar, "rows_in": scalar["rows"], "rows_out": scalar["rows"]}


def _spark_read_csv_filter(spark, path: Path, schema, city: str | None) -> dict:
    from pyspark.sql import functions as F

    frame = (spark.read.option("header", True)
             .option("dateFormat", "yyyy-MM-dd")
             .option("timestampFormat", "yyyy-MM-dd'T'HH:mm:ss")
             .schema(schema).csv(path.as_posix())
             .select("City", "Date", "pm25_ugm3"))
    if city is not None:
        frame = frame.filter(F.col("City") == city)
    row = frame.agg(F.count(F.lit(1)).alias("rows"),
                    F.sum("pm25_ugm3").alias("pm25_sum")).first()
    scalar = {"rows": int(row["rows"]), "pm25_sum": float(row["pm25_sum"])}
    return {"value": scalar, "rows_in": scalar["rows"], "rows_out": scalar["rows"]}


# ---------------------------------------------------------------------------
# result tables
# ---------------------------------------------------------------------------
def build_format_table(aggregated: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for dataset in FORMAT_DATASETS:
        for fmt in ("csv", "parquet"):
            writers = ("pandas", "spark")
            for writer in writers:
                sizes = WRITE_SIZES.get((writer, dataset, fmt), [])
                write_stats = aggregated[(aggregated["experiment"] == "csv_vs_parquet")
                                         & (aggregated["task"] == f"{dataset}_{fmt}_write")
                                         & (aggregated["framework"] == writer)]
                write_median = float(write_stats["median_s"].iloc[0]) if len(write_stats) else None
                rows_written = int(write_stats["rows_out"].iloc[0]) if len(write_stats) else None
                readers = ("pandas", "spark") if writer == "pandas" else ("",)
                for reader in readers:
                    read_median = None
                    if reader:
                        read_stats = aggregated[(aggregated["experiment"] == "csv_vs_parquet")
                                                & (aggregated["task"] == f"{dataset}_{fmt}_read")
                                                & (aggregated["framework"] == reader)]
                        read_median = float(read_stats["median_s"].iloc[0]) if len(read_stats) else None
                    rows.append({
                        "dataset": dataset,
                        "layout": "single_file",
                        "format": fmt,
                        "writer": writer,
                        "reader": reader,
                        "filter": "",
                        "bytes": int(np.median(sizes)) if sizes else None,
                        "files": 1,
                        "rows": rows_written,
                        "write_median_s": write_median,
                        "read_median_s": read_median,
                        "notes": ("canonical pandas-written file also read by Spark"
                                  if writer == "pandas" else
                                  "Spark coalesce(1) output; sizes exclude _SUCCESS/.crc"),
                    })

    partition_sizes = spark_footprint(PARTITIONED / "features_by_city")
    unpartition_sizes = spark_footprint(PARTITIONED / "features_unpartitioned")
    csv_size = (FORMATS / "features_all" / "csv_rep4.csv").stat().st_size
    for filtered in ("all", "Delhi"):
        for reader in ("pandas", "spark"):
            for layout, task, path_size, files in (
                ("partitioned_parquet", "features_read", partition_sizes["bytes"], partition_sizes["files"]),
                ("unpartitioned_parquet", "features_read_unpartitioned", unpartition_sizes["bytes"], unpartition_sizes["files"]),
                ("single_csv", "features_csv_read", csv_size, 1),
            ):
                stats = aggregated[(aggregated["experiment"] == "partitioned")
                                   & (aggregated["task"] == task)
                                   & (aggregated["framework"] == reader)
                                   & (aggregated["detail"] == filtered)]
                if not len(stats):
                    continue
                rows.append({
                    "dataset": "features_all",
                    "layout": layout,
                    "format": "csv" if layout == "single_csv" else "parquet",
                    "writer": "spark" if layout.startswith(("partitioned", "unpartitioned")) else "pandas",
                    "reader": reader,
                    "filter": filtered,
                    "bytes": int(path_size),
                    "files": int(files),
                    "rows": int(stats["rows_out"].iloc[0]),
                    "write_median_s": None,
                    "read_median_s": float(stats["median_s"].iloc[0]),
                    "notes": ("partitioned by City; City=Delhi filter prunes to one partition"
                              if layout == "partitioned_parquet" and filtered == "Delhi"
                              else "real features table, subset by City after read"),
                })
    return pd.DataFrame(rows)


def build_benchmark_table(aggregated: pd.DataFrame) -> pd.DataFrame:
    rows = []
    scaling = aggregated[aggregated["experiment"] == "scaling"]
    for years, _, _ in SLICES:
        label = str(years)
        left = scaling[(scaling["slice_years"] == label) & (scaling["framework"] == "pandas")]
        right = scaling[(scaling["slice_years"] == label) & (scaling["framework"] == "spark")]
        if not len(left) or not len(right):
            continue
        pandas_median = float(left["median_s"].iloc[0])
        spark_median = float(right["median_s"].iloc[0])
        memory_pandas = SCALING_MEMORY.get((label, "pandas"), {})
        memory_spark = SCALING_MEMORY.get((label, "spark"), {})
        rows.append({
            "slice_years": years,
            "period": f"2015-{2014 + years}",
            "fire_rows": int(left["rows_in"].iloc[0]),
            "pandas_median_s": pandas_median,
            "spark_median_s": spark_median,
            "pandas_cold_s": float(left["cold_s"].iloc[0]),
            "spark_cold_s": float(right["cold_s"].iloc[0]),
            "pandas_over_spark_ratio": pandas_median / spark_median,
            "measured_faster": "spark" if spark_median < pandas_median else "pandas",
            "pandas_process_peak_bytes": (memory_pandas.get("process") or {}).get("peak_working_set_bytes"),
            "spark_jvm_heap_used_bytes": (memory_spark.get("jvm_heap") or {}).get("heap_used_bytes"),
            "spark_jvm_peak_bytes": (memory_spark.get("jvm_rss") or {}).get("peak_working_set_bytes"),
            "output_rows": int(left["rows_out"].iloc[0]),
            "notes": "local[4]; median of 3 timed runs after a warm-up; cold column is the first in-process run",
        })
    return pd.DataFrame(rows)


def make_figures(aggregated: pd.DataFrame, benchmark: pd.DataFrame,
                 formats: pd.DataFrame) -> list[str]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    paths = []

    scaling = aggregated[(aggregated["experiment"] == "scaling")
                         & (aggregated["task"] == "fires_to_city_day")]
    fig, axis = plt.subplots(figsize=(7.2, 4.6))
    for framework in ("pandas", "spark"):
        subset = scaling[scaling["framework"] == framework].sort_values("rows_in")
        if not len(subset):
            continue
        axis.errorbar(subset["rows_in"], subset["median_s"],
                      yerr=[subset["median_s"] - subset["min_s"],
                            subset["max_s"] - subset["median_s"]],
                      marker="o", capsize=3, label=framework)
    axis.set_xscale("log")
    axis.set_yscale("log")
    axis.set_xlabel("fire detections read (rows)")
    axis.set_ylabel("wall-clock seconds (median of 3, min-max bars)")
    axis.set_title("Stage 6: fire-to-city-day job vs input size (local[4])")
    axis.grid(True, which="both", alpha=0.3)
    axis.legend()
    paths.append(str(save_figure(fig, FIGURES / "stage6_benchmark_time_vs_size.png")["path"]))
    plt.close(fig)

    reads = aggregated[aggregated["experiment"] == "read"]
    datasets = sorted(reads["dataset"].unique())
    fig, axis = plt.subplots(figsize=(8.0, 4.6))
    width = 0.38
    positions = np.arange(len(datasets))
    for offset, framework in zip((-width / 2, width / 2), ("pandas", "spark")):
        values = []
        for dataset in datasets:
            cell = reads[(reads["dataset"] == dataset) & (reads["framework"] == framework)]
            values.append(float(cell["median_s"].iloc[0]) if len(cell) else np.nan)
        axis.bar(positions + offset, values, width=width, label=framework)
    axis.set_yscale("log")
    axis.set_xticks(positions)
    axis.set_xticklabels(datasets, rotation=20, ha="right")
    axis.set_ylabel("median read seconds (log)")
    axis.set_title("Stage 6: full-table read time by dataset")
    axis.grid(True, axis="y", alpha=0.3)
    axis.legend()
    paths.append(str(save_figure(fig, FIGURES / "stage6_benchmark_read_times.png")["path"]))
    plt.close(fig)

    operations = aggregated[aggregated["experiment"].isin(["aggregate", "filter", "join"])]
    tasks = sorted(operations["task"].unique())
    fig, axes = plt.subplots(1, len(tasks), figsize=(max(10.0, 3.0 * len(tasks)), 4.4),
                             sharey=True)
    if len(tasks) == 1:
        axes = [axes]
    for axis, task in zip(axes, tasks):
        cell = operations[operations["task"] == task]
        values = []
        for framework in ("pandas", "spark"):
            row = cell[cell["framework"] == framework]
            values.append(float(row["median_s"].iloc[0]) if len(row) else np.nan)
        axis.bar(["pandas", "spark"], values, color=["#4C72B0", "#DD8452"])
        axis.set_yscale("log")
        axis.set_title(task, fontsize=9)
        axis.grid(True, axis="y", alpha=0.3)
        axis.tick_params(axis="x", labelrotation=20)
    axes[0].set_ylabel("median seconds (log)")
    fig.suptitle("Stage 6: in-memory compute tasks (cached/in-memory inputs)")
    fig.tight_layout()
    paths.append(str(save_figure(fig, FIGURES / "stage6_benchmark_operations.png")["path"]))
    plt.close(fig)

    size_rows = formats[(formats["layout"] == "single_file")
                        & (formats["writer"] == "pandas")]
    size_datasets = list(dict.fromkeys(size_rows["dataset"]))
    fig, axis = plt.subplots(figsize=(7.4, 4.6))
    index = np.arange(len(size_datasets))
    csv_sizes = []
    parquet_sizes = []
    for dataset in size_datasets:
        csv_cell = size_rows[(size_rows["dataset"] == dataset)
                             & (size_rows["format"] == "csv")]
        parquet_cell = size_rows[(size_rows["dataset"] == dataset)
                                 & (size_rows["format"] == "parquet")]
        csv_sizes.append(float(csv_cell["bytes"].iloc[0]) / 1e6 if len(csv_cell) else np.nan)
        parquet_sizes.append(float(parquet_cell["bytes"].iloc[0]) / 1e6
                             if len(parquet_cell) else np.nan)
    axis.bar(index - 0.2, csv_sizes, width=0.4, label="CSV")
    axis.bar(index + 0.2, parquet_sizes, width=0.4, label="Parquet")
    axis.set_xticks(index)
    axis.set_xticklabels(size_datasets, rotation=15)
    axis.set_ylabel("file size (MB)")
    axis.set_title("Stage 6: CSV vs Parquet file size on the same rows")
    axis.grid(True, axis="y", alpha=0.3)
    axis.legend()
    paths.append(str(save_figure(fig, FIGURES / "stage6_benchmark_csv_vs_parquet_size.png")["path"]))
    plt.close(fig)

    read_rows = formats[(formats["layout"] == "single_file") & formats["read_median_s"].notna()]
    labels = sorted(read_rows["dataset"].unique())
    fig, axis = plt.subplots(figsize=(8.0, 4.6))
    positions = np.arange(len(labels))
    width = 0.2
    for offset, (fmt, reader) in zip((-1.5, -0.5, 0.5, 1.5),
                                     (("csv", "pandas"), ("parquet", "pandas"),
                                      ("csv", "spark"), ("parquet", "spark"))):
        values = []
        for dataset in labels:
            cell = read_rows[(read_rows["dataset"] == dataset)
                             & (read_rows["format"] == fmt)
                             & (read_rows["reader"] == reader)]
            values.append(float(cell["read_median_s"].iloc[0]) if len(cell) else np.nan)
        axis.bar(positions + offset * width, values, width=width,
                 label=f"{fmt}/{reader}")
    axis.set_yscale("log")
    axis.set_xticks(positions)
    axis.set_xticklabels(labels)
    axis.set_ylabel("median read seconds (log)")
    axis.set_title("Stage 6: CSV vs Parquet read time")
    axis.grid(True, axis="y", alpha=0.3)
    axis.legend(fontsize=8)
    paths.append(str(save_figure(fig, FIGURES / "stage6_benchmark_csv_vs_parquet_read.png")["path"]))
    plt.close(fig)
    return paths


# ---------------------------------------------------------------------------
# environment / config / summary
# ---------------------------------------------------------------------------
def package_versions() -> dict:
    import matplotlib
    import pyarrow
    import pyspark
    return {
        "python": sys.version.split()[0],
        "pandas": pd.__version__,
        "numpy": np.__version__,
        "pyarrow": pyarrow.__version__,
        "matplotlib": matplotlib.__version__,
        "pyspark": pyspark.__version__,
    }


def java_version() -> dict:
    result = {"java_home": os.environ.get("JAVA_HOME")}
    try:
        completed = subprocess.run(["java", "-version"], capture_output=True,
                                   text=True, timeout=60)
        result["version_output"] = (completed.stderr or completed.stdout).strip()
        result["exit_code"] = completed.returncode
    except Exception as exc:  # pragma: no cover - environment dependent
        result["version_output"] = f"java -version failed: {exc}"
        result["exit_code"] = None
    return result


def environment_payload(spark) -> dict:
    memory = None
    try:
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]
        status = MEMORYSTATUSEX()
        status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
        memory = {"total_phys_bytes": int(status.ullTotalPhys),
                  "avail_phys_bytes": int(status.ullAvailPhys)}
    except Exception:
        memory = None
    conf_raw = spark.conf.getAll
    conf = conf_raw() if callable(conf_raw) else conf_raw
    wanted = {key: value for key, value in conf.items()
              if key.startswith(("spark.master", "spark.app.name", "spark.driver",
                                 "spark.executor", "spark.sql.shuffle",
                                 "spark.sql.session.timeZone",
                                 "spark.sql.ansi", "spark.sql.parquet",
                                 "spark.ui", "spark.default.parallelism",
                                 "spark.sql.adaptive"))}
    return {
        "captured_at": now_iso(),
        "platform": platform.platform(),
        "os_version": platform.version(),
        "machine": platform.machine(),
        "cpu": {"logical": os.cpu_count(), "processor": platform.processor()},
        "ram": memory,
        "disk_free_bytes": int(shutil.disk_usage(PROJECT_ROOT).free),
        "packages": package_versions(),
        "java": java_version(),
        "spark": {
            "version": spark.version,
            "master": spark.sparkContext.master,
            "default_parallelism": int(spark.sparkContext.defaultParallelism),
            "conf": wanted,
        },
        "psutil_installed": False,
        "memory_note": "pandas deep bytes and JVM heap/working-set; no external memory profiler",
    }


def config_payload() -> dict:
    return {
        "created_at": now_iso(),
        "project_root": str(PROJECT_ROOT),
        "protocol": {
            "reps": REPS,
            "warmups": WARMUPS,
            "cold_definition": "first read in this process; OS page cache is not purged (no admin)",
            "cache_rule": "scalability reads from Parquet in both frameworks; only pure-compute and write tasks use in-memory/cached inputs",
            "spark_master": config.SPARK_MASTER,
            "spark_shuffle_partitions": config.SPARK_SHUFFLE_PARTITIONS,
            "spark_driver_memory": SPARK_EXTRA["spark.driver.memory"],
            "radius_km": RADIUS_KM,
            "earth_radius_km": EARTH_RADIUS_KM,
            "pm25_standard_24h_ugm3": config.PM25_STANDARD_24H_UGM3,
            "cities": {city: [float(lat), float(lon)]
                       for city, (lat, lon) in config.CITIES.items()},
            "format_parquet_timestamp_precision": "microseconds; Spark 4.3 cannot read TIMESTAMP(NANOS)",
            "equivalence_atol": 1e-6,
            "equivalence_rtol": 1e-9,
        },
        "slices": [{"years": years, "start": str(start), "end": str(end)}
                   for years, start, end in SLICES],
        "datasets": {name: str(Path(path)) for name, path in DATASETS.items()},
        "format_datasets": list(FORMAT_DATASETS),
        "paths": {
            "benchmark_data": str(BENCH_DATA),
            "benchmark_results": str(BENCH_RESULTS),
            "checkpoints": str(CHECKPOINTS),
            "formats": str(FORMATS),
            "spark_formats": str(SPARK_FORMATS),
            "benchmark_csv": str(config.BENCHMARK_PATH),
            "figures": str(FIGURES),
        },
        "known_limits": [
            "local[4] single machine; no cluster or distributed-memory claim",
            "Spark write sizes exclude _SUCCESS and .crc files; single-table writes are coalesced(1)",
            "CSV reads use an explicit schema derived from Parquet; CSV alone does not store dtypes",
            "timings are wall-clock and vary with OS cache, background load and JVM warm-up",
        ],
    }


def _records_json(frame: pd.DataFrame) -> list[dict]:
    return json.loads(frame.to_json(orient="records"))


def build_summary(aggregated: pd.DataFrame, benchmark: pd.DataFrame,
                  formats: pd.DataFrame, equivalence: pd.DataFrame,
                  hashes_before: dict, hashes_after: dict,
                  figures: list[str], started: float) -> dict:
    def rows_for(experiment: str) -> list[dict]:
        subset = aggregated[aggregated["experiment"] == experiment]
        output = []
        for (task, dataset), cell in subset.groupby(["task", "dataset"]):
            left = cell[cell["framework"] == "pandas"]
            right = cell[cell["framework"] == "spark"]
            if not len(left) or not len(right):
                continue
            pandas_median = float(left["median_s"].iloc[0])
            spark_median = float(right["median_s"].iloc[0])
            output.append({
                "task": task,
                "dataset": dataset,
                "pandas_median_s": pandas_median,
                "spark_median_s": spark_median,
                "pandas_over_spark_ratio": pandas_median / spark_median if spark_median else None,
                "measured_faster": "spark" if spark_median < pandas_median else "pandas",
            })
        return output

    changed = sorted(key for key in set(hashes_before) | set(hashes_after)
                     if hashes_before.get(key) != hashes_after.get(key))
    summary = {
        "generated_at": now_iso(),
        "runtime_seconds": time.perf_counter() - started,
        "environment": "see environment.json",
        "config": "see config.json",
        "input_rows": INPUT_ROWS,
        "scaling": _records_json(benchmark),
        "read": rows_for("read"),
        "aggregate": rows_for("aggregate"),
        "filter": rows_for("filter"),
        "join": rows_for("join"),
        "csv_vs_parquet": _records_json(formats),
        "equivalence": {
            "pairs": int(len(equivalence)),
            "passed": int(equivalence["ok"].sum()) if len(equivalence) else 0,
            "failed_tasks": equivalence.loc[~equivalence["ok"], "task"].tolist()
            if len(equivalence) else [],
        },
        "earlier_artifacts": {
            "files_hashed": len(hashes_before),
            "changed_files": changed,
            "unchanged": not changed,
        },
        "figures": figures,
        "caveats": [
            "All numbers describe one Windows 11 laptop in local[4] Spark mode.",
            "Pandas is eager and Spark is lazy, so every Spark job ends in an action (count/agg/toPandas).",
            "Cold timings are first-in-process, not guaranteed disk-cold: the OS page cache was not purged.",
            "Warm timings may benefit from the OS page cache in both frameworks; cached Spark DataFrames are used only where stated.",
            "Spark memory is the JVM heap after caching/persist; pandas memory is DataFrame deep bytes. Neither is a sampled peak.",
            "Small pandas jobs include Python/NumPy call overhead; Spark jobs include Catalyst planning and task scheduling.",
            "CSV requires an explicit schema to round-trip dtypes; Parquet stores them, which is part of the measured difference.",
            "These measurements cannot be used to claim cluster-scale performance.",
        ],
    }
    return summary


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def main() -> None:
    ensure_dirs()
    setup_logging()
    started = time.perf_counter()
    LOGGER.info("Stage 6 benchmark starting; results -> %s", BENCH_RESULTS)

    hashes_before = earlier_hashes()
    LOGGER.info("hashed %s earlier files before the benchmark", len(hashes_before))
    write_json(BENCH_RESULTS / "earlier_hashes_before.json",
               {"captured_at": now_iso(), "files": hashes_before})
    config_info = write_json(BENCH_RESULTS / "config.json", config_payload())
    LOGGER.info("config written: %s", config_info["path"])

    spark = get_spark("stage6_benchmark", extra_config=SPARK_EXTRA)
    environment = environment_payload(spark)
    write_json(BENCH_RESULTS / "environment.json", environment)
    LOGGER.info("environment: %s", environment["platform"])

    try:
        run_read_benchmark(spark)

        pandas_tables = load_pandas_tables()
        spark_tables = load_spark_tables(spark)
        run_aggregates(pandas_tables, spark_tables)
        run_filters(pandas_tables, spark_tables)
        run_join(pandas_tables, spark_tables)

        for frame in spark_tables.values():
            frame.unpersist()
        del pandas_tables, spark_tables
        gc.collect()

        run_scaling(spark)

        frames = format_frames()
        run_csv_vs_parquet(spark, frames)
        run_partitioned(spark, frames)
        del frames
        gc.collect()
    finally:
        raw_frame = pd.DataFrame(RAW)
        write_csv(raw_frame, BENCH_RESULTS / "raw_timings.csv")
        LOGGER.info("raw timings saved (%s rows)", len(raw_frame))
        spark.stop()

    aggregated = build_aggregated(RAW)
    write_csv(aggregated, BENCH_RESULTS / "aggregated.csv")
    write_csv(pd.DataFrame(MEMORY), BENCH_RESULTS / "memory.csv")
    write_csv(pd.DataFrame(QUALITY), BENCH_RESULTS / "csv_vs_parquet_quality.csv")

    formats = build_format_table(aggregated)
    write_csv(formats, BENCH_RESULTS / "csv_vs_parquet.csv")
    benchmark = build_benchmark_table(aggregated)
    write_csv(benchmark, config.BENCHMARK_PATH)
    write_csv(benchmark, BENCH_RESULTS / "benchmark_scaling.csv")

    equivalence = compare_all_checkpoints()

    figures = make_figures(aggregated, benchmark, formats)

    hashes_after = earlier_hashes()
    write_json(BENCH_RESULTS / "earlier_hashes_after.json",
               {"captured_at": now_iso(), "files": hashes_after})
    changed = sorted(key for key in set(hashes_before) | set(hashes_after)
                     if hashes_before.get(key) != hashes_after.get(key))
    write_json(BENCH_RESULTS / "input_hashes.json",
               {"before": "earlier_hashes_before.json",
                "after": "earlier_hashes_after.json",
                "changed_files": changed})
    if changed:
        raise SystemExit(f"earlier artifacts changed during the benchmark: {changed[:10]}")

    summary = build_summary(aggregated, benchmark, formats, equivalence,
                            hashes_before, hashes_after, figures, started)
    write_json(BENCH_RESULTS / "summary.json", summary)

    LOGGER.info("scaling table:\n%s", benchmark.to_string(index=False))
    LOGGER.info("Stage 6 benchmark finished in %.1f s", time.perf_counter() - started)
    print("\nBenchmark tables written to", BENCH_RESULTS)
    print(benchmark.to_string(index=False))


if __name__ == "__main__":
    main()
