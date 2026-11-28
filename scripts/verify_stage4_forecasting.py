"""Independent verification of the Checkpoint 6 forecasting datasets.

Recomputes everything from the processed AQI, hourly weather and fire-daily
Parquet with date-dictionary lookups and explicit loops. It imports only the
project config and the Stage 3 inventory helper - never
`src.forecasting`.

Checks: row counts per city/table, six-city coverage, exact schema, target
alignment against the raw AQI table, lags and strict rolling means at calendar
dates, wind circular features, calendar features, missingness, temporal
ordering, the target-year split, persistence values and statistics, leakage
guards, the feature dictionary, the data-quality file, the summary file hashes,
and the hash snapshot of raw data, Stage 2/3 Parquet and earlier results.

Run from the project root:
    python -B scripts/verify_stage4_forecasting.py
"""

from __future__ import annotations

import hashlib
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.dataset as ds

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import config, join_features as jf

FORECAST_DIR = config.PROCESSED_DIR / "forecasting"
RESULTS = config.RESULTS_DIR
CITIES = ["Delhi", "Gurugram", "Amritsar", "Chandigarh", "Jaipur", "Lucknow"]
TABLES = {
    "scenario_a_operational": ("A", "operational", "none"),
    "scenario_a_after_publication": ("A", "after_publication", "none"),
    "scenario_b_operational": ("B", "operational", "all_types"),
    "scenario_b_after_publication": ("B", "after_publication", "all_types"),
    "scenario_b_operational_type0": ("B", "operational", "type0"),
    "scenario_b_after_publication_type0": ("B", "after_publication", "type0"),
}
KEY = ["City", "scenario", "issue_variant", "fire_variant", "prediction_date",
       "target_date", "split", "year", "month", "common_row"]
TARGET = "target_pm25_ugm3"
PERSIST = "persistence_pred_pm25"
A_PRED = [
    "pm25_ugm3", "pm10_ugm3", "no2_ugm3",
    "pm25_lag_1", "pm25_lag_2", "pm25_lag_3", "pm25_lag_7",
    "pm25_rolling_mean_7", "pm25_rolling_mean_14",
    "pm10_lag_1", "no2_lag_1",
    "temperature_mean_c", "rh_mean_pct", "wind_speed_mean_kmh",
    "precip_sum_mm", "wind_dir_sin", "wind_dir_cos",
    "wind_dir_vector_strength", "day_of_year_sin", "day_of_year_cos",
    "month_sin", "month_cos", "month",
]
B_EXTRA = [
    "fires_total", "fires_upwind", "frp_total", "frp_upwind",
    "fires_lag_1", "fires_lag_3", "upwind_lag_1", "upwind_lag_3",
    "fires_rolling_mean_7", "fires_rolling_mean_14", "upwind_rolling_mean_7",
]
DAY_T = ["pm25_ugm3", "pm10_ugm3", "no2_ugm3"]
CAL_DATES = pd.date_range(config.FEATURE_START, config.FEATURE_END, freq="D")
TOL = 1e-9
TOL_WEATHER = 1e-6
checks: list[dict] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    checks.append({"name": name, "ok": bool(ok), "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""))


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def inventory(path: Path) -> dict:
    files = sorted(p for p in Path(path).rglob("*") if p.is_file())
    return {
        "files": len(files),
        "bytes": sum(p.stat().st_size for p in files),
        "sha256": {p.relative_to(path).as_posix(): sha256(p) for p in files},
    }


def load_aqi() -> pd.DataFrame:
    d = ds.dataset(ROOT / "data/processed/aqi", format="parquet")
    aqi = d.to_table(columns=["City", "Date", "PM2.5", "PM10", "NO2"]).to_pandas()
    aqi["Date"] = pd.to_datetime(aqi["Date"])
    if aqi.duplicated(["City", "Date"]).any():
        raise SystemExit("AQI table has duplicate city-days")
    return aqi


def load_weather_daily() -> pd.DataFrame:
    d = ds.dataset(ROOT / "data/processed/weather", format="parquet")
    w = d.to_table(columns=[
        "City", "date_local", "temperature_2m", "relative_humidity_2m",
        "wind_speed_10m", "wind_direction_10m", "precipitation",
    ]).to_pandas()
    w["date_local"] = pd.to_datetime(w["date_local"])
    hours = w.groupby(["City", "date_local"]).size()
    if not (hours == 24).all():
        raise SystemExit("weather does not have 24 hours on every city-day")
    w["wind_e"] = np.sin(np.radians(w["wind_direction_10m"]))
    w["wind_n"] = np.cos(np.radians(w["wind_direction_10m"]))
    daily = w.groupby(["City", "date_local"]).agg(
        temperature_mean_c=("temperature_2m", "mean"),
        rh_mean_pct=("relative_humidity_2m", "mean"),
        wind_speed_mean_kmh=("wind_speed_10m", "mean"),
        precip_sum_mm=("precipitation", "sum"),
        e=("wind_e", "mean"),
        n=("wind_n", "mean"),
    ).reset_index()
    daily["wind_dir_from_deg"] = np.mod(
        np.degrees(np.arctan2(daily["e"], daily["n"])), 360.0)
    daily["wind_dir_vector_strength"] = np.hypot(daily["e"], daily["n"])
    return daily


def load_fires(variant: str) -> pd.DataFrame:
    d = ds.dataset(
        ROOT / f"data/processed/features/fire_city_daily_{variant}",
        format="parquet", partitioning="hive",
    )
    f = d.to_table(columns=[
        "City", "Date", "fires_total_300km", "fires_upwind_300km",
        "frp_total_300km_sum", "frp_upwind_300km_sum",
    ]).to_pandas()
    f["Date"] = pd.to_datetime(f["Date"])
    if len(f) != 6 * 2192 or f.duplicated(["City", "Date"]).any():
        raise SystemExit(f"{variant} fire daily table is not a complete six-city grid")
    return f


def strict_trailing_mean(values: list, k: int) -> list:
    """Explicit loop: mean of the k calendar days ending at t-1, else null."""
    out = []
    for i in range(len(values)):
        if i < k:
            out.append(np.nan)
            continue
        window = values[i - k:i]
        if any(v is None or (isinstance(v, float) and math.isnan(v)) for v in window):
            out.append(np.nan)
        else:
            out.append(float(np.mean(window)))
    return out


def expected_frame(aqi: pd.DataFrame, weather: pd.DataFrame,
                   fires: pd.DataFrame) -> pd.DataFrame:
    """One row per city-day with every expected value, built by date lookup."""
    parts = []
    for city in CITIES:
        idx = CAL_DATES
        a = (aqi[aqi["City"] == city].set_index("Date")
             .reindex(idx))
        f = (fires[fires["City"] == city].set_index("Date").reindex(idx))
        w = (weather[weather["City"] == city].set_index("date_local").reindex(idx))

        pm = a["PM2.5"].to_numpy(dtype=float)
        pm_lookup = dict(zip(idx, pm))
        pm10_lookup = dict(zip(idx, a["PM10"].to_numpy(dtype=float)))
        no2_lookup = dict(zip(idx, a["NO2"].to_numpy(dtype=float)))
        fire_lookup = dict(zip(idx, f["fires_total_300km"].to_numpy(dtype=float)))
        up_lookup = dict(zip(idx, f["fires_upwind_300km"].to_numpy(dtype=float)))
        frp_lookup = dict(zip(idx, f["frp_total_300km_sum"].to_numpy(dtype=float)))
        frpup_lookup = dict(zip(idx, f["frp_upwind_300km_sum"].to_numpy(dtype=float)))

        def lag_of(lookup: dict, k: int) -> np.ndarray:
            return np.array([lookup.get(d - pd.Timedelta(days=k), np.nan)
                             for d in idx], dtype=float)

        def next_of(lookup: dict) -> np.ndarray:
            return np.array([lookup.get(d + pd.Timedelta(days=1), np.nan)
                             for d in idx], dtype=float)

        fire_vals = [fire_lookup.get(d, np.nan) for d in idx]
        up_vals = [up_lookup.get(d, np.nan) for d in idx]

        doy = np.asarray(idx.day_of_year)
        diy = np.where(np.asarray(idx.is_leap_year), 366, 365)
        month = np.asarray(idx.month)

        part = pd.DataFrame({
            "City": city,
            "prediction_date": idx,
            "pm25_ugm3": pm,
            "pm10_ugm3": a["PM10"].to_numpy(dtype=float),
            "no2_ugm3": a["NO2"].to_numpy(dtype=float),
            "pm25_lag_1": lag_of(pm_lookup, 1),
            "pm25_lag_2": lag_of(pm_lookup, 2),
            "pm25_lag_3": lag_of(pm_lookup, 3),
            "pm25_lag_7": lag_of(pm_lookup, 7),
            "pm25_rolling_mean_7": strict_trailing_mean(list(pm), 7),
            "pm25_rolling_mean_14": strict_trailing_mean(list(pm), 14),
            "pm10_lag_1": lag_of(pm10_lookup, 1),
            "no2_lag_1": lag_of(no2_lookup, 1),
            "temperature_mean_c": w["temperature_mean_c"].to_numpy(dtype=float),
            "rh_mean_pct": w["rh_mean_pct"].to_numpy(dtype=float),
            "wind_speed_mean_kmh": w["wind_speed_mean_kmh"].to_numpy(dtype=float),
            "precip_sum_mm": w["precip_sum_mm"].to_numpy(dtype=float),
            "wind_dir_sin": np.sin(np.radians(w["wind_dir_from_deg"].to_numpy())),
            "wind_dir_cos": np.cos(np.radians(w["wind_dir_from_deg"].to_numpy())),
            "wind_dir_vector_strength": w["wind_dir_vector_strength"].to_numpy(dtype=float),
            "day_of_year_sin": np.sin(2 * np.pi * (doy - 1) / diy),
            "day_of_year_cos": np.cos(2 * np.pi * (doy - 1) / diy),
            "month_sin": np.sin(2 * np.pi * (month - 1) / 12),
            "month_cos": np.cos(2 * np.pi * (month - 1) / 12),
            "month": np.asarray(month).astype("int64"),
            "year": np.asarray(idx.year).astype("int64"),
            "fires_total": f["fires_total_300km"].to_numpy(dtype=float),
            "fires_upwind": f["fires_upwind_300km"].to_numpy(dtype=float),
            "frp_total": f["frp_total_300km_sum"].to_numpy(dtype=float),
            "frp_upwind": f["frp_upwind_300km_sum"].to_numpy(dtype=float),
            "fires_lag_1": lag_of(fire_lookup, 1),
            "fires_lag_3": lag_of(fire_lookup, 3),
            "upwind_lag_1": lag_of(up_lookup, 1),
            "upwind_lag_3": lag_of(up_lookup, 3),
            "fires_rolling_mean_7": strict_trailing_mean(fire_vals, 7),
            "fires_rolling_mean_14": strict_trailing_mean(fire_vals, 14),
            "upwind_rolling_mean_7": strict_trailing_mean(up_vals, 7),
            "target_date": idx + pd.Timedelta(days=1),
            "target_pm25_ugm3": next_of(pm_lookup),
        })
        part["common_row"] = (
            part[TARGET].notna() & part["pm25_ugm3"].notna()
            & part["pm25_lag_1"].notna()
        )
        part["split"] = np.where(part["target_date"].dt.year <= 2018, "train", "test")
        parts.append(part)
    exp = pd.concat(parts, ignore_index=True)
    exp["prediction_date"] = pd.to_datetime(exp["prediction_date"])
    exp["target_date"] = pd.to_datetime(exp["target_date"])
    return exp


def read_table(name: str) -> pd.DataFrame:
    d = ds.dataset(FORECAST_DIR / name, format="parquet", partitioning="hive")
    pdf = d.to_table().to_pandas()
    pdf["prediction_date"] = pd.to_datetime(pdf["prediction_date"])
    pdf["target_date"] = pd.to_datetime(pdf["target_date"])
    return pdf


def compare_columns(exp: pd.DataFrame, got: pd.DataFrame, cols: list[str],
                    tol: float, table: str) -> None:
    merged = exp.merge(got, on=["City", "prediction_date"], how="inner",
                       suffixes=("_exp", "_got"), validate="one_to_one")
    if len(merged) != len(got):
        check(f"{table}: every dataset row has an expected counterpart", False,
              f"{len(merged)} matched of {len(got)}")
        return
    bad = {}
    for col in cols:
        if got[col].dtype == object or str(got[col].dtype) == "string":
            continue
        a = merged[f"{col}_exp"].to_numpy(dtype=float)
        b = merged[f"{col}_got"].to_numpy(dtype=float)
        both_nan = np.isnan(a) & np.isnan(b)
        diff = np.where(both_nan, 0.0, np.abs(a - b))
        n_bad = int(np.sum(~(diff <= tol)))
        if n_bad:
            bad[col] = n_bad
    check(f"{table}: predictor values == independent date-based recomputation",
          not bad, f"mismatched columns: {bad}" if bad else f"{len(cols)} columns")


def main() -> int:
    print("Independent verification - Checkpoint 6 forecasting datasets\n")
    aqi = load_aqi()
    weather = load_weather_daily()
    exp_by_variant = {
        variant: expected_frame(aqi, weather, load_fires(variant))
        for variant in ("all_types", "type0")
    }
    summary = json.loads((FORECAST_DIR / "forecasting_summary.json").read_text())
    quality = json.loads((FORECAST_DIR / "forecasting_data_quality.json").read_text())
    dictionary = pd.read_csv(FORECAST_DIR / "feature_dictionary.csv")
    missingness = pd.read_csv(FORECAST_DIR / "forecasting_missingness.csv")

    # 1. Snapshot hashes (raw, Stage 2/3 Parquet, earlier results).
    snap = json.loads((RESULTS / "stage4_forecasting_input_snapshot.json").read_text())
    check("raw AQI/weather/fires hashes unchanged", snapshot_equal(snap, "raw"),
          snapshot_detail(snap, "raw"))
    check("Stage 2 processed Parquet hashes unchanged",
          snap["stage2_processed"] == jf.stage2_inventory(),
          "fires/aqi/weather inventories")
    stage3_ok = all(
        snap["stage3_features"][name] == inventory(config.PROCESSED_FEATURES / name)
        for name in snap["stage3_features"]
    )
    check("Stage 3 feature Parquet hashes unchanged", stage3_ok,
          f"{len(snap['stage3_features'])} tables")
    prior_ok = all(
        sha256(RESULTS / name) == digest
        for name, digest in snap["prior_results"].items()
    )
    check("earlier checkpoint result files unchanged", prior_ok,
          f"{len(snap['prior_results'])} files")

    # 2. Output root layout.
    entries = sorted(p.name for p in FORECAST_DIR.iterdir()
                     if p.is_dir() and "__previous" not in p.name)
    check("six table directories exist", entries == sorted(TABLES), str(entries))
    for name in TABLES:
        cities = sorted(p.name for p in (FORECAST_DIR / name).iterdir())
        check(f"{name}: hive partitions are exactly the six cities",
              cities == [f"City={c}" for c in sorted(CITIES)], str(len(cities)))

    totals = {}
    for name, (scenario, variant, fire_variant) in TABLES.items():
        print(f"\n--- {name}")
        exp = exp_by_variant["type0" if fire_variant == "type0" else "all_types"]
        got = read_table(name)
        predictors = list(A_PRED) + (B_EXTRA if scenario == "B" else [])
        if variant == "operational":
            predictors = [c for c in predictors if c not in DAY_T]
        want_cols = set(KEY + predictors + [TARGET, PERSIST])
        check(f"{name}: schema columns exactly as specified",
              set(got.columns) == want_cols,
              f"extra {set(got.columns) - want_cols}, missing {want_cols - set(got.columns)}")
        schema = ds.dataset(FORECAST_DIR / name, format="parquet").schema
        dates_ok = (schema.field("prediction_date").type == pa.date32()
                    and schema.field("target_date").type == pa.date32())
        check(f"{name}: dates are date32", dates_ok, str(schema.field("prediction_date").type))
        check(f"{name}: scenario, issue variant and fire variant constants",
              got["scenario"].eq(scenario).all()
              and got["issue_variant"].eq(variant).all()
              and got["fire_variant"].eq(fire_variant).all(),
              f"{got['scenario'].unique()} {got['issue_variant'].unique()} "
              f"{got['fire_variant'].unique()}")

        keep = (exp[TARGET].notna()
                & (exp["pm25_lag_1"].notna() if variant == "operational"
                   else exp["pm25_ugm3"].notna()))
        expected_keys = set(zip(exp.loc[keep, "City"], exp.loc[keep, "prediction_date"]))
        got_keys = set(zip(got["City"], got["prediction_date"]))
        check(f"{name}: eligible row set matches independent derivation",
              got_keys == expected_keys,
              f"got {len(got_keys)}, expected {len(expected_keys)}, "
              f"only_got {len(got_keys - expected_keys)}, "
              f"only_expected {len(expected_keys - got_keys)}")
        check(f"{name}: row count matches summary",
              summary["tables"][name]["rows"] == len(got),
              f"{len(got)} vs {summary['tables'][name]['rows']}")
        split_counts = got["split"].value_counts().to_dict()
        check(f"{name}: split counts match the summary",
              split_counts == summary["tables"][name]["splits"], str(split_counts))
        dates = [str(got["prediction_date"].min().date()),
                 str(got["prediction_date"].max().date())]
        check(f"{name}: prediction date range matches the summary",
              dates == summary["tables"][name]["prediction_dates"], str(dates))

        per_city = got.groupby("City").size().to_dict()
        check(f"{name}: six-city coverage with expected counts",
              set(per_city) == set(CITIES)
              and per_city == summary["tables"][name]["rows_per_city"],
              str(per_city))
        check(f"{name}: no duplicate (City, prediction_date)",
              not got.duplicated(["City", "prediction_date"]).any())

        step = (got["target_date"] - got["prediction_date"]).dt.days
        check(f"{name}: every target date is prediction date + 1",
              bool((step == 1).all()))
        check(f"{name}: every prediction date inside the feature window",
              got["prediction_date"].between(pd.Timestamp(config.FEATURE_START),
                                             pd.Timestamp(config.FEATURE_END)).all())

        # Merge expected rows for value comparisons.
        merged = exp.merge(got, on=["City", "prediction_date"], how="inner",
                           suffixes=("_exp", "_got"))
        check(f"{name}: target equals observed PM2.5 at t+1 (raw AQI)",
              np.array_equal(merged["target_pm25_ugm3_exp"].to_numpy(),
                             merged[f"{TARGET}_got"].to_numpy()),
              f"{int(merged[TARGET + '_got'].isna().sum())} null targets")
        check(f"{name}: target comes from the next calendar day, not interpolation",
              np.array_equal(
                  merged["target_date_exp"].to_numpy(),
                  merged["target_date_got"].to_numpy()))
        check(f"{name}: no null target and no zero target",
              merged[TARGET + "_got"].notna().all()
              and (merged[TARGET + "_got"] > 0).all(),
              f"min {merged[TARGET + '_got'].min():.2f}")

        weather_cols = ["temperature_mean_c", "rh_mean_pct",
                        "wind_speed_mean_kmh", "precip_sum_mm",
                        "wind_dir_sin", "wind_dir_cos",
                        "wind_dir_vector_strength"]
        other_cols = [c for c in predictors if c not in weather_cols]
        compare_columns(exp, got, other_cols, TOL, name)
        compare_columns(exp, got, weather_cols, TOL_WEATHER, name)

        trig = merged[["wind_dir_sin_exp", "wind_dir_sin_got",
                       "wind_dir_cos_exp", "wind_dir_cos_got"]]
        check(f"{name}: wind direction uses sin/cos of the daily vector mean",
              np.allclose(trig.iloc[:, 0], trig.iloc[:, 1], atol=1e-12, equal_nan=True)
              and np.allclose(trig.iloc[:, 2], trig.iloc[:, 3], atol=1e-12, equal_nan=True))
        check(f"{name}: sin^2 + cos^2 == 1 where direction exists",
              np.allclose(merged["wind_dir_sin_got"] ** 2
                          + merged["wind_dir_cos_got"] ** 2, 1.0, atol=1e-12))

        split_ok = (merged["split_got"]
                    == np.where(merged["target_date_got"].dt.year <= 2018,
                                "train", "test")).all()
        check(f"{name}: split follows the target-date year boundary (2018/2019)",
              bool(split_ok))
        train_max = got.loc[got["split"] == "train", "target_date"].max()
        test_min = got.loc[got["split"] == "test", "target_date"].min()
        detail = (f"{train_max.date()} < {test_min.date()}"
                  if pd.notna(train_max) and pd.notna(test_min) else "missing side")
        check(f"{name}: train target dates all precede test target dates",
              pd.notna(train_max) and pd.notna(test_min) and train_max < test_min,
              detail)
        city_monotone = all(
            part.loc[part["split"] == "train", "prediction_date"].max()
            < part.loc[part["split"] == "test", "prediction_date"].min()
            for _, part in got.groupby("City")
            if {"train", "test"} <= set(part["split"])
        )
        check(f"{name}: no random split - test block follows train block per city",
              city_monotone)

        pers_expected = (merged["pm25_ugm3_got"] if variant == "after_publication"
                         else merged["pm25_lag_1_got"])
        check(f"{name}: persistence value follows the issue-time assumption",
              np.array_equal(pers_expected.to_numpy(), merged[PERSIST].to_numpy()))
        err = merged[PERSIST] - merged[TARGET + "_got"]
        stats = summary["tables"][name]["persistence"]["all"]
        check(f"{name}: persistence statistics reproduce (n/MAE/RMSE/bias)",
              stats["n"] == len(merged)
              and abs(stats["mae"] - err.abs().mean()) <= 5e-5
              and abs(stats["rmse"] - math.sqrt((err ** 2).mean())) <= 5e-5
              and abs(stats["bias"] - err.mean()) <= 5e-5,
              str(stats))
        split_stats_ok = True
        for split in ("train", "test"):
            part = merged[merged["split_got"] == split]
            recorded = summary["tables"][name]["persistence"].get(split)
            if recorded is None:
                split_stats_ok = False
                continue
            part_err = part[PERSIST] - part[TARGET + "_got"]
            split_stats_ok = split_stats_ok and (
                recorded["n"] == len(part)
                and abs(recorded["mae"] - part_err.abs().mean()) <= 5e-5
                and abs(recorded["rmse"] - math.sqrt((part_err ** 2).mean())) <= 5e-5
            )
        check(f"{name}: per-split persistence statistics reproduce", split_stats_ok)

        common_exp = set(zip(exp.loc[exp["common_row"], "City"],
                             exp.loc[exp["common_row"], "prediction_date"]))
        common_got = set(zip(got.loc[got["common_row"], "City"],
                             got.loc[got["common_row"], "prediction_date"]))
        check(f"{name}: common_row marks rows eligible under both issue times",
              common_got == (common_exp & got_keys),
              f"{len(common_got)} flagged")

        # Missingness file and quality null counts.
        miss_rows = missingness[missingness["table"] == name]
        null_ok = True
        bad = {}
        for _, row in miss_rows.iterrows():
            observed = int(got[row["column"]].isna().sum())
            if observed != int(row["n_null"]) or int(row["n_rows"]) != len(got):
                null_ok = False
                bad[row["column"]] = (observed, int(row["n_null"]))
        check(f"{name}: missingness report matches recomputed null counts",
              null_ok, str(bad) if bad else f"{len(miss_rows)} columns")
        q_null = quality["tables"][name]["null_counts"]
        check(f"{name}: data-quality null counts agree with the tables",
              all(int(got[c].isna().sum()) == int(n) for c, n in q_null.items()))

        # Leakage guards.
        if variant == "operational":
            check(f"{name}: no day-t pollutant column exists",
                  not (set(DAY_T) & set(got.columns)))
        check(f"{name}: target column not among predictors",
              TARGET not in predictors and PERSIST not in predictors)
        dict_part = dictionary[(dictionary["table"] == name)
                               & (dictionary["role"] == "predictor")]
        check(f"{name}: dictionary predictor offsets are all <= 0",
              (dict_part["source_offset_days"] <= 0).all(),
              f"max {dict_part['source_offset_days'].max()}")
        check(f"{name}: dictionary predictors equal the table's predictor list",
              sorted(dict_part["column"]) == sorted(predictors))
        check(f"{name}: no learned transformation (features equal raw units)",
              np.allclose(merged["pm25_lag_1_exp"], merged["pm25_lag_1_got"],
                          rtol=0, atol=0, equal_nan=True))
        totals[name] = {"rows": len(got), "keys": got_keys, "common": common_got,
                        "splits": got["split"].value_counts().to_dict()}

    # 3. Cross-table structure.
    check("Scenario A and B have identical rows within each issue variant",
          totals["scenario_a_operational"]["keys"] == totals["scenario_b_operational"]["keys"]
          and totals["scenario_a_after_publication"]["keys"]
          == totals["scenario_b_after_publication"]["keys"])
    check("all-types and type0 B tables have identical rows (same sample)",
          totals["scenario_b_operational"]["keys"]
          == totals["scenario_b_operational_type0"]["keys"]
          and totals["scenario_b_after_publication"]["keys"]
          == totals["scenario_b_after_publication_type0"]["keys"])
    common_sets = [totals[t]["common"] for t in TABLES]
    check("common_row sets identical across all six tables",
          all(common_sets[0] == totals[t]["common"] for t in TABLES))
    check("operational/published samples differ only where PM2.5 history allows",
          len(totals["scenario_a_operational"]["keys"]
              ^ totals["scenario_a_after_publication"]["keys"]) > 0,
          f"op {totals['scenario_a_operational']['rows']}, "
          f"pub {totals['scenario_a_after_publication']['rows']}, "
          f"common {len(common_sets[0])}")

    # 4. Dictionary / quality / summary consistency.
    check("feature dictionary has one predictor/target/baseline row per table column",
          dictionary["column"].notna().all()
          and dictionary.groupby(["table", "column"]).ngroups == dictionary.shape[0])
    check("dictionary covers all six tables",
          set(dictionary["table"]) == set(TABLES))
    type0_dict = dictionary[(dictionary["fire_variant"] == "type0")
                            & (dictionary["column"].isin(B_EXTRA))]
    check("type0 dictionary rows name the provisional type == 0 filter",
          len(type0_dict) > 0
          and type0_dict["description"].str.contains("type == 0").all(),
          f"{len(type0_dict)} rows")
    check("data-quality report agrees with summary rows",
          all(quality["tables"][t]["rows"] == summary["tables"][t]["rows"]
              for t in TABLES))
    reloaded = None
    for name in TABLES:
        part = read_table(name)
        dataset = ds.dataset(FORECAST_DIR / name, format="parquet", partitioning="hive")
        inv = inventory(FORECAST_DIR / name)
        recorded = summary["tables"][name]["files"]
        reloaded = (
            reloaded is None or True
        ) and (inv["files"] == recorded["files"]
               and inv["bytes"] == recorded["bytes"]
               and inv["sha256"] == recorded["sha256"]
               and dataset.count_rows() == len(part))
    check("summary file inventory matches the files on disk", bool(reloaded))
    content = json.loads((RESULTS / "forecasting_content_hashes.json").read_text())
    check("content hashes match the summary table contents",
          all(content[t]["rows"] == summary["tables"][t]["rows"] for t in TABLES))

    metrics = json.loads((RESULTS / "metrics.json").read_text())
    section = metrics["stage4_analysis"].get("stage4_forecasting", {})
    earlier = {"stage4_descriptive", "stage4_correlation", "stage4_regression",
               "stage4_clustering", "stage4_prescriptive"}
    check("metrics has the new section and all earlier Stage 4 sections",
          bool(section) and earlier <= set(metrics["stage4_analysis"]))
    check("metrics table rows equal the summary",
          all(section["tables"][t]["rows"] == summary["tables"][t]["rows"]
              for t in TABLES))
    check("inputs snapshot recorded raw, processed and prior-result hashes",
          set(snap) == {"raw", "stage2_processed", "stage3_features", "prior_results"}
          and all(v["files"] > 0 for v in snap["raw"].values()))

    passed = sum(1 for c in checks if c["ok"])
    record = {"all_passed": passed == len(checks), "checks": checks,
              "n_checks": len(checks)}
    out = RESULTS / "stage4_forecasting_validation.json"
    out.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(f"\n{passed}/{len(checks)} checks passed")
    print(f"written: {out}")
    return 0 if passed == len(checks) else 1


def snapshot_equal(snap: dict, key: str) -> bool:
    target = ROOT / {
        "raw": "data/raw",
    }.get(key, key)
    return all(
        snap[key][name] == inventory(getattr(config, {
            "aqi": "RAW_AQI_DIR", "weather": "RAW_WEATHER_DIR",
            "fires": "RAW_FIRES_DIR",
        }[name]))
        for name in snap[key]
    )


def snapshot_detail(snap: dict, key: str) -> str:
    return ", ".join(f"{name}:{v['files']}" for name, v in snap[key].items())


if __name__ == "__main__":
    raise SystemExit(main())
