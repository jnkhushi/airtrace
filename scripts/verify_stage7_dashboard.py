"""Independent validation for the read-only Stage 7 Airtrace dashboard."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import logging
import os
import sys
import time
import traceback
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.dataset as ds
import streamlit as st
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

from app.airtrace import data as D  # noqa: E402
from app.airtrace import settings as S  # noqa: E402

logging.disable(logging.WARNING)

SCREENSHOT_DIR = ROOT / "results" / "stage7_screenshots"
SCREENSHOT_NAMES = [
    "01_overview.png",
    "02_fire_activity.png",
    "03_air_quality.png",
    "04_upwind.png",
    "05_clusters.png",
    "06_prescriptive.png",
    "07_prediction.png",
    "08_benchmark.png",
]


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def check_sources() -> dict:
    paths = [
        S.FIRES_PARQUET,
        S.AQI_PARQUET,
        S.WEATHER_PARQUET,
        S.FEATURES_PARQUET,
        ROOT / "results" / "metrics.json",
        ROOT / "results" / "prescriptive_summary.json",
        ROOT / "results" / "benchmark" / "summary.json",
        ROOT / "results" / "benchmark" / "environment.json",
        ROOT / "results" / "stage7_preserved_hashes_before.json",
    ]
    paths.extend(ROOT / rel for rel in S.STAGE41.values())
    paths.extend(ROOT / rel for rel in S.STAGE5.values())
    paths.extend(ROOT / rel for rel in S.STAGE6.values())
    missing = [str(path.relative_to(ROOT)) for path in paths if not path.exists()]
    require(not missing, f"Missing dashboard sources: {missing}")
    return {"required_paths": len(paths), "missing": missing}


def check_schemas() -> dict:
    expected = {
        "fires": {"latitude", "longitude", "frp", "confidence", "daynight", "type", "date_ist", "acq_ts_ist"},
        "aqi": {"City", "Date", "PM2.5"},
        "weather": {"City", "time_local", "date_local", "wind_speed_10m", "wind_direction_10m"},
        "features": {"City", "Date", "fires_total_300km", "fires_upwind_300km", "fires_wind_unknown_300km", "frp_upwind_300km_sum", "pm25_ugm3"},
    }
    actual_paths = {
        "fires": S.FIRES_PARQUET,
        "aqi": S.AQI_PARQUET,
        "weather": S.WEATHER_PARQUET,
        "features": S.FEATURES_PARQUET,
    }
    details = {}
    for name, path in actual_paths.items():
        columns = set(ds.dataset(path, format="parquet").schema.names)
        missing = expected[name] - columns
        require(not missing, f"{name} schema missing {sorted(missing)}")
        details[name] = len(columns)
    prediction_columns = {"City", "split", "prediction_date", "target_date", "target_pm25_ugm3", "persistence_pred_pm25", "lr_prediction", "rf_prediction", "gb_prediction"}
    for table_id in S.PREDICTION_TABLE_IDS:
        frame = D.load_predictions(table_id)
        missing = prediction_columns - set(frame.columns)
        require(not missing, f"{table_id} prediction schema missing {sorted(missing)}")
    details["prediction_tables"] = len(S.PREDICTION_TABLE_IDS)
    return details


def check_pm25_preservation() -> dict:
    features = D.load_features()
    aqi = pd.read_parquet(S.AQI_PARQUET, columns=["City", "Date", "PM2.5"])
    aqi["Date"] = pd.to_datetime(aqi["Date"])
    merged = features[["City", "Date", "pm25_ugm3"]].merge(aqi, on=["City", "Date"], how="left", validate="one_to_one")
    left = merged["pm25_ugm3"].to_numpy(dtype=float)
    right = merged["PM2.5"].to_numpy(dtype=float)
    require(np.allclose(left, right, equal_nan=True, rtol=0, atol=1e-12), "Feature-grid PM2.5 differs from processed AQI")
    nulls = int(features["pm25_ugm3"].isna().sum())
    require(nulls > 0, "Expected missing PM2.5 days were not found")
    require(len(features) == 13_152, f"Expected 13,152 feature rows, found {len(features):,}")
    require(features["Date"].notna().all() and features["City"].notna().all(), "Feature grid has missing keys")
    return {"feature_rows": len(features), "pm25_null_city_days": nulls, "pm25_zero_city_days": int((features["pm25_ugm3"] == 0).sum()), "aqi_equivalence": True}


def check_fire_query() -> dict:
    frame = D.load_fires(date(2019, 10, 1), date(2019, 11, 30))
    require(not frame.empty, "Default fire window returned no rows")
    require(frame["date_ist"].between(pd.Timestamp("2019-10-01"), pd.Timestamp("2019-11-30")).all(), "Arrow date filter leaked rows")
    require(set(frame["confidence"].unique()) <= {"H", "N"}, "Low-confidence rows reached the dashboard")
    city = D.load_fires(date(2019, 10, 1), date(2019, 11, 30), "Delhi")
    require(len(city) <= len(frame), "City fire query returned more rows than the study window")
    require(city["distance_km"].max() <= S.RADIUS_KM + 1e-9, "City fire query escaped the 300 km disk")
    return {"study_window_rows": len(frame), "delhi_disk_rows": len(city), "confidence_classes": sorted(frame["confidence"].unique().tolist())}


def check_upwind() -> dict:
    features = D.load_features()
    checked = 0
    empty_days = 0
    for city in S.CITIES:
        dates = [D.default_upwind_date(city), date(2019, 11, 3), date(2019, 11, 15), date(2020, 1, 15)]
        empty = features[(features["City"] == city) & (features["fires_total_300km"] == 0)]
        if not empty.empty:
            dates.append(empty["Date"].iloc[0].date())
        for day in dates:
            result = D.reconcile_upwind(city, day)
            require(result["match"], f"Upwind mismatch for {city} {day}: {result}")
            measured = result["measured"]
            require({"total", "upwind", "unknown_wind", "frp_upwind"} <= set(measured), "Incomplete empty-day category schema")
            checked += 1
            empty_days += int(measured["total"] == 0)
    return {"city_days_checked": checked, "zero_detection_days_checked": empty_days, "all_match_stage3": True}


def check_predictions() -> dict:
    comparison = D.load_csv(S.STAGE5["model_comparison"])
    max_delta = 0.0
    rows = {}
    models = [("persistence", "persistence_pred_pm25"), ("linear_regression", "lr_prediction"), ("random_forest", "rf_prediction"), ("gradient_boosting", "gb_prediction")]
    for table_id in S.PREDICTION_TABLE_IDS:
        loaded = D.load_predictions(table_id)
        rel = S.STAGE5[S.PREDICTION_TABLE_IDS[table_id][3]]
        stored = pd.read_csv(ROOT / rel)
        require(loaded.shape == stored.shape, f"{table_id} shape changed while loading")
        for col in ["prediction_date", "target_date"]:
            require(pd.to_datetime(loaded[col]).equals(pd.to_datetime(stored[col])), f"{table_id} {col} changed")
        numeric = [col for col in stored.columns if col not in {"City", "split", "prediction_date", "target_date", "common_row"}]
        require(np.allclose(loaded[numeric].to_numpy(dtype=float), stored[numeric].to_numpy(dtype=float), equal_nan=True, rtol=0, atol=1e-12), f"{table_id} values changed")
        test = loaded[loaded["split"] == "test"]
        rows[table_id] = len(test)
        for model, col in models:
            sub = test.dropna(subset=[col, "target_pm25_ugm3"])
            mae = float((sub[col] - sub["target_pm25_ugm3"]).abs().mean())
            saved = comparison[(comparison["table"] == table_id) & (comparison["split"] == "test") & (comparison["model"] == model)]
            require(len(saved) == 1, f"Missing saved metric for {table_id} {model}")
            delta = abs(mae - float(saved.iloc[0]["mae"]))
            max_delta = max(max_delta, delta)
            require(delta <= 1e-6, f"MAE mismatch for {table_id} {model}: {delta}")
    return {"tables_checked": len(rows), "test_rows": rows, "max_mae_delta": max_delta}


def check_benchmark() -> dict:
    scaling = D.benchmark_scaling()
    raw = pd.read_csv(ROOT / S.STAGE6["scaling"])
    pd.testing.assert_frame_equal(scaling, raw)
    require((scaling["measured_faster"] == "pandas").all(), "Benchmark faster-framework labels changed")
    ratio = scaling["pandas_median_s"] / scaling["spark_median_s"]
    require(np.allclose(ratio, scaling["pandas_over_spark_ratio"], rtol=0, atol=1e-12), "Benchmark ratio changed")
    summary = D.benchmark_summary()
    require(summary["equivalence"]["failed_tasks"] == [], "Benchmark output equivalence has failed tasks")
    environment = D.benchmark_environment()
    require(environment["spark"]["master"] == "local[4]", "Benchmark is not the approved local[4] run")
    return {"scaling_slices": len(scaling), "equivalence_pairs": summary["equivalence"]["pairs"], "spark_master": environment["spark"]["master"]}


def check_static_read_only() -> dict:
    forbidden_imports = {"pyspark", "spark", "joblib"}
    forbidden_writes = {"write_text", "write_bytes", "write_parquet", "write_csv", "to_parquet", "to_csv", "saveAsTextFile"}
    files = sorted((ROOT / "app").rglob("*.py"))
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    require(alias.name.split(".")[0] not in forbidden_imports, f"Forbidden import {alias.name} in {path}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                require(node.module.split(".")[0] not in forbidden_imports, f"Forbidden import {node.module} in {path}")
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                attr = node.func.attr
                if attr in {"to_csv", "to_parquet"}:
                    path_args = {"path", "buf", "path_or_buf", "fname"}
                    writes_path = bool(node.args) or any(keyword.arg in path_args for keyword in node.keywords)
                    require(not writes_path, f"Forbidden path write call {attr} in {path}")
                else:
                    require(attr not in forbidden_writes, f"Forbidden write call {attr} in {path}")
    text = "\n".join(path.read_text(encoding="utf-8") for path in files)
    require("FIRMS_MAP_KEY" not in text and "MAP_KEY" not in text, "Dashboard source references a MAP_KEY")
    return {"python_files_checked": len(files), "spark_or_model_loading_imports": 0, "project_write_calls": 0}


def app_test() -> AppTest:
    return AppTest.from_file(ROOT / "app" / "dashboard.py", default_timeout=180).run(timeout=180)


def assert_clean(at: AppTest, label: str) -> str:
    exceptions = [f"{type(exc).__name__}: {exc.message}" for exc in at.exception]
    errors = [error.value for error in at.error]
    require(not exceptions, f"{label} exceptions: {exceptions}")
    require(not errors, f"{label} error elements: {errors}")
    return "\n".join(markdown.value for markdown in at.markdown)


def check_app_pages() -> dict:
    at = app_test()
    details = {}
    for page in S.PAGE_NAMES:
        at.radio(key="nav").set_value(page)
        at.run(timeout=180)
        assert_clean(at, page)
        details[page] = {"plots": len(at.get("plotly_chart")), "tables": len(at.dataframe)}
    return details


def check_app_filters() -> dict:
    at = app_test()
    passed = []

    def run(page: str) -> str:
        at.radio(key="nav").set_value(page)
        at.run(timeout=180)
        return assert_clean(at, page)

    run(S.PAGE_NAMES[1])
    at.multiselect(key="fire_confidence").set_value([])
    require("Select at least one confidence" in run(S.PAGE_NAMES[1]), "Fire empty-confidence state missing")
    at.multiselect(key="fire_confidence").set_value(["H"])
    at.selectbox(key="fire_area").set_value("Within 300 km of Delhi")
    require("Detection map" in run(S.PAGE_NAMES[1]), "Fire city filter did not render")
    passed.append("fire_empty_and_city")

    run(S.PAGE_NAMES[2])
    at.multiselect(key="aq_cities").set_value([])
    require("Choose at least one city" in run(S.PAGE_NAMES[2]), "AQI empty-city state missing")
    at.multiselect(key="aq_cities").set_value(["Chandigarh"])
    at.date_input(key="aq_dates").set_value((date(2015, 1, 1), date(2015, 12, 31)))
    require("no observed PM2.5" in run(S.PAGE_NAMES[2]), "AQI missing-data state missing")
    passed.append("aqi_empty_and_missing")

    run(S.PAGE_NAMES[3])
    at.date_input(key="upwind_date").set_value(date(2015, 3, 1))
    require("Zero-detection day" in run(S.PAGE_NAMES[3]), "Upwind zero-detection state missing")
    passed.append("upwind_zero_detection")

    run(S.PAGE_NAMES[4])
    at.multiselect(key="cluster_cities").set_value([])
    require("Choose at least one city" in run(S.PAGE_NAMES[4]), "Cluster empty-city state missing")
    passed.append("cluster_empty")

    run(S.PAGE_NAMES[5])
    at.multiselect(key="prescriptive_classes").set_value([])
    require("Choose at least one priority class" in run(S.PAGE_NAMES[5]), "Prescriptive empty-class state missing")
    passed.append("prescriptive_empty")

    run(S.PAGE_NAMES[6])
    at.multiselect(key="prediction_cities").set_value([])
    require("Choose at least one city" in run(S.PAGE_NAMES[6]), "Prediction empty-city state missing")
    at.selectbox(key="prediction_table").set_value("B / operational (no day-t PM2.5)")
    at.multiselect(key="prediction_cities").set_value(["Delhi"])
    at.selectbox(key="prediction_model").set_value("gradient_boosting")
    text = run(S.PAGE_NAMES[6])
    require("Operational scenario" in text and "Effect of adding fire predictors" in text, "Prediction scenario filter did not render")
    passed.append("prediction_empty_and_scenario_b")

    run(S.PAGE_NAMES[7])
    tasks = list(at.selectbox(key="benchmark_task").options)
    at.selectbox(key="benchmark_task").set_value(tasks[-1])
    require("Task-level results" in run(S.PAGE_NAMES[7]), "Benchmark task filter did not render")
    passed.append("benchmark_task")

    return {"filter_cases": passed}


def check_screenshots() -> dict:
    missing = [name for name in SCREENSHOT_NAMES if not (SCREENSHOT_DIR / name).exists()]
    require(not missing, f"Missing browser screenshots: {missing}")
    sizes = {name: (SCREENSHOT_DIR / name).stat().st_size for name in SCREENSHOT_NAMES}
    require(all(size > 10_240 for size in sizes.values()), "One or more screenshots are unexpectedly small")
    return {"screenshots": sizes}


def check_hashes() -> dict:
    manifest = json.loads((ROOT / "results" / "stage7_preserved_hashes_before.json").read_text(encoding="utf-8"))
    files = manifest["files"]
    changed = []
    missing = []
    for index, (rel, expected) in enumerate(files.items(), start=1):
        path = ROOT / rel
        if not path.exists():
            missing.append(rel)
            continue
        if sha256(path) != expected:
            changed.append(rel)
    require(not missing, f"Preserved files missing: {missing[:20]}")
    require(not changed, f"Preserved files changed: {changed[:20]}")
    return {"files_checked": len(files), "changed": changed, "missing": missing, "captured_at": manifest["captured_at"]}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--require-screenshots", action="store_true")
    args = parser.parse_args()
    started = time.time()
    checks = []
    log_lines = []

    def record(name: str, function) -> None:
        before = time.time()
        try:
            detail = function()
            status = "PASS"
        except Exception:
            detail = traceback.format_exc()
            status = "FAIL"
        item = {"name": name, "status": status, "seconds": round(time.time() - before, 3), "detail": detail}
        checks.append(item)
        line = f"{status:4} {name} ({item['seconds']:.3f}s)"
        print(line, flush=True)
        log_lines.append(line)
        if status == "FAIL":
            print(detail, flush=True)
            log_lines.append(detail)

    record("dashboard_sources_exist", check_sources)
    record("processed_and_result_schemas", check_schemas)
    record("pm25_missingness_and_aqi_equivalence", check_pm25_preservation)
    record("fire_arrow_query_and_city_disk", check_fire_query)
    record("upwind_reconstruction_matches_stage3", check_upwind)
    record("stored_predictions_equal_saved_metrics", check_predictions)
    record("benchmark_tables_equal_saved_results", check_benchmark)
    record("dashboard_is_read_only_and_spark_free", check_static_read_only)
    record("all_eight_pages_apptest", check_app_pages)
    record("filters_and_empty_states_apptest", check_app_filters)
    if args.require_screenshots:
        record("browser_screenshots_present", check_screenshots)
    record("preserved_stage1_to_stage6_hashes", check_hashes)

    failed = [item for item in checks if item["status"] == "FAIL"]
    report = {
        "stage": 7,
        "validated_at": datetime.now(timezone.utc).isoformat(),
        "runtime_seconds": round(time.time() - started, 3),
        "python": sys.version.split()[0],
        "streamlit": st.__version__,
        "status": "PASS" if not failed else "FAIL",
        "passed": len(checks) - len(failed),
        "failed": len(failed),
        "checks": checks,
    }
    result_path = ROOT / "results" / "stage7_validation.json"
    log_path = ROOT / "results" / "stage7_validation.log"
    result_path.write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    log_lines.append(f"TOTAL {report['status']}: {report['passed']} passed, {report['failed']} failed, {report['runtime_seconds']:.3f}s")
    log_path.write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    print(log_lines[-1], flush=True)
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
