"""Independent verifier for the Stage 6 Spark-vs-Pandas benchmark.

Deliberately imports nothing from `src`: every expected number is recomputed
from the processed Parquet tables with plain pandas/NumPy, or re-derived from
the raw timing records. Checks:

 1. every earlier raw/processed/model/result file has the same SHA-256 as the
    producer's before/after snapshots (no earlier output was modified),
 2. input row counts match what the producer recorded and what is on disk,
 3. cold/warm-up/timed repetition counts and median/min/max arithmetic,
 4. the pandas and Spark checkpoint outputs both match an independent pandas
    recomputation of the same task,
 5. CSV/Parquet copies preserve rows, nulls, numbers and dates, and the
    Parquet timestamps are microsecond-compatible with Spark,
 6. every file-size and write/read median in csv_vs_parquet.csv and
    results/benchmark.csv is consistent with the files and timings on disk,
 7. the summary states only what the saved tables support.

Writes results/benchmark/verification.json and prints every check.

Run:  python scripts/verify_stage6_benchmark.py
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import math
import os
import shutil
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
BENCH = RESULTS / "benchmark"
BENCH_DATA = ROOT / "data" / "benchmark"
LOGS = BENCH / "logs"

CHECKS: list[dict] = []
FAILURES: list[str] = []
LOG = logging.getLogger("stage6_verify")
T0 = time.perf_counter()


def setup_logging() -> None:
    LOGS.mkdir(parents=True, exist_ok=True)
    handler_file = logging.FileHandler(LOGS / "verification.log", mode="w", encoding="utf-8")
    handler_stdout = logging.StreamHandler(sys.stdout)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    handler_file.setFormatter(fmt)
    handler_stdout.setFormatter(fmt)
    LOG.setLevel(logging.INFO)
    LOG.addHandler(handler_file)
    LOG.addHandler(handler_stdout)
    LOG.propagate = False


def check(name: str, ok: bool, details: str = "") -> bool:
    CHECKS.append({"check": name, "ok": bool(ok), "details": details})
    if not ok:
        FAILURES.append(name)
        LOG.error("FAIL %s :: %s", name, details)
    else:
        LOG.info("PASS %s", name)
    return bool(ok)


def load_json(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_csv(path: Path) -> pd.DataFrame:
    key_columns = ("slice_years", "detail", "notes", "reader")
    dtypes = {column: "string" for column in key_columns}
    frame = pd.read_csv(path, dtype=dtypes)
    for column in key_columns:
        if column in frame.columns:
            frame[column] = frame[column].fillna("")
    return frame


def series_kind(series: pd.Series) -> str:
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


def compare_frames(left: pd.DataFrame, right: pd.DataFrame,
                   atol: float = 1e-6, rtol: float = 1e-9) -> tuple[bool, float, str]:
    if list(left.columns) != list(right.columns):
        if set(left.columns) == set(right.columns):
            right = right.reindex(columns=list(left.columns))
        else:
            return False, math.inf, "columns differ"
    if len(left) != len(right):
        return False, math.inf, f"row count {len(left)} != {len(right)}"
    max_diff = 0.0
    bad: list[str] = []
    for column in left.columns:
        a = left[column].reset_index(drop=True)
        b = right[column].reset_index(drop=True)
        kind_a, kind_b = series_kind(a), series_kind(b)
        if kind_a != kind_b:
            bad.append(f"{column}:{kind_a}!={kind_b}")
            continue
        if kind_a in ("int", "float"):
            af = a.astype("float64")
            bf = b.astype("float64")
            if int((af.isna() != bf.isna()).sum()):
                bad.append(f"{column}:null")
                continue
            diff = (af - bf).abs().max()
            diff = 0.0 if pd.isna(diff) else float(diff)
            max_diff = max(max_diff, diff)
            scale = max(1.0, float(af.abs().max() or 0.0))
            if diff > atol + rtol * scale:
                bad.append(f"{column}:diff={diff:.3e}")
        elif kind_a == "date":
            ad = pd.to_datetime(a, errors="coerce")
            bd = pd.to_datetime(b, errors="coerce")
            same = ad.eq(bd) | (ad.isna() & bd.isna())
            if not bool(same.all()):
                bad.append(f"{column}:date")
        elif kind_a == "bool":
            ab = a.astype("boolean")
            bb = b.astype("boolean")
            same = ab.eq(bb) | (ab.isna() & bb.isna())
            if not bool(same.all()):
                bad.append(f"{column}:bool")
        else:
            asr = a.astype("string").fillna("<NA>")
            bsr = b.astype("string").fillna("<NA>")
            if not bool(asr.eq(bsr).all()):
                bad.append(f"{column}:str")
    return not bad, max_diff, ",".join(bad)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def skip_earlier(rel: str) -> bool:
    return (
        "results/benchmark" in rel
        or rel.endswith("results/benchmark.csv")
        or "stage6_" in rel
        or "__previous" in rel
        or "__pre_stage5" in rel
    )


def current_earlier_hashes() -> dict[str, str]:
    combined: dict[str, str] = {}
    for root in (ROOT / "data" / "raw", ROOT / "data" / "processed",
                 ROOT / "models", RESULTS):
        if not root.exists():
            continue
        for path in sorted(Path(root).rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(ROOT).as_posix()
            if skip_earlier(rel):
                continue
            combined[rel] = file_sha256(path)
    return combined


def spark_footprint(path: Path) -> dict:
    files = [p for p in Path(path).rglob("*")
             if p.is_file() and p.name != "_SUCCESS" and not p.name.endswith(".crc")]
    return {"files": len(files), "bytes": sum(p.stat().st_size for p in files)}


# ---------------------------------------------------------------------------
# independent recomputations
# ---------------------------------------------------------------------------
def recompute_city_fire_aggregate(fires: pd.DataFrame, cities: dict,
                                  radius: float, earth_radius: float) -> pd.DataFrame:
    lat = np.radians(fires["latitude"].to_numpy(dtype="float64"))
    lon = fires["longitude"].to_numpy(dtype="float64")
    dates = fires["date_ist"].to_numpy()
    frp = fires["frp"].to_numpy(dtype="float64")
    parts = []
    for city, (city_lat, city_lon) in cities.items():
        city_lat_rad = math.radians(city_lat)
        dlat = lat - city_lat_rad
        dlon = np.radians(lon - city_lon)
        a = (np.sin(dlat / 2.0) ** 2
             + math.cos(city_lat_rad) * np.cos(lat) * np.sin(dlon / 2.0) ** 2)
        distance = 2.0 * earth_radius * np.arcsin(np.sqrt(np.minimum(a, 1.0)))
        mask = distance <= radius
        if mask.any():
            parts.append(pd.DataFrame({"City": city, "date_ist": dates[mask],
                                       "frp": frp[mask]}))
    combined = pd.concat(parts, ignore_index=True)
    out = (combined.groupby(["City", "date_ist"], as_index=False)
           .agg(fires_within_300km=("frp", "size"),
                frp_sum_300km=("frp", "sum"),
                frp_max_300km=("frp", "max")))
    out["date_ist"] = pd.to_datetime(out["date_ist"]).dt.strftime("%Y-%m-%d")
    return out.sort_values(["City", "date_ist"]).reset_index(drop=True)


def recompute_scaling(fires_path: Path, start: date, end: date,
                      cities: dict, radius: float, earth_radius: float) -> pd.DataFrame:
    fires = pd.read_parquet(
        fires_path, columns=["date_ist", "latitude", "longitude", "frp"],
        filters=[("date_ist", ">=", start), ("date_ist", "<=", end)])
    return recompute_city_fire_aggregate(fires, cities, radius, earth_radius)


def recompute_fires_by_date(fires_path: Path) -> pd.DataFrame:
    fires = pd.read_parquet(fires_path, columns=["date_ist", "frp"])
    fires["date_ist"] = pd.to_datetime(fires["date_ist"])
    out = (fires.groupby("date_ist", as_index=False)
           .agg(fires=("frp", "size"), frp_sum=("frp", "sum"),
                frp_mean=("frp", "mean")))
    out["date_ist"] = out["date_ist"].dt.strftime("%Y-%m-%d")
    return out.sort_values("date_ist").reset_index(drop=True)


def recompute_aqi_city_month(aqi_path: Path, standard: float) -> pd.DataFrame:
    aqi = pd.read_parquet(aqi_path, columns=["City", "Date", "PM2.5"])
    aqi["Date"] = pd.to_datetime(aqi["Date"])
    aqi["year"] = aqi["Date"].dt.year
    aqi["month"] = aqi["Date"].dt.month
    aqi["exceed"] = (aqi["PM2.5"] > standard).astype("int64")
    out = (aqi.groupby(["City", "year", "month"], as_index=False)
           .agg(days=("PM2.5", "size"), pm25_mean=("PM2.5", "mean"),
                pm25_max=("PM2.5", "max"), exceed_days=("exceed", "sum")))
    return out.sort_values(["City", "year", "month"]).reset_index(drop=True)


def recompute_weather_city_day(weather_path: Path) -> pd.DataFrame:
    weather = pd.read_parquet(
        weather_path,
        columns=["City", "date_local", "temperature_2m", "relative_humidity_2m",
                 "wind_speed_10m", "precipitation"])
    weather["date_local"] = pd.to_datetime(weather["date_local"])
    out = (weather.groupby(["City", "date_local"], as_index=False)
           .agg(hours=("temperature_2m", "size"),
                temp_mean=("temperature_2m", "mean"),
                rh_mean=("relative_humidity_2m", "mean"),
                wind_mean=("wind_speed_10m", "mean"),
                precip_sum=("precipitation", "sum")))
    out["date_local"] = out["date_local"].dt.strftime("%Y-%m-%d")
    return out.sort_values(["City", "date_local"]).reset_index(drop=True)


def recompute_features_city_month(features_path: Path) -> pd.DataFrame:
    features = pd.read_parquet(
        features_path,
        columns=["City", "Date", "pm25_ugm3", "fires_total_300km",
                 "frp_total_300km_sum"])
    features["Date"] = pd.to_datetime(features["Date"])
    features["year"] = features["Date"].dt.year
    features["month"] = features["Date"].dt.month
    out = (features.groupby(["City", "year", "month"], as_index=False)
           .agg(days=("pm25_ugm3", "size"), pm25_mean=("pm25_ugm3", "mean"),
                fires_mean=("fires_total_300km", "mean"),
                frp_sum=("frp_total_300km_sum", "sum")))
    return out.sort_values(["City", "year", "month"]).reset_index(drop=True)


def recompute_filter_fires(fires_path: Path) -> dict:
    fires = pd.read_parquet(fires_path, columns=["date_ist", "frp", "confidence"])
    fires["date_ist"] = pd.to_datetime(fires["date_ist"])
    mask = (fires["date_ist"].dt.year == 2019) & (fires["frp"] >= 1.0)
    sub = fires.loc[mask, ["frp", "confidence"]]
    return {"rows": int(len(sub)), "frp_sum": float(sub["frp"].sum()),
            "frp_mean": float(sub["frp"].mean()),
            "high_confidence_rows": int((sub["confidence"] == "H").sum())}


def recompute_filter_features(features_path: Path, standard: float) -> dict:
    features = pd.read_parquet(
        features_path, columns=["City", "Date", "pm25_ugm3", "wind_speed_mean_kmh"])
    features["Date"] = pd.to_datetime(features["Date"])
    mask = (features["Date"].dt.month.isin([10, 11, 12, 1])
            & (features["pm25_ugm3"] > standard)
            & (features["wind_speed_mean_kmh"] < 10.0))
    sub = features.loc[mask, ["pm25_ugm3"]]
    return {"rows": int(len(sub)), "pm25_mean": float(sub["pm25_ugm3"].mean()),
            "pm25_sum": float(sub["pm25_ugm3"].sum())}


def recompute_join(weather_path: Path, aqi_path: Path) -> dict:
    daily = recompute_weather_city_day(weather_path)
    daily["date_local"] = pd.to_datetime(daily["date_local"])
    aqi = pd.read_parquet(aqi_path, columns=["City", "Date", "PM2.5"])
    aqi["Date"] = pd.to_datetime(aqi["Date"])
    merged = daily.merge(aqi, left_on=["City", "date_local"],
                         right_on=["City", "Date"], how="inner")
    return {"rows": int(len(merged)),
            "pm25_mean": float(merged["PM2.5"].mean()),
            "temp_mean": float(merged["temp_mean"].mean()),
            "precip_sum": float(merged["precip_sum"].sum())}


# ---------------------------------------------------------------------------
# format helpers
# ---------------------------------------------------------------------------
FORMAT_SCALARS = {
    "fires_2019": ("date_ist", "frp"),
    "aqi_all": ("Date", "PM2.5"),
    "features_all": ("Date", "pm25_ugm3"),
}


def csv_read_kwargs(frame: pd.DataFrame) -> dict:
    parse_dates: list[str] = []
    dtype: dict[str, str] = {}
    for column in frame.columns:
        kind = series_kind(frame[column])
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


def format_scalar(frame: pd.DataFrame, dataset: str) -> dict:
    date_column, numeric_column = FORMAT_SCALARS[dataset]
    dates = pd.to_datetime(frame[date_column], errors="coerce")
    numeric = pd.to_numeric(frame[numeric_column], errors="coerce")
    return {"rows": int(len(frame)),
            "nonnull_dates": int(dates.notna().sum()),
            "numeric_sum": float(numeric.sum())}


def quality_check(dataset: str, csv_frame: pd.DataFrame,
                  parquet_frame: pd.DataFrame) -> dict:
    out = {"rows_csv": int(len(csv_frame)), "rows_parquet": int(len(parquet_frame)),
           "null_count_mismatches": 0, "numeric_max_abs_diff": 0.0,
           "date_mismatches": 0, "string_mismatches": 0,
           "boolean_mismatches": 0}
    for column in csv_frame.columns:
        left = csv_frame[column].reset_index(drop=True)
        right = parquet_frame[column].reset_index(drop=True)
        kind = series_kind(right)
        out["null_count_mismatches"] += int(left.isna().sum() != right.isna().sum())
        if kind == "date":
            lf = pd.to_datetime(left, errors="coerce")
            rf = pd.to_datetime(right, errors="coerce")
            out["date_mismatches"] += int((~(lf.eq(rf) | (lf.isna() & rf.isna()))).sum())
        elif kind == "bool":
            lf = left.astype("boolean")
            rf = right.astype("boolean")
            out["boolean_mismatches"] += int((~(lf.eq(rf) | (lf.isna() & rf.isna()))).sum())
        elif kind in ("int", "float"):
            lf = left.astype("float64")
            rf = right.astype("float64")
            out["null_count_mismatches"] += int((lf.isna() != rf.isna()).sum())
            diff = (lf - rf).abs().max()
            if not pd.isna(diff):
                out["numeric_max_abs_diff"] = max(out["numeric_max_abs_diff"], float(diff))
        else:
            lf = left.astype("string").fillna("<NA>")
            rf = right.astype("string").fillna("<NA>")
            out["string_mismatches"] += int((~lf.eq(rf)).sum())
    return out


# ---------------------------------------------------------------------------
# checks
# ---------------------------------------------------------------------------
def check_earlier_unchanged() -> None:
    before = load_json(BENCH / "earlier_hashes_before.json")["files"]
    after = load_json(BENCH / "earlier_hashes_after.json")["files"]
    check("earlier_hashes_before_after_equal", before == after,
          f"{len(before)} vs {len(after)} files")
    current = current_earlier_hashes()
    check("earlier_hashes_current_equal_before", current == before,
          f"current {len(current)} files; changed="
          f"{sorted(k for k in set(current) | set(before) if current.get(k) != before.get(k))[:5]}")
    check("earlier_artifacts_count", len(before) > 3000, f"{len(before)} files hashed")
    check("raw_dir_hashed", any(k.startswith("data/raw/") for k in before), "raw data present")
    check("processed_dir_hashed", any(k.startswith("data/processed/") for k in before),
          "processed Parquet present")


def check_inputs(config: dict, summary: dict) -> dict[str, int]:
    counts = {}
    expected = {"fires_all": 1246402, "aqi_all": 8336, "weather_all": 315648,
                "features_all": 13152, "forecasting_a_operational": 7819}
    import pyarrow.dataset as ds

    for name, path in config["datasets"].items():
        first_column = ds.dataset(path).schema.names[0]
        frame = pd.read_parquet(path, columns=[first_column])
        counts[name] = int(len(frame))
        check(f"input_rows_{name}", counts[name] == expected[name],
              f"{counts[name]} on disk, expected {expected[name]}")
        check(f"summary_input_rows_{name}",
              int(summary["input_rows"].get(name, -1)) == counts[name],
              f"summary={summary['input_rows'].get(name)}")
    return counts


def check_timings(config: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    raw = load_csv(BENCH / "raw_timings.csv")
    agg = load_csv(BENCH / "aggregated.csv")
    reps = int(config["protocol"]["reps"])
    warmups = int(config["protocol"]["warmups"])
    keys = ["experiment", "task", "dataset", "slice_years", "detail", "framework"]
    phase_ok = True
    details = []
    for key, group in raw.groupby(keys, dropna=False):
        cold = group[group["phase"] == "cold"]
        warm = group[group["phase"] == "warmup"]
        timed = group[group["phase"] == "timed"]
        special = key[0] == "partitioned" and key[1] in (
            "features_write", "features_write_unpartitioned")
        want_warm, want_timed = (0, 1) if special else (warmups, reps)
        if len(cold) != 1 or len(warm) != want_warm or len(timed) != want_timed:
            phase_ok = False
            details.append(f"{key}: cold={len(cold)} warm={len(warm)} timed={len(timed)}")
    check("repetition_protocol", phase_ok, "; ".join(details[:5]))

    aggregated_ok = True
    arithmetic_details = []
    for key, group in raw.groupby(keys, dropna=False):
        cell = agg[(agg["experiment"] == key[0]) & (agg["task"] == key[1])
                   & (agg["dataset"] == key[2]) & (agg["slice_years"] == key[3])
                   & (agg["detail"] == key[4]) & (agg["framework"] == key[5])]
        timed = group[group["phase"] == "timed"]
        cold = group[group["phase"] == "cold"]
        if len(cell) != 1:
            aggregated_ok = False
            arithmetic_details.append(f"{key}: aggregated rows={len(cell)}")
            continue
        row = cell.iloc[0]
        checks = [
            abs(row["median_s"] - float(timed["seconds"].median())) <= 1e-12,
            abs(row["min_s"] - float(timed["seconds"].min())) <= 1e-12,
            abs(row["max_s"] - float(timed["seconds"].max())) <= 1e-12,
            abs(row["cold_s"] - float(cold["seconds"].iloc[0])) <= 1e-12,
            int(row["reps"]) == len(timed),
        ]
        if not all(checks):
            aggregated_ok = False
            arithmetic_details.append(f"{key}: stats mismatch")
    check("aggregated_statistics", aggregated_ok, "; ".join(arithmetic_details[:5]))
    check("aggregated_rows_present", len(agg) == raw.groupby(keys, dropna=False).ngroups,
          f"{len(agg)} aggregated rows")
    return raw, agg


def checkpoint_pair(task: str, reference: pd.DataFrame, failures: list[str]) -> None:
    for side in ("pandas", "spark"):
        path = BENCH_DATA / "checkpoints" / f"{task}__{side}.csv"
        if not path.exists():
            failures.append(f"{task}:{side} missing")
            continue
        frame = pd.read_csv(path)
        ok, diff, bad = compare_frames(reference, frame)
        if not ok:
            failures.append(f"{task}:{side}: {bad}")
        if diff > 1e-3:
            failures.append(f"{task}:{side}: maxdiff={diff}")
    check(f"checkpoint_matches_recomputation_{task}", not failures, "; ".join(failures[:3]))


def check_checkpoints(config: dict, summary: dict) -> None:
    paths = config["datasets"]
    proto = config["protocol"]
    cities = {city: tuple(latlon) for city, latlon in proto["cities"].items()}
    radius = float(proto["radius_km"])
    earth = float(proto["earth_radius_km"])
    standard = float(proto["pm25_standard_24h_ugm3"])

    for years, start, end in ((s["years"], s["start"], s["end"]) for s in config["slices"]):
        reference = recompute_scaling(
            Path(paths["fires_all"]), dt.date.fromisoformat(start),
            dt.date.fromisoformat(end), cities, radius, earth)
        checkpoint_pair(f"scaling_{years}y", reference, [])

    reference = recompute_fires_by_date(Path(paths["fires_all"]))
    checkpoint_pair("agg_fires_by_date", reference, [])

    reference = recompute_aqi_city_month(Path(paths["aqi_all"]), standard)
    checkpoint_pair("agg_aqi_city_month", reference, [])

    reference = recompute_weather_city_day(Path(paths["weather_all"]))
    checkpoint_pair("agg_weather_city_day", reference, [])

    reference = recompute_features_city_month(Path(paths["features_all"]))
    checkpoint_pair("agg_features_city_month", reference, [])

    reference = pd.DataFrame([recompute_filter_fires(Path(paths["fires_all"]))])
    checkpoint_pair("filter_fires_2019", reference, [])

    reference = pd.DataFrame([recompute_filter_features(
        Path(paths["features_all"]), standard)])
    checkpoint_pair("filter_features_winter", reference, [])

    reference = pd.DataFrame([recompute_join(Path(paths["weather_all"]),
                                             Path(paths["aqi_all"]))])
    checkpoint_pair("join_weather_aqi", reference, [])

    basis = pd.read_csv(BENCH / "equivalence.csv")
    check("equivalence_rows", len(basis) == 18, f"{len(basis)} pairs")
    check("equivalence_all_pass", bool(basis["ok"].all()),
          f"{int(basis['ok'].sum())}/{len(basis)}")
    expected = {f"scaling_{y}y" for y, _, _ in
                ((s["years"], s["start"], s["end"]) for s in config["slices"])}
    expected |= {"agg_fires_by_date", "agg_aqi_city_month", "agg_weather_city_day",
                 "agg_features_city_month", "filter_fires_2019",
                 "filter_features_winter", "join_weather_aqi"}
    expected |= {f"fmt_{d}_{f}" for d in config["format_datasets"]
                 for f in ("csv", "parquet")}
    expected.add("partition_features_delhi")
    check("equivalence_tasks_complete", set(basis["task"]) == expected,
          f"missing={sorted(expected - set(basis['task']))}")


def check_formats(config: dict, aggregated: pd.DataFrame) -> None:
    formats = load_csv(BENCH / "csv_vs_parquet.csv")
    quality = load_csv(BENCH / "csv_vs_parquet_quality.csv")
    proto = config["protocol"]
    atol, rtol = float(proto["equivalence_atol"]), float(proto["equivalence_rtol"])

    for dataset in config["format_datasets"]:
        parquet_path = BENCH_DATA / "formats" / dataset / "parquet_rep4.parquet"
        csv_path = BENCH_DATA / "formats" / dataset / "csv_rep4.csv"
        parquet_frame = pd.read_parquet(parquet_path)
        kwargs = csv_read_kwargs(parquet_frame)
        csv_frame = pd.read_csv(csv_path, **kwargs)
        scalar_parquet = format_scalar(parquet_frame, dataset)
        scalar_csv = format_scalar(csv_frame, dataset)
        for fmt, scalar in (("csv", scalar_csv), ("parquet", scalar_parquet)):
            for side in ("pandas", "spark"):
                path = BENCH_DATA / "checkpoints" / f"fmt_{dataset}_{fmt}__{side}.csv"
                frame = pd.read_csv(path)
                ok, diff, bad = compare_frames(pd.DataFrame([scalar]), frame)
                check(f"format_scalar_{dataset}_{fmt}_{side}", ok, bad or f"diff={diff}")

        recomputed = quality_check(dataset, csv_frame, parquet_frame)
        row = quality[quality["dataset"] == dataset]
        check(f"quality_row_{dataset}", len(row) == 1, f"{len(row)} rows")
        if len(row) == 1:
            row = row.iloc[0]
            checks = {
                "rows_match": int(row["rows_csv"]) == recomputed["rows_csv"]
                              == int(row["rows_parquet"]) == recomputed["rows_parquet"],
                "nulls": int(row["null_count_mismatches"]) == recomputed["null_count_mismatches"] == 0,
                "numbers": abs(float(row["numeric_max_abs_diff"])
                               - recomputed["numeric_max_abs_diff"]) <= 1e-12,
                "dates": int(row["date_mismatches"]) == recomputed["date_mismatches"] == 0,
                "strings": int(row["string_mismatches"]) == recomputed["string_mismatches"] == 0,
                "bools": int(row["boolean_mismatches"]) == recomputed["boolean_mismatches"] == 0,
            }
            check(f"quality_recompute_{dataset}", all(checks.values()),
                  str({k: v for k, v in checks.items() if not v}))
        check(f"rows_preserved_{dataset}",
              len(csv_frame) == len(parquet_frame) == int(scalar_parquet["rows"]),
              f"{len(csv_frame)}/{len(parquet_frame)}")

    check("quality_rows", len(quality) == len(config["format_datasets"]),
          f"{len(quality)} datasets")
    check("parquet_timestamp_microseconds", _parquet_timestamp_units(), "nanos would break Spark")

    check("format_table_rows", len(formats) == 30, f"{len(formats)} rows")
    single = formats[formats["layout"] == "single_file"]
    check("format_table_single_rows", len(single) == 18, f"{len(single)} rows")

    for _, row in single.iterrows():
        dataset, fmt, writer = row["dataset"], row["format"], row["writer"]
        sizes = []
        if writer == "pandas":
            for index in range(5):
                ext = "csv" if fmt == "csv" else "parquet"
                sizes.append((BENCH_DATA / "formats" / dataset
                              / f"{fmt}_rep{index}.{ext}").stat().st_size)
        else:
            for index in range(5):
                sizes.append(spark_footprint(
                    BENCH_DATA / "formats_spark" / dataset / fmt / f"rep{index}")["bytes"])
        check(f"format_bytes_{dataset}_{fmt}_{writer}",
              int(row["bytes"]) == int(np.median(sizes)),
              f"table={row['bytes']} disk median={int(np.median(sizes))}")
        write_stats = aggregated[(aggregated["experiment"] == "csv_vs_parquet")
                                 & (aggregated["task"] == f"{dataset}_{fmt}_write")
                                 & (aggregated["framework"] == writer)]
        check(f"format_write_rows_{dataset}_{fmt}_{writer}",
              len(write_stats) == 1
              and int(row["rows"]) == int(write_stats["rows_out"].iloc[0]),
              f"table={row['rows']}")
        if row["reader"]:
            read_stats = aggregated[(aggregated["experiment"] == "csv_vs_parquet")
                                    & (aggregated["task"] == f"{dataset}_{fmt}_read")
                                    & (aggregated["framework"] == row["reader"])]
            check(f"format_read_median_{dataset}_{fmt}_{row['reader']}",
                  abs(float(row["read_median_s"]) - float(read_stats["median_s"].iloc[0])) <= 1e-12,
                  f"table={row['read_median_s']}")
        check(f"format_write_median_{dataset}_{fmt}_{writer}",
              abs(float(row["write_median_s"]) - float(write_stats["median_s"].iloc[0])) <= 1e-12,
              f"table={row['write_median_s']}")

    partition = formats[formats["layout"] != "single_file"]
    check("format_partition_rows", len(partition) == 12, f"{len(partition)} rows")
    expected_bytes = {
        "partitioned_parquet": spark_footprint(BENCH_DATA / "partitioned" / "features_by_city")["bytes"],
        "unpartitioned_parquet": spark_footprint(BENCH_DATA / "partitioned" / "features_unpartitioned")["bytes"],
        "single_csv": (BENCH_DATA / "formats" / "features_all" / "csv_rep4.csv").stat().st_size,
    }
    for _, row in partition.iterrows():
        check(f"partition_bytes_{row['layout']}_{row['reader']}_{row['filter']}",
              int(row["bytes"]) == expected_bytes[row["layout"]],
              f"table={row['bytes']} disk={expected_bytes[row['layout']]}")
    task_map = {"partitioned_parquet": "features_read",
                "unpartitioned_parquet": "features_read_unpartitioned",
                "single_csv": "features_csv_read"}
    for _, row in partition.iterrows():
        stats = aggregated[(aggregated["experiment"] == "partitioned")
                           & (aggregated["task"] == task_map[row["layout"]])
                           & (aggregated["framework"] == row["reader"])
                           & (aggregated["detail"] == row["filter"])]
        check(f"partition_median_{row['layout']}_{row['reader']}_{row['filter']}",
              len(stats) == 1 and abs(float(row["read_median_s"])
                                      - float(stats["median_s"].iloc[0])) <= 1e-12,
              f"rows={len(stats)}")

    partitioned = BENCH_DATA / "partitioned" / "features_by_city"
    city_dirs = sorted(p.name for p in partitioned.glob("City=*"))
    check("partitioned_city_folders", len(city_dirs) == 6, f"{city_dirs}")

    delhi = pd.read_parquet(partitioned, columns=["City", "Date", "pm25_ugm3"],
                            filters=[("City", "==", "Delhi")])
    reference = pd.DataFrame([{"rows": int(len(delhi)),
                               "pm25_sum": float(delhi["pm25_ugm3"].sum())}])
    checkpoint_pair("partition_features_delhi", reference, [])
    check("partition_delhi_rows", len(delhi) == 2192, f"{len(delhi)} rows")


def _parquet_timestamp_units() -> bool:
    import pyarrow.parquet as pq

    schema = pq.read_schema(BENCH_DATA / "formats" / "fires_2019" / "parquet_rep4.parquet")
    timestamp_fields = [field for field in schema if str(field.type).startswith("timestamp")]
    return bool(timestamp_fields) and all("[us]" in str(field.type)
                                          for field in timestamp_fields)


def check_benchmark_table(config: dict, aggregated: pd.DataFrame,
                          summary: dict) -> None:
    benchmark = load_csv(RESULTS / "benchmark.csv")
    mirror = load_csv(BENCH / "benchmark_scaling.csv")
    check("benchmark_rows", len(benchmark) == 4, f"{len(benchmark)} rows")
    check("benchmark_mirror_equal", compare_frames(benchmark, mirror)[0],
          compare_frames(benchmark, mirror)[2])
    scaling = aggregated[aggregated["experiment"] == "scaling"]
    fire_counts = {}
    for years, start, end in ((s["years"], dt.date.fromisoformat(s["start"]),
                               dt.date.fromisoformat(s["end"])) for s in config["slices"]):
        frame = pd.read_parquet(Path(config["datasets"]["fires_all"]),
                                columns=["date_ist"],
                                filters=[("date_ist", ">=", start),
                                         ("date_ist", "<=", end)])
        fire_counts[years] = int(len(frame))
    ok = True
    details = []
    for _, row in benchmark.iterrows():
        years = int(row["slice_years"])
        left = scaling[(scaling["slice_years"] == str(years))
                       & (scaling["framework"] == "pandas")]
        right = scaling[(scaling["slice_years"] == str(years))
                        & (scaling["framework"] == "spark")]
        ratio = float(row["pandas_median_s"]) / float(row["spark_median_s"])
        conditions = [
            fire_counts[years] == int(row["fire_rows"]),
            abs(float(row["pandas_median_s"]) - float(left["median_s"].iloc[0])) <= 1e-12,
            abs(float(row["spark_median_s"]) - float(right["median_s"].iloc[0])) <= 1e-12,
            abs(float(row["pandas_cold_s"]) - float(left["cold_s"].iloc[0])) <= 1e-12,
            abs(float(row["spark_cold_s"]) - float(right["cold_s"].iloc[0])) <= 1e-12,
            abs(float(row["pandas_over_spark_ratio"]) - ratio) <= 1e-12,
            row["measured_faster"] == ("spark" if float(row["spark_median_s"])
                                       < float(row["pandas_median_s"]) else "pandas"),
            row["period"] == f"2015-{2014 + years}",
        ]
        if not all(conditions):
            ok = False
            details.append(f"{years}y")
    check("benchmark_arithmetic", ok, ",".join(details))
    check("benchmark_fire_rows", benchmark["fire_rows"].tolist()
          == [fire_counts[int(y)] for y in benchmark["slice_years"]],
          str(fire_counts))

    check("summary_scaling_rows", len(summary["scaling"]) == 4, f"{len(summary['scaling'])}")
    ratios = [record["pandas_over_spark_ratio"] for record in summary["scaling"]]
    check("summary_ratios_present", all(r is not None for r in ratios), str(ratios))
    check("summary_equivalence",
          summary["equivalence"]["pairs"] == 18
          and summary["equivalence"]["passed"] == 18
          and not summary["equivalence"]["failed_tasks"],
          str(summary["equivalence"]))
    check("summary_earlier_unchanged", bool(summary["earlier_artifacts"]["unchanged"])
          and not summary["earlier_artifacts"]["changed_files"],
          str(summary["earlier_artifacts"]))
    check("summary_caveats", len(summary["caveats"]) >= 8 and any(
        "local" in line.lower() for line in summary["caveats"]),
        f"{len(summary['caveats'])} caveats")
    figures = summary["figures"]
    check("figures_present", len(figures) == 5
          and all(Path(path).exists() and Path(path).stat().st_size > 1000 for path in figures),
          f"{len(figures)} figures")
    for path in figures:
        check(f"figure_{Path(path).name}", Path(path).exists(), path)


def check_environment(config: dict) -> None:
    import matplotlib
    import pyarrow
    import pyspark

    environment = load_json(BENCH / "environment.json")
    package = environment["packages"]
    check("python_version", package["python"].startswith("3."), package["python"])
    check("pandas_version", package["pandas"] == pd.__version__, package["pandas"])
    check("numpy_version", package["numpy"] == np.__version__, package["numpy"])
    check("pyarrow_version", package["pyarrow"] == pyarrow.__version__, package["pyarrow"])
    check("pyspark_version", package["pyspark"] == pyspark.__version__, package["pyspark"])
    check("spark_master_local", environment["spark"]["master"] == "local[4]",
          environment["spark"]["master"])
    check("spark_parallelism", environment["spark"]["default_parallelism"] == 4,
          str(environment["spark"]["default_parallelism"]))
    check("java_available", environment["java"].get("exit_code") == 0,
          str(environment["java"].get("version_output", ""))[:80])
    check("cpu_logical", environment["cpu"]["logical"] == os.cpu_count(),
          str(environment["cpu"]["logical"]))
    check("ram_positive", (environment["ram"] or {}).get("total_phys_bytes", 0) > 0,
          str(environment["ram"]))
    check("no_psutil_claim", environment["psutil_installed"] is False,
          "memory measured with pandas/JVM counters")
    check("config_reps", int(config["protocol"]["reps"]) == 3,
          str(config["protocol"]["reps"]))
    check("config_slices", [s["years"] for s in config["slices"]] == [1, 3, 5, 6])

    memory = load_csv(BENCH / "memory.csv")
    check("memory_rows", len(memory) >= 10, f"{len(memory)} rows")
    check("memory_positive", bool((memory["bytes"] > 0).all()), "all memory values > 0")
    check("memory_frameworks", set(memory["framework"]) == {"pandas", "spark"},
          str(sorted(set(memory["framework"]))))
    for metric in ("deep_bytes", "jvm_heap_used_bytes"):
        check(f"memory_has_{metric}", metric in set(memory["metric"]), metric)

    raw_log = BENCH / "logs" / "benchmark.log"
    check("producer_log", raw_log.exists() and raw_log.stat().st_size > 1000,
          str(raw_log))


def check_summary_scope(summary: dict, config: dict) -> None:
    text = json.dumps(summary).lower()
    check("no_cluster_claim", "distributed cluster performance" not in text
          and "cluster-scale" in text, "caveat mentions cluster-scale limit")
    check("local_mode_recorded", "local[4]" in json.dumps(config).lower()
          or "local[4]" in text, "local[4] recorded")
    check("paths_under_project", all(str(path).startswith(str(ROOT))
                                     for path in config["paths"].values()),
          "all benchmark paths in project")


def main() -> int:
    setup_logging()
    LOG.info("Stage 6 independent verification starting")
    config = load_json(BENCH / "config.json")
    summary = load_json(BENCH / "summary.json")

    check_earlier_unchanged()
    counts = check_inputs(config, summary)
    check("input_counts_match_summary", counts == summary["input_rows"],
          f"{counts}")
    raw, aggregated = check_timings(config)
    check_checkpoints(config, summary)
    check_formats(config, aggregated)
    check_benchmark_table(config, aggregated, summary)
    check_environment(config)
    check_summary_scope(summary, config)

    passed = sum(1 for row in CHECKS if row["ok"])
    failed = len(CHECKS) - passed
    payload = {
        "verified_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "runtime_seconds": time.perf_counter() - T0,
        "checks_total": len(CHECKS),
        "checks_passed": passed,
        "checks_failed": failed,
        "failures": FAILURES,
        "input_rows": counts,
        "raw_timing_rows": int(len(raw)),
        "aggregated_rows": int(len(aggregated)),
        "notes": "Independent: no imports from src; expected numbers recomputed from Parquet",
        "checks": CHECKS,
    }
    out = BENCH / "verification.json"
    if out.exists():
        stamp = time.strftime("%Y%m%d-%H%M%S")
        shutil.copy2(out, out.with_name(f"{out.name}.__previous-{stamp}"))
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    LOG.info("checks: %d/%d passed", passed, len(CHECKS))
    print(f"\nVERIFICATION: {passed}/{len(CHECKS)} passed, {failed} failed")
    if failed:
        print("FAILED CHECKS:")
        for name in FAILURES:
            print(" -", name)
        return 1
    print("All Stage 6 checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
