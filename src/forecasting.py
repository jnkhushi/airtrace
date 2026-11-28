"""Stage 4 Checkpoint 6 - next-day PM2.5 forecasting datasets.

Target: PM2.5 observed on day t+1. Prediction is issued for day t, so every
feature is stamped with the day it came from and no feature may use day t+1.

Two axes, taken from the two governing instructions:

  * informational basis (this checkpoint): A = environmental only,
    B = environmental + fires (total and upwind kept apart).
  * issue-time assumption (D34): `operational` restricts every day-t pollutant
    measurement to day t-1 (persistence = pm25(t-1)); `after_publication`
    additionally allows PM2.5(t), PM10(t), NO2(t) and uses pm25(t) for the
    persistence baseline, and is labelled conditional on day-t AQI being
    published before issuance.

So six tables are written, named scenario_a_operational,
scenario_a_after_publication, scenario_b_operational,
scenario_b_after_publication, scenario_b_operational_type0 and
scenario_b_after_publication_type0. The _type0 tables repeat Scenario B with
the provisional `type == 0` fire variant (D5/D24) so the fire-type sensitivity
can be run on the same rows; the filter is not treated as verified. Within one
issue-time and fire variant, A and B have the identical row set, so Stage 5 can
compare fire contributions on the same rows. The `common_row` flag marks rows
eligible under both issue-time assumptions so operational and after-publication
models can be compared without silently changing the sample (D34).

No imputation, no interpolation, no zero-filling of PM2.5: a missing value
stays null and a strict rolling mean is null unless every required day is
observed. Warm-up rows stay in the table; the model layer decides how to treat
nulls, and no scaling is computed here.

Inputs (read-only):
  data/processed/features/city_daily_features_all_types/  (13,152 city-days)
  data/processed/features/fire_city_daily_{all_types,type0}/
  data/processed/aqi, weather, fires and features/          (hash snapshot)

Outputs (new):
  data/processed/forecasting/<table>/City=<city>/data.parquet
  data/processed/forecasting/feature_dictionary.csv
  data/processed/forecasting/forecasting_missingness.csv
  data/processed/forecasting/forecasting_data_quality.json
  data/processed/forecasting/forecasting_summary.json
  results/forecasting_content_hashes.json
  results/stage4_forecasting_input_snapshot.json

Run from the project root:
    python -B src/forecasting.py
"""

from __future__ import annotations

import hashlib
import json
import math
import shutil
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.dataset as ds

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import config, etl_common, join_features as jf, stage4_common as s4

FORECAST_DIR = config.PROCESSED_DIR / "forecasting"
CITY_ORDER = ["Delhi", "Gurugram", "Amritsar", "Chandigarh", "Jaipur", "Lucknow"]
TABLES = [
    ("scenario_a_operational", "A", "operational", "none"),
    ("scenario_a_after_publication", "A", "after_publication", "none"),
    ("scenario_b_operational", "B", "operational", "all_types"),
    ("scenario_b_after_publication", "B", "after_publication", "all_types"),
    ("scenario_b_operational_type0", "B", "operational", "type0"),
    ("scenario_b_after_publication_type0", "B", "after_publication", "type0"),
]

KEY_COLUMNS = ["City", "scenario", "issue_variant", "fire_variant",
               "prediction_date", "target_date", "split", "year", "month",
               "common_row"]
TARGET_COLUMN = "target_pm25_ugm3"
PERSISTENCE_COLUMN = "persistence_pred_pm25"

# Source-day offsets (negative = before the prediction day). Day 0 is allowed
# for weather, fires and, in after-publication tables, day-t pollutants.
OFFSETS = {
    "pm25_ugm3": 0, "pm10_ugm3": 0, "no2_ugm3": 0,
    "fires_total": 0, "fires_upwind": 0, "frp_total": 0, "frp_upwind": 0,
    "temperature_mean_c": 0, "rh_mean_pct": 0, "wind_speed_mean_kmh": 0,
    "precip_sum_mm": 0, "wind_dir_sin": 0, "wind_dir_cos": 0,
    "wind_dir_vector_strength": 0,
    "day_of_year_sin": 0, "day_of_year_cos": 0,
    "month_sin": 0, "month_cos": 0, "month": 0,
    "pm25_lag_1": -1, "pm25_lag_2": -2, "pm25_lag_3": -3, "pm25_lag_7": -7,
    "pm25_rolling_mean_7": -1, "pm25_rolling_mean_14": -1,
    "pm10_lag_1": -1, "no2_lag_1": -1,
    "fires_lag_1": -1, "fires_lag_3": -3,
    "upwind_lag_1": -1, "upwind_lag_3": -3,
    "fires_rolling_mean_7": -1, "fires_rolling_mean_14": -1,
    "upwind_rolling_mean_7": -1,
}

PREDICTORS_A = [
    # day-t pollutants appear only in after-publication tables
    "pm25_ugm3", "pm10_ugm3", "no2_ugm3",
    "pm25_lag_1", "pm25_lag_2", "pm25_lag_3", "pm25_lag_7",
    "pm25_rolling_mean_7", "pm25_rolling_mean_14",
    "pm10_lag_1", "no2_lag_1",
    "temperature_mean_c", "rh_mean_pct", "wind_speed_mean_kmh",
    "precip_sum_mm",
    "wind_dir_sin", "wind_dir_cos", "wind_dir_vector_strength",
    "day_of_year_sin", "day_of_year_cos", "month_sin", "month_cos", "month",
]
DAY_T_POLLUTANTS = ["pm25_ugm3", "pm10_ugm3", "no2_ugm3"]
PREDICTORS_B_EXTRA = [
    "fires_total", "fires_upwind", "frp_total", "frp_upwind",
    "fires_lag_1", "fires_lag_3", "upwind_lag_1", "upwind_lag_3",
    "fires_rolling_mean_7", "fires_rolling_mean_14", "upwind_rolling_mean_7",
]

DESCRIPTIONS = {
    "pm25_ugm3": "PM2.5 observed on day t (after-publication tables only)",
    "pm10_ugm3": "PM10 observed on day t (after-publication tables only)",
    "no2_ugm3": "NO2 observed on day t (after-publication tables only)",
    "pm25_lag_1": "PM2.5 observed on day t-1",
    "pm25_lag_2": "PM2.5 observed on day t-2",
    "pm25_lag_3": "PM2.5 observed on day t-3",
    "pm25_lag_7": "PM2.5 observed on day t-7",
    "pm25_rolling_mean_7": "mean PM2.5 over t-7..t-1; null unless all 7 days observed",
    "pm25_rolling_mean_14": "mean PM2.5 over t-14..t-1; null unless all 14 days observed",
    "pm10_lag_1": "PM10 observed on day t-1",
    "no2_lag_1": "NO2 observed on day t-1",
    "temperature_mean_c": "daily mean 2 m temperature on day t",
    "rh_mean_pct": "daily mean relative humidity on day t",
    "wind_speed_mean_kmh": "daily mean 10 m wind speed on day t",
    "precip_sum_mm": "daily precipitation sum on day t",
    "wind_dir_sin": "sin(radians(wind_dir_from_deg)) on day t",
    "wind_dir_cos": "cos(radians(wind_dir_from_deg)) on day t",
    "wind_dir_vector_strength": "length of the daily mean wind-direction vector on day t",
    "day_of_year_sin": "sin(2*pi*(day_of_year-1)/days_in_year) of day t",
    "day_of_year_cos": "cos(2*pi*(day_of_year-1)/days_in_year) of day t",
    "month_sin": "sin(2*pi*(month-1)/12) of day t",
    "month_cos": "cos(2*pi*(month-1)/12) of day t",
    "month": "calendar month of day t (1-12)",
    "fires_total": "N/H detections within 300 km on day t (all types)",
    "fires_upwind": "detections within 300 km upwind on day t (all types)",
    "frp_total": "summed fire radiative power within 300 km on day t",
    "frp_upwind": "summed fire radiative power upwind within 300 km on day t",
    "fires_lag_1": "total detections on day t-1",
    "fires_lag_3": "total detections on day t-3",
    "upwind_lag_1": "upwind detections on day t-1",
    "upwind_lag_3": "upwind detections on day t-3",
    "fires_rolling_mean_7": "mean total detections over t-7..t-1; null unless all 7 present",
    "fires_rolling_mean_14": "mean total detections over t-14..t-1; null unless all 14 present",
    "upwind_rolling_mean_7": "mean upwind detections over t-7..t-1; null unless all present",
    TARGET_COLUMN: "PM2.5 observed on day t+1 (never used as a feature)",
    PERSISTENCE_COLUMN: "pm25(t) after publication, pm25(t-1) operationally",
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def dir_inventory(path: Path) -> dict:
    files = sorted(p for p in Path(path).rglob("*") if p.is_file())
    return {
        "files": len(files),
        "bytes": sum(p.stat().st_size for p in files),
        "sha256": {p.relative_to(path).as_posix(): sha256(p) for p in files},
    }


FIRE_COLUMNS = {
    "fires_total_300km": "fires_total",
    "fires_upwind_300km": "fires_upwind",
    "frp_total_300km_sum": "frp_total",
    "frp_upwind_300km_sum": "frp_upwind",
}


def load_features() -> pd.DataFrame:
    path = config.PROCESSED_FEATURES / "city_daily_features_all_types"
    dataset = ds.dataset(path, format="parquet", partitioning="hive")
    cols = [
        "City", "Date", "pm25_ugm3", "pm10_ugm3", "no2_ugm3",
        "weather_complete", "wind_speed_mean_kmh", "wind_dir_from_deg",
        "wind_dir_vector_strength", "temperature_mean_c", "rh_mean_pct",
        "precip_sum_mm",
    ]
    pdf = dataset.to_table(columns=cols).to_pandas()
    pdf["Date"] = pd.to_datetime(pdf["Date"])
    pdf = pdf.sort_values(["City", "Date"]).reset_index(drop=True)
    if len(pdf) != 6 * 2192:
        raise SystemExit(f"unexpected feature rows: {len(pdf)}")
    if not pdf["weather_complete"].all():
        raise SystemExit("weather is incomplete on at least one city-day")
    dups = int(pdf.duplicated(["City", "Date"]).sum())
    if dups:
        raise SystemExit(f"{dups} duplicate city-days in the feature table")
    full = pd.date_range(config.FEATURE_START, config.FEATURE_END, freq="D")
    for city, part in pdf.groupby("City"):
        if len(part) != len(full) or not (part["Date"].to_numpy() == full.to_numpy()).all():
            raise SystemExit(f"{city}: feature grid is not one row per calendar day")
    return pdf


def trailing_mean(df: pd.DataFrame, col: str, window: int) -> pd.Series:
    """Strict backward mean over the window days ending at t-1."""
    return df.groupby("City", sort=False)[col].transform(
        lambda s: s.rolling(window, min_periods=window).mean().shift(1)
    )


def load_fire_daily(variant: str) -> pd.DataFrame:
    path = config.PROCESSED_FEATURES / f"fire_city_daily_{variant}"
    dataset = ds.dataset(path, format="parquet", partitioning="hive")
    fires = dataset.to_table(columns=["City", "Date", *FIRE_COLUMNS]).to_pandas()
    fires["Date"] = pd.to_datetime(fires["Date"])
    if len(fires) != 6 * 2192 or fires.duplicated(["City", "Date"]).any():
        raise SystemExit(f"{path.name} is not a complete six-city daily grid")
    return fires.rename(columns=FIRE_COLUMNS)


def build_base(pdf: pd.DataFrame, fires: pd.DataFrame) -> pd.DataFrame:
    df = pdf.merge(fires, on=["City", "Date"], how="left", validate="one_to_one")
    by_city = df.groupby("City", sort=False)
    for lag in (1, 2, 3, 7):
        df[f"pm25_lag_{lag}"] = by_city["pm25_ugm3"].shift(lag)
    df["pm10_lag_1"] = by_city["pm10_ugm3"].shift(1)
    df["no2_lag_1"] = by_city["no2_ugm3"].shift(1)
    df["pm25_rolling_mean_7"] = trailing_mean(df, "pm25_ugm3", 7)
    df["pm25_rolling_mean_14"] = trailing_mean(df, "pm25_ugm3", 14)

    by_city = df.groupby("City", sort=False)
    for lag in (1, 3):
        df[f"fires_lag_{lag}"] = by_city["fires_total"].shift(lag)
        df[f"upwind_lag_{lag}"] = by_city["fires_upwind"].shift(lag)
    df["fires_rolling_mean_7"] = trailing_mean(df, "fires_total", 7)
    df["fires_rolling_mean_14"] = trailing_mean(df, "fires_total", 14)
    df["upwind_rolling_mean_7"] = trailing_mean(df, "fires_upwind", 7)

    radians = np.radians(df["wind_dir_from_deg"].to_numpy())
    df["wind_dir_sin"] = np.sin(radians)
    df["wind_dir_cos"] = np.cos(radians)

    doy = df["Date"].dt.day_of_year.to_numpy()
    days_in_year = np.where(df["Date"].dt.is_leap_year.to_numpy(), 366, 365)
    month = df["Date"].dt.month
    df["day_of_year_sin"] = np.sin(2 * math.pi * (doy - 1) / days_in_year)
    df["day_of_year_cos"] = np.cos(2 * math.pi * (doy - 1) / days_in_year)
    df["month_sin"] = np.sin(2 * math.pi * (month - 1) / 12)
    df["month_cos"] = np.cos(2 * math.pi * (month - 1) / 12)
    df["month"] = month.astype("int64")
    df["year"] = df["Date"].dt.year.astype("int64")

    df[PERSISTENCE_COLUMN] = pd.NA
    df[TARGET_COLUMN] = by_city["pm25_ugm3"].shift(-1)
    df["target_date"] = df["Date"] + pd.Timedelta(days=1)
    return df


def variant_frame(base: pd.DataFrame, scenario: str, variant: str,
                  fire_variant: str):
    """Select predictors, apply variant eligibility and stamp metadata."""
    df = base.copy()
    predictors = list(PREDICTORS_A)
    if scenario == "B":
        predictors += PREDICTORS_B_EXTRA
    if variant == "operational":
        predictors = [c for c in predictors if c not in DAY_T_POLLUTANTS]
        df[PERSISTENCE_COLUMN] = df["pm25_lag_1"]
        keep = df[TARGET_COLUMN].notna() & df["pm25_lag_1"].notna()
    else:
        df[PERSISTENCE_COLUMN] = df["pm25_ugm3"]
        keep = df[TARGET_COLUMN].notna() & df["pm25_ugm3"].notna()

    df["common_row"] = (
        df[TARGET_COLUMN].notna()
        & df["pm25_ugm3"].notna()
        & df["pm25_lag_1"].notna()
    )
    df["split"] = np.where(
        df["target_date"].dt.year <= config.TRAIN_YEARS[1], "train", "test"
    )
    df["prediction_date"] = df["Date"]
    df["scenario"] = scenario
    df["issue_variant"] = variant
    df["fire_variant"] = fire_variant

    tallies = {
        "rows_before": int(len(df)),
        "boundary_no_next_day": int((df["target_date"] > pd.Timestamp(config.FEATURE_END)).sum()),
        "missing_target": int(df[TARGET_COLUMN].isna().sum()),
        "missing_persistence": int((df[TARGET_COLUMN].notna() & ~keep).sum()),
        "kept": int(keep.sum()),
    }
    df = df.loc[keep].copy()
    df["prediction_date"] = df["prediction_date"].dt.date
    df["target_date"] = df["target_date"].dt.date
    order = KEY_COLUMNS + predictors + [TARGET_COLUMN, PERSISTENCE_COLUMN]
    seen = []
    for col in order:
        if col not in seen:
            seen.append(col)
    return df[seen], predictors, tallies


def persistence_stats(df: pd.DataFrame) -> dict:
    out = {}
    groups = [("all", df)] + [(f"{s}", df[df["split"] == s]) for s in ("train", "test")]
    for label, part in groups:
        if part.empty:
            continue
        err = part[PERSISTENCE_COLUMN] - part[TARGET_COLUMN]
        out[label] = {
            "n": int(len(part)),
            "mae": round(float(err.abs().mean()), 4),
            "rmse": round(float(np.sqrt((err ** 2).mean())), 4),
            "bias": round(float(err.mean()), 4),
        }
    return out


def write_table(df: pd.DataFrame, name: str) -> dict:
    """Hive-partitioned by City, backup-protected, read back before replacing."""
    target = FORECAST_DIR / name
    target.parent.mkdir(parents=True, exist_ok=True)
    backup = s4.backup_copy(target)
    tmp = target.with_name(f"{name}.__tmp")
    if tmp.exists():
        shutil.rmtree(tmp)
    for city in CITY_ORDER:
        part = df[df["City"] == city].drop(columns="City").reset_index(drop=True)
        if part.empty:
            raise SystemExit(f"{name}: no rows for {city}")
        city_dir = tmp / f"City={city}"
        city_dir.mkdir(parents=True)
        part.to_parquet(city_dir / "data.parquet", index=False, engine="pyarrow")
    read_back = ds.dataset(tmp, format="parquet", partitioning="hive")
    if read_back.count_rows() != len(df):
        raise SystemExit(f"{name}: read-back {read_back.count_rows()} != {len(df)}")
    if target.exists():
        shutil.rmtree(target)
    tmp.rename(target)
    inv = dir_inventory(target)
    return {
        "path": str(target),
        "rows": int(len(df)),
        "files": inv["files"],
        "bytes": inv["bytes"],
        "sha256": inv["sha256"],
        "previous_backup": None if backup is None else str(backup),
    }


def content_hash(name: str) -> dict:
    path = FORECAST_DIR / name
    dataset = ds.dataset(path, format="parquet", partitioning="hive")
    pdf = dataset.to_table().to_pandas()
    pdf["prediction_date"] = pdf["prediction_date"].astype(str)
    pdf["target_date"] = pdf["target_date"].astype(str)
    pdf = pdf.sort_values(["City", "prediction_date"]).reset_index(drop=True)
    digest = hashlib.sha256(pdf.to_csv(index=False).encode()).hexdigest()
    return {"rows": int(len(pdf)), "columns": int(pdf.shape[1]), "content_sha256": digest}


def fire_note(col: str, fire_variant: str) -> str:
    """Fire column description adjusted to the active fire-type filter."""
    desc = DESCRIPTIONS[col]
    if col not in PREDICTORS_B_EXTRA or fire_variant != "type0":
        return desc
    if "(all types)" in desc:
        return desc.replace("(all types)", "(provisional type == 0 filter)")
    return f"{desc} [provisional type == 0 filter]"


def feature_dictionary(rows_meta: dict) -> pd.DataFrame:
    rows = []
    for table, scenario, variant, fire_variant in TABLES:
        predictors = rows_meta[table]["predictors"]
        for col in predictors + [TARGET_COLUMN, PERSISTENCE_COLUMN]:
            if col == TARGET_COLUMN:
                role, offset = "target", 1
            elif col == PERSISTENCE_COLUMN:
                role = "baseline"
                offset = 0 if variant == "after_publication" else -1
            else:
                role, offset = "predictor", OFFSETS[col]
            rows.append({
                "table": table,
                "scenario": scenario,
                "issue_variant": variant,
                "fire_variant": fire_variant,
                "column": col,
                "role": role,
                "source_offset_days": offset,
                "dtype": "float64" if col not in ("month",) else "int64",
                "missing_rule": (
                    "null preserved; never imputed" if role != "target"
                    else "observed only; null rows are excluded"
                ),
                "description": fire_note(col, fire_variant),
            })
        for col in ("prediction_date", "target_date", "split", "year", "month",
                    "common_row", "City", "scenario", "issue_variant",
                    "fire_variant"):
            if col in predictors:
                continue
            rows.append({
                "table": table,
                "scenario": scenario,
                "issue_variant": variant,
                "fire_variant": fire_variant,
                "column": col,
                "role": "metadata",
                "source_offset_days": 0 if col != "target_date" else 1,
                "dtype": "metadata",
                "missing_rule": "never null",
                "description": {
                    "prediction_date": "day t the forecast is issued for",
                    "target_date": "day t+1 the target is observed on",
                    "split": "train (target year <= 2018) or test (2019-2020)",
                    "year": "calendar year of the prediction day",
                    "month": "calendar month of the prediction day",
                    "common_row": "eligible under both issue-time assumptions",
                    "City": "city partition key",
                    "scenario": "A (environmental) or B (fire-enhanced)",
                    "issue_variant": "operational or after_publication",
                    "fire_variant": (
                        "none for A; all_types or provisional type0 for B"
                    ),
                }[col],
            })
    frame = pd.DataFrame(rows)
    return frame.sort_values(["table", "role", "column"], kind="stable").reset_index(drop=True)


def missingness(frame: pd.DataFrame, predictors: list[str]) -> pd.DataFrame:
    rows = []
    role = {c: "predictor" for c in predictors}
    role[TARGET_COLUMN] = "target"
    role[PERSISTENCE_COLUMN] = "baseline"
    for col, kind in role.items():
        n_null = int(frame[col].isna().sum())
        rows.append({
            "column": col,
            "role": kind,
            "n_rows": int(len(frame)),
            "n_null": n_null,
            "null_share": round(n_null / len(frame), 6),
            "non_null": int(len(frame) - n_null),
        })
    return pd.DataFrame(rows)


def input_snapshot() -> dict:
    prior_files = sorted(
        p for p in config.RESULTS_DIR.glob("*")
        if p.is_file() and p.suffix in {".csv", ".json"}
        and not p.name.startswith((".", "stage4_forecasting", "forecasting_"))
        and ".__previous-" not in p.name
        and p.name != "metrics.json"
    )
    return {
        "raw": {
            name: dir_inventory(path)
            for name, path in [
                ("aqi", config.RAW_AQI_DIR),
                ("weather", config.RAW_WEATHER_DIR),
                ("fires", config.RAW_FIRES_DIR),
            ]
        },
        "stage2_processed": jf.stage2_inventory(),
        "stage3_features": {
            name: dir_inventory(config.PROCESSED_FEATURES / name)
            for name in [
                "city_daily_features_all_types",
                "city_daily_features_type0",
                "fire_city_daily_all_types",
                "fire_city_daily_type0",
                "city_weather_daily",
            ]
        },
        "prior_results": {p.name: sha256(p) for p in prior_files},
    }


def main() -> int:
    started = time.perf_counter()
    print("Stage 4 Checkpoint 6 - next-day forecasting datasets")
    pdf = load_features()
    bases = {fv: build_base(pdf, load_fire_daily(fv))
             for fv in ("all_types", "type0")}
    print(f"features: {len(pdf):,} city-days, {pdf['City'].nunique()} cities; "
          f"fire variants: {', '.join(bases)}")

    FORECAST_DIR.mkdir(parents=True, exist_ok=True)
    snapshot_path = config.RESULTS_DIR / "stage4_forecasting_input_snapshot.json"
    snapshot = input_snapshot()
    snapshot_path.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
    print(f"input snapshot: {snapshot_path}")

    tables, metas = {}, {}
    quality = {"tables": {}, "cross_table": {}, "checks": {}}
    for table, scenario, variant, fire_variant in TABLES:
        frame, predictors, tallies = variant_frame(
            bases.get(fire_variant, bases["all_types"]), scenario, variant,
            fire_variant)
        if frame.duplicated(["City", "prediction_date"]).any():
            raise SystemExit(f"{table}: duplicate (City, prediction_date)")
        step = (pd.to_datetime(frame["target_date"]) - pd.to_datetime(frame["prediction_date"])).dt.days
        if not (step == 1).all():
            raise SystemExit(f"{table}: target_date is not prediction_date + 1")
        if TARGET_COLUMN in predictors:
            raise SystemExit(f"{table}: target listed as predictor")
        if variant == "operational" and set(DAY_T_POLLUTANTS) & set(frame.columns):
            raise SystemExit(f"{table}: day-t pollutant column present")
        print(f"\n{table}: {len(frame):,} rows "
              f"({tallies['missing_target']} no target, "
              f"{tallies['missing_persistence']} no persistence, "
              f"{tallies['boundary_no_next_day']} at the window edge)")
        written = write_table(frame, table)
        metas[table] = {
            "scenario": scenario,
            "issue_variant": variant,
            "fire_variant": fire_variant,
            "predictors": predictors,
            "tallies": tallies,
            "rows": int(len(frame)),
            "cities": {c: int(n) for c, n in frame["City"].value_counts().items()},
            "splits": {s: int(n) for s, n in frame["split"].value_counts().items()},
            "prediction_dates": [str(frame["prediction_date"].min()),
                                  str(frame["prediction_date"].max())],
            "target_dates": [str(frame["target_date"].min()),
                              str(frame["target_date"].max())],
            "persistence": persistence_stats(frame),
            "target": {
                "min": round(float(frame[TARGET_COLUMN].min()), 4),
                "max": round(float(frame[TARGET_COLUMN].max()), 4),
                "zeros": int((frame[TARGET_COLUMN] == 0).sum()),
                "non_positive": int((frame[TARGET_COLUMN] <= 0).sum()),
            },
            "written": written,
            "content": content_hash(table),
        }
        miss = missingness(frame, predictors)
        tables[table] = (frame, miss)

        quality["tables"][table] = {
            "scenario": scenario,
            "issue_variant": variant,
            "fire_variant": fire_variant,
            "rows": int(len(frame)),
            "rows_per_city": metas[table]["cities"],
            "splits": metas[table]["splits"],
            "prediction_dates": metas[table]["prediction_dates"],
            "target_dates": metas[table]["target_dates"],
            "exclusions": {k: tallies[k] for k in
                           ("missing_target", "missing_persistence",
                            "boundary_no_next_day")},
            "null_counts": {str(c): int(n) for c, n in
                            zip(miss["column"], miss["n_null"])},
            "target": metas[table]["target"],
            "persistence": metas[table]["persistence"],
        }

    def keyset(table: str) -> set:
        f = tables[table][0]
        return set(zip(f["City"], f["prediction_date"]))

    quality["cross_table"] = {
        "a_equals_b_rows": {
            "operational": keyset("scenario_a_operational") == keyset("scenario_b_operational"),
            "after_publication": (
                keyset("scenario_a_after_publication")
                == keyset("scenario_b_after_publication")
            ),
        },
        "all_types_equals_type0_rows": {
            "operational": (
                keyset("scenario_b_operational")
                == keyset("scenario_b_operational_type0")
            ),
            "after_publication": (
                keyset("scenario_b_after_publication")
                == keyset("scenario_b_after_publication_type0")
            ),
        },
        "operational_rows_kept": {
            name: len(keyset(name)) for name in (
                "scenario_a_operational", "scenario_b_operational",
                "scenario_b_operational_type0")
        },
        "after_publication_rows_kept": {
            name: len(keyset(name)) for name in (
                "scenario_a_after_publication", "scenario_b_after_publication",
                "scenario_b_after_publication_type0")
        },
    }

    common_sets = {}
    for table, *_ in TABLES:
        f = tables[table][0]
        common_sets[table] = set(
            zip(f.loc[f["common_row"], "City"], f.loc[f["common_row"], "prediction_date"])
        )
    first = next(iter(common_sets.values()))
    quality["cross_table"]["common_row_identical_across_tables"] = all(
        s == first for s in common_sets.values()
    )
    quality["cross_table"]["common_row_count"] = int(len(first))
    op_keys = keyset("scenario_a_operational")
    pub_keys = keyset("scenario_a_after_publication")
    quality["cross_table"]["rows_only_in_operational"] = int(len(op_keys - pub_keys))
    quality["cross_table"]["rows_only_in_after_publication"] = int(len(pub_keys - op_keys))
    quality["cross_table"]["rows_in_both_issue_variants"] = int(len(op_keys & pub_keys))

    frame_order = [t[0] for t in TABLES]
    for table in frame_order:
        f = tables[table][0]
        train_max = pd.to_datetime(f.loc[f["split"] == "train", "target_date"]).max()
        test_min = pd.to_datetime(f.loc[f["split"] == "test", "target_date"]).min()
        if pd.notna(train_max) and pd.notna(test_min) and not train_max < test_min:
            raise SystemExit(f"{table}: train target dates overlap the test period")
        split_year_ok = (
            (pd.to_datetime(f["target_date"]).dt.year <= config.TRAIN_YEARS[1])
            == (f["split"] == "train")
        ).all()
        if not split_year_ok:
            raise SystemExit(f"{table}: split does not follow the target year boundary")

    checks = {
        "prediction_plus_one_day_equals_target_date": True,
        "no_duplicate_city_prediction_date": True,
        "operational_tables_have_no_day_t_pollutants": True,
        "target_never_a_predictor": True,
        "a_equals_b_row_sets_per_variant": all(
            quality["cross_table"]["a_equals_b_rows"].values()),
        "all_types_equals_type0_row_sets": all(
            quality["cross_table"]["all_types_equals_type0_rows"].values()),
        "common_row_sets_identical": quality["cross_table"][
            "common_row_identical_across_tables"],
        "split_follows_target_year_boundary": True,
        "train_targets_before_test_targets": True,
        "no_imputation_applied": True,
    }
    if not all(checks.values()):
        raise SystemExit(f"internal check failed: {checks}")
    quality["checks"] = checks

    dictionary = feature_dictionary(metas)
    dict_path = FORECAST_DIR / "feature_dictionary.csv"
    s4.write_csv(dictionary, dict_path)

    miss_path = FORECAST_DIR / "forecasting_missingness.csv"
    miss_all = pd.concat(
        [miss.assign(table=name) for name, (_, miss) in tables.items()],
        ignore_index=True,
    )[["table", "column", "role", "n_rows", "n_null", "null_share", "non_null"]]
    s4.write_csv(miss_all, miss_path)

    quality_path = FORECAST_DIR / "forecasting_data_quality.json"
    quality["feature_dictionary_file"] = {"path": str(dict_path),
                                          "bytes": dict_path.stat().st_size,
                                          "rows": int(len(dictionary))}
    quality["missingness_file"] = {"path": str(miss_path),
                                   "bytes": miss_path.stat().st_size,
                                   "rows": int(len(miss_all))}
    quality_path.write_text(json.dumps(quality, indent=2) + "\n", encoding="utf-8")
    print(f"\nwrote {dict_path} ({len(dictionary)} rows)")
    print(f"wrote {miss_path} ({len(miss_all)} rows)")
    print(f"wrote {quality_path}")

    hashes = {name: metas[name]["content"] for name in frame_order}
    hashes_path = config.RESULTS_DIR / "forecasting_content_hashes.json"
    hashes_path.write_text(json.dumps(hashes, indent=2) + "\n", encoding="utf-8")

    summary = {
        "target": {
            "column": TARGET_COLUMN,
            "definition": "observed PM2.5 on calendar day t+1",
            "prediction_day": "t (all features stamped <= t)",
            "excluded": "rows with a null target; never interpolated or zero-filled",
        },
        "split": {
            "rule": "by TARGET date: train 2015-2018, test 2019-2020",
            "train_end_year": config.TRAIN_YEARS[1],
            "test_years": list(config.TEST_YEARS),
            "boundary": "prediction day 2018-12-31 has target 2019-01-01 and is test",
            "random_split": False,
            "scaling_or_imputation_fitted": False,
        },
        "scenarios": {
            "A": "environmental predictors only",
            "B": "A plus total and upwind fire counts/FRP, lags and rolling means",
            "issue_variants": {
                "operational": "day-t pollutant measurements excluded; persistence pm25(t-1)",
                "after_publication": (
                    "pm25(t), pm10(t), no2(t) allowed; persistence pm25(t); "
                    "conditional on day-t AQI being published before issuance"
                ),
            },
            "fire_variants": {
                "none": "Scenario A tables (no fire predictors)",
                "all_types": "Scenario B tables built from every FIRMS detection",
                "type0": (
                    "Scenario B sensitivity tables built from the provisional "
                    "type == 0 filter (D5/D24); same rows as all_types so the "
                    "filter can be compared without a row-count confound; the "
                    "filter is not treated as verified"
                ),
            },
            "table_matrix": {
                name: {"scenario": metas[name]["scenario"],
                       "issue_variant": metas[name]["issue_variant"],
                       "fire_variant": metas[name]["fire_variant"]}
                for name in frame_order
            },
        },
        "tables": {
            name: {
                "scenario": metas[name]["scenario"],
                "issue_variant": metas[name]["issue_variant"],
                "fire_variant": metas[name]["fire_variant"],
                "rows": metas[name]["rows"],
                "rows_per_city": metas[name]["cities"],
                "splits": metas[name]["splits"],
                "prediction_dates": metas[name]["prediction_dates"],
                "target_dates": metas[name]["target_dates"],
                "exclusions": {
                    "missing_target": metas[name]["tallies"]["missing_target"],
                    "missing_persistence": metas[name]["tallies"]["missing_persistence"],
                    "boundary_no_next_day": metas[name]["tallies"]["boundary_no_next_day"],
                },
                "persistence": metas[name]["persistence"],
                "target": metas[name]["target"],
                "predictors": metas[name]["predictors"],
                "files": {
                    "files": metas[name]["written"]["files"],
                    "bytes": metas[name]["written"]["bytes"],
                    "sha256": metas[name]["written"]["sha256"],
                },
                "content": metas[name]["content"],
            }
            for name in frame_order
        },
        "cross_table": quality["cross_table"],
        "checks": checks,
        "schema": {
            "partitioning": "hive dir City=<city>, one data.parquet per city",
            "key_columns": KEY_COLUMNS,
            "target_column": TARGET_COLUMN,
            "persistence_column": PERSISTENCE_COLUMN,
            "source_offsets": OFFSETS,
            "warm_up": (
                "rolling_7 needs 7 and rolling_14 needs 14 consecutive previous "
                "observations; earlier or gapped rows stay null"
            ),
        },
        "outputs": {
            "root": str(FORECAST_DIR),
            "feature_dictionary": {"path": str(dict_path), "rows": int(len(dictionary))},
            "missingness": {"path": str(miss_path), "rows": int(len(miss_all))},
            "data_quality": str(quality_path),
            "input_snapshot": str(snapshot_path),
            "content_hashes": str(hashes_path),
        },
    }
    summary_path = FORECAST_DIR / "forecasting_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {summary_path}")

    runtime = round(time.perf_counter() - started, 1)
    payload = dict(summary)
    payload["summary_file"] = {"path": str(summary_path),
                               "bytes": summary_path.stat().st_size}
    payload["runtime_seconds"] = runtime
    etl_common.update_metrics("stage4_forecasting", payload, stage="stage4_analysis")
    print(f"\nDONE stage 4 forecasting datasets in {runtime}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
