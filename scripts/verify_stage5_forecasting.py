"""Independent verifier for Stage 5 (next-day PM2.5 forecasting models).

Recomputes everything from the six approved forecasting datasets, the stored
per-row predictions and the result tables. It imports no producer code: the
metrics, medians, scaler statistics, banding, deltas and verdicts below are
implemented here from scratch with pandas/numpy.

Checks (grouped):
  A. dataset / prediction alignment, split boundary, target and persistence
     alignment against the Stage 3 feature table;
  B. approved feature sets and proof that imputation/scaling used training
     rows only (medians, means and standard deviations recomputed on train);
  C. MAE/RMSE/R2/bias/residual percentiles for every table x split x model,
     per-city, per-PM2.5-band, fire-scenario and issue-time deltas, verdicts;
  D. feature importances and linear coefficients (internal consistency);
  E. model artifacts (file inventory and hashes), figures;
  F. input integrity (raw, Stage 2, Stage 3, forecasting tables, earlier
     results and earlier metrics sections) and the determinism record.

Writes results/stage5_forecasting_validation.json, exits 0 only if every
check passes.

    python -B scripts/verify_stage5_forecasting.py
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.dataset as ds

ROOT = Path(__file__).resolve().parents[1]
FORECAST = ROOT / "data" / "processed" / "forecasting"
FEATURES = ROOT / "data" / "processed" / "features"
RESULTS = ROOT / "results"
RES5 = RESULTS / "forecasting"
FIGURES = RESULTS / "figures"
MODELS = ROOT / "models" / "forecasting"

CITY_ORDER = ["Delhi", "Gurugram", "Amritsar", "Chandigarh", "Jaipur",
              "Lucknow"]
TABLES = {
    "scenario_a_operational": ("A", "operational", "none"),
    "scenario_a_after_publication": ("A", "after_publication", "none"),
    "scenario_b_operational": ("B", "operational", "all_types"),
    "scenario_b_after_publication": ("B", "after_publication", "all_types"),
    "scenario_b_operational_type0": ("B", "operational", "type0"),
    "scenario_b_after_publication_type0": ("B", "after_publication", "type0"),
}
MODELS = ("persistence", "linear_regression", "random_forest",
          "gradient_boosting")
TRAINED = ("linear_regression", "random_forest", "gradient_boosting")
PRED_COL = {
    "linear_regression": "lr_prediction",
    "random_forest": "rf_prediction",
    "gradient_boosting": "gb_prediction",
}
TARGET = "target_pm25_ugm3"
PERSIST = "persistence_pred_pm25"
SPLIT_BOUNDARY_YEAR = 2018
METRIC_KEYS = ("n", "mae", "rmse", "r2", "bias", "resid_p05", "resid_p25",
               "resid_p50", "resid_p75", "resid_p95")
DAY_T = ("pm25_ugm3", "pm10_ugm3", "no2_ugm3")
FIRE_COLS = ("fires_total", "fires_upwind", "frp_total", "frp_upwind",
             "fires_lag_1", "fires_lag_3", "upwind_lag_1", "upwind_lag_3",
             "fires_rolling_mean_7", "fires_rolling_mean_14",
             "upwind_rolling_mean_7")
BANDS = [(0, 30, "0-30"), (30, 60, "30-60"), (60, 90, "60-90"),
         (90, 120, "90-120"), (120, 250, "120-250"), (250, 1e9, ">250")]
TOL = 1e-4

checks: list[dict] = []


def check(name: str, ok: bool, detail="") -> bool:
    ok = bool(ok)
    checks.append({"check": name, "ok": ok, "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""))
    return ok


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
        "bytes": int(sum(p.stat().st_size for p in files)),
        "sha256": {p.relative_to(path).as_posix(): sha256(p) for p in files},
    }


def block(y, p) -> dict:
    y = np.asarray(y, dtype=float)
    p = np.asarray(p, dtype=float)
    err = p - y
    n = int(len(err))
    sse = float(np.sum(err ** 2))
    sst = float(np.sum((y - y.mean()) ** 2))
    p05, p25, p50, p75, p95 = np.percentile(err, [5, 25, 50, 75, 95])
    return {
        "n": n,
        "mae": float(np.mean(np.abs(err))),
        "rmse": math.sqrt(sse / n),
        "r2": 1.0 - sse / sst if sst > 0 else float("nan"),
        "bias": float(np.mean(err)),
        "resid_p05": float(p05), "resid_p25": float(p25),
        "resid_p50": float(p50), "resid_p75": float(p75),
        "resid_p95": float(p95),
    }


def same(value, expected, tol=TOL) -> bool:
    try:
        return abs(float(value) - float(expected)) <= tol
    except (TypeError, ValueError):
        return value == expected


def load_prediction(name: str) -> pd.DataFrame:
    pdf = pd.read_csv(RES5 / f"predictions_{name}.csv")
    for col in ("prediction_date", "target_date"):
        pdf[col] = pdf[col].astype(str)
    pdf["City"] = pdf["City"].astype(str)
    pdf["split"] = pdf["split"].astype(str)
    pdf["common_row"] = pdf["common_row"].astype(bool)
    return pdf


def load_dataset(name: str) -> pd.DataFrame:
    pdf = ds.dataset(FORECAST / name, format="parquet",
                     partitioning="hive").to_table().to_pandas()
    for col in ("prediction_date", "target_date"):
        pdf[col] = pdf[col].astype(str)
    pdf["City"] = pdf["City"].astype(str)
    pdf["split"] = pdf["split"].astype(str)
    pdf["common_row"] = pdf["common_row"].astype(bool)
    return pdf


def main() -> int:
    summary = json.loads(
        (RES5 / "evaluation_summary.json").read_text(encoding="utf-8"))
    published = json.loads(
        (FORECAST / "forecasting_summary.json").read_text(encoding="utf-8"))
    comparison = pd.read_csv(RES5 / "model_comparison.csv")
    per_city = pd.read_csv(RES5 / "per_city_metrics.csv")
    bands = pd.read_csv(RES5 / "metrics_by_pm25_band.csv")
    importance = pd.read_csv(RES5 / "feature_importance.csv")
    coefficients = pd.read_csv(RES5 / "linear_coefficients.csv")
    fire_city = pd.read_csv(RES5 / "fire_scenario_by_city.csv")
    issue_city = pd.read_csv(RES5 / "issue_time_by_city.csv")
    metrics_doc = json.loads(
        (RESULTS / "metrics.json").read_text(encoding="utf-8"))

    prd, dat = {}, {}
    for name, (scenario, issue, fire) in TABLES.items():
        prd[name] = load_prediction(name)
        dat[name] = load_dataset(name)

    # ---- A. alignment and split -----------------------------------------
    for name in TABLES:
        p, d = prd[name], dat[name]
        unique = not p.duplicated(["City", "prediction_date"]).any()
        check(f"{name}: rows and unique city-days",
              len(p) == len(d) == int(summary["tables"][name]["rows"])
              and unique
              and set(p["City"]) == set(CITY_ORDER),
              f"pred={len(p)}, data={len(d)}, unique={unique}")
        merged = p.merge(d, on=["City", "prediction_date"], suffixes=("_p", "_d"))
        check(f"{name}: target/persistence equal the dataset row",
              len(merged) == len(p)
              and np.allclose(merged[TARGET + "_p"], merged[TARGET + "_d"],
                              atol=1e-9, rtol=0)
              and np.allclose(merged[PERSIST + "_p"], merged[PERSIST + "_d"],
                              atol=1e-9, rtol=0),
              f"merged={len(merged)}")
        date_ok = (pd.to_datetime(p["target_date"])
                   - pd.to_datetime(p["prediction_date"])).dt.days.eq(1).all()
        check(f"{name}: target_date = prediction_date + 1 day", date_ok)
        year = pd.to_datetime(p["target_date"]).dt.year
        rule = np.where(year <= SPLIT_BOUNDARY_YEAR, "train", "test")
        check(f"{name}: split follows target year <= 2018 / 2019-2020",
              (rule == p["split"].to_numpy()).all()
              and p.loc[p.split == "train", "target_date"].max()
              < p.loc[p.split == "test", "target_date"].min(),
              f"train max {p.loc[p.split == 'train', 'target_date'].max()}, "
              f"test min {p.loc[p.split == 'test', 'target_date'].min()}")
        exp = summary["tables"][name]["city_counts"]
        got = {c: {"train": int(((p["split"] == "train") & (p["City"] == c)).sum()),
                   "test": int(((p["split"] == "test") & (p["City"] == c)).sum())}
               for c in CITY_ORDER}
        check(f"{name}: per-city train/test counts equal the summary",
              got == exp, f"train total {sum(v['train'] for v in got.values())}")
        check(f"{name}: no null predictions / target / persistence",
              p[list(PRED_COL.values()) + [TARGET, PERSIST]].notna().all().all())
        check(f"{name}: issue and fire variant columns are constant",
              set(d["issue_variant"]) == {TABLES[name][1]}
              and set(d["fire_variant"]) == {TABLES[name][2]})
        if TABLES[name][1] == "operational":
            check(f"{name}: operational rows never contain day-t pollutants",
                  not (set(DAY_T) & set(p.columns)))

    # Target and persistence alignment against the Stage 3 feature table.
    feat = ds.dataset(FEATURES / "city_daily_features_all_types",
                      format="parquet",
                      partitioning="hive").to_table(
        columns=["City", "Date", "pm25_ugm3"]).to_pandas()
    feat["City"] = feat["City"].astype(str)
    feat["date"] = pd.to_datetime(feat["Date"]).dt.strftime("%Y-%m-%d")
    pm = feat.set_index(["City", "date"])["pm25_ugm3"]

    for name in TABLES:
        p = prd[name]
        tgt = pm.reindex(pd.MultiIndex.from_arrays(
            [p["City"], p["target_date"]])).to_numpy()
        prev = pm.reindex(pd.MultiIndex.from_arrays(
            [p["City"], (pd.to_datetime(p["prediction_date"])
                         - pd.Timedelta(days=1)).dt.strftime("%Y-%m-%d")]
        )).to_numpy()
        now = pm.reindex(pd.MultiIndex.from_arrays(
            [p["City"], p["prediction_date"]])).to_numpy()
        expected = now if TABLES[name][1] == "after_publication" else prev
        check(f"{name}: target equals measured PM2.5 on day t+1",
              np.allclose(tgt, p[TARGET].to_numpy(), atol=1e-9, rtol=0),
              f"n={len(p)}")
        check(f"{name}: persistence equals "
              f"{'PM2.5(t)' if TABLES[name][1] == 'after_publication' else 'PM2.5(t-1)'}",
              np.allclose(expected, p[PERSIST].to_numpy(), atol=1e-9, rtol=0))

    # Persistence figures published by the forecasting dataset stage.
    for name in TABLES:
        p, d = prd[name], dat[name]
        for split in ("train", "test"):
            part = d[d["split"] == split]
            own = block(part[TARGET], part[PERSIST])
            pub = published["tables"][name]["persistence"][split]
            row = comparison[(comparison["table"] == name)
                             & (comparison["split"] == split)
                             & (comparison["model"] == "persistence")].iloc[0]
            check(f"{name}/{split}: persistence matches the published dataset "
                  f"and the comparison table",
                  own["n"] == int(pub["n"]) == int(row["n"])
                  and same(own["mae"], pub["mae"])
                  and same(own["mae"], row["mae"])
                  and same(own["rmse"], row["rmse"]),
                  f"mae {own['mae']:.4f} vs published {pub['mae']}")

    # ---- B. features and train-only preprocessing -----------------------
    for name, (scenario, issue, fire) in TABLES.items():
        d = dat[name]
        pre = summary["tables"][name]["preprocessing"]
        predictors = pre["predictors"]
        expected = list(predictors)
        structural = (
            (not (set(predictors) & set(DAY_T))) if issue == "operational"
            else set(DAY_T) <= set(predictors))
        structural &= (not (set(predictors) & set(FIRE_COLS))) if scenario == "A" \
            else (set(FIRE_COLS) <= set(predictors))
        check(f"{name}: approved predictor set matches scenario/issue time",
              structural and list(published["tables"][name]["predictors"])
              == predictors,
              f"{len(predictors)} predictors")
        train = d[d["split"] == "train"]
        test = d[d["split"] == "test"]
        indicators = [c for c in predictors if train[c].isna().any()]
        test_only = [c for c in predictors
                     if d[c].isna().any() and not train[c].isna().any()]
        check(f"{name}: missing indicators = columns null in training",
              indicators == pre["indicators"] and test_only == [],
              f"{len(indicators)} indicators")
        med_ok, mean_ok, std_ok = [], [], []
        for col in pre["medians"]:
            med = float(train[col].median())
            med_ok.append(same(med, pre["medians"][col], 1e-9))
            filled = train[col].fillna(med).astype(float)
            mean_ok.append(same(filled.mean(), pre["scaler_mean"][col], 1e-8))
            std = float(filled.std(ddof=0))
            std_ok.append(abs(std - pre["scaler_std"][col]) <= 1e-8 + 1e-9 * abs(std))
        check(f"{name}: imputation medians fitted on training rows only",
              all(med_ok) and len(pre["medians"]) > 0,
              f"{len(med_ok)} columns")
        check(f"{name}: scaler mean and std are training statistics",
              all(mean_ok) and all(std_ok),
              f"{len(mean_ok)} columns")
        # a full-data median differs somewhere, so train-only is really train-only
        differs = [c for c in pre["medians"]
                   if abs(float(d[c].median()) - pre["medians"][c]) > 1e-9]
        check(f"{name}: full-data medians would differ (train-only rule bites)",
              bool(differs), f"{len(differs)} columns differ")
        check(f"{name}: feature and scaled feature lists",
              pre["features"] == predictors
              + [f"{c}__missing" for c in pre["indicators"]]
              and pre["scaled_features"]
              == [f"z__{c}" for c in predictors]
              + [f"{c}__missing" for c in pre["indicators"]])

    # ---- C. metrics ------------------------------------------------------
    bad = []
    for name in TABLES:
        p = prd[name]
        scopes = {
            "train": p["split"] == "train",
            "test": p["split"] == "test",
            "test_common": (p["split"] == "test") & p["common_row"],
        }
        for split, mask in scopes.items():
            part = p[mask]
            for model in MODELS:
                column = PERSIST if model == "persistence" else PRED_COL[model]
                own = block(part[TARGET], part[column])
                row = comparison[(comparison["table"] == name)
                                 & (comparison["split"] == split)
                                 & (comparison["model"] == model)]
                if len(row) != 1:
                    bad.append(f"{name}/{split}/{model}: row missing")
                    continue
                row = row.iloc[0]
                for key in METRIC_KEYS:
                    if not same(own[key], row[key], TOL):
                        bad.append(f"{name}/{split}/{model}/{key}: "
                                   f"{own[key]} vs {row[key]}")
                base = comparison[(comparison["table"] == name)
                                  & (comparison["split"] == split)
                                  & (comparison["model"] == "persistence")
                                  ]["mae"].iloc[0]
                if not same(own["mae"] - base, row["mae_delta_vs_persistence"],
                            TOL):
                    bad.append(f"{name}/{split}/{model}: delta")
    check("MAE/RMSE/R2/bias/residual percentiles recomputed for all "
          "table x split x model", not bad, f"{len(bad)} mismatches: {bad[:3]}")

    # Per city.
    bad = []
    for name in TABLES:
        p = prd[name]
        for city in CITY_ORDER:
            part = p[(p["split"] == "test") & (p["City"] == city)]
            n_train = int(((p["split"] == "train") & (p["City"] == city)).sum())
            for model in MODELS:
                column = PERSIST if model == "persistence" else PRED_COL[model]
                own = block(part[TARGET], part[column])
                row = per_city[(per_city["table"] == name)
                               & (per_city["City"] == city)
                               & (per_city["model"] == model)]
                if len(row) != 1:
                    bad.append(f"{name}/{city}/{model}: missing")
                    continue
                row = row.iloc[0]
                status = ("pooled_train" if n_train > 0
                          else "test_only_no_city_training")
                if (int(row["n"]) != own["n"] or int(row["n_train_city"]) != n_train
                        or row["city_model_status"] != status
                        or not same(row["mae"], own["mae"])
                        or not same(row["rmse"], own["rmse"])):
                    bad.append(f"{name}/{city}/{model}")
    check("per-city metrics and city coverage recomputed (Chandigarh has 0 "
          "training rows)", not bad, f"{len(bad)} mismatches: {bad[:3]}")
    ch = per_city[per_city["City"] == "Chandigarh"]
    check("Chandigarh is reported as test-only, never as a trained city model",
          (ch["n_train_city"] == 0).all()
          and (ch["city_model_status"] == "test_only_no_city_training").all()
          and "not a Chandigarh-specific trained model"
          in summary["city_coverage"]["chandigarh"])

    # PM2.5 bands.
    bad = []
    for name in TABLES:
        p = prd[name]
        part = p[p["split"] == "test"].copy()
        part["_band"] = ""
        values = part[TARGET].to_numpy(dtype=float)
        for low, high, label in BANDS:
            part.loc[(values >= low) & (values < high), "_band"] = label
        if (part["_band"] == "").any():
            bad.append(f"{name}: unbanded target")
        for _, _, label in BANDS:
            chunk = part[part["_band"] == label]
            for model in MODELS:
                column = PERSIST if model == "persistence" else PRED_COL[model]
                own = block(chunk[TARGET], chunk[column])
                row = bands[(bands["table"] == name)
                            & (bands["band"] == label)
                            & (bands["model"] == model)]
                if len(row) != 1 or int(row["n"].iloc[0]) != own["n"] \
                        or not same(row["mae"].iloc[0], own["mae"]):
                    bad.append(f"{name}/{label}/{model}")
        if int(part.groupby("_band").size().sum()) != int(len(p[p["split"] == "test"])):
            bad.append(f"{name}: band row total")
    check("PM2.5-band metrics recomputed from test targets", not bad,
          f"{len(bad)} mismatches: {bad[:3]}")

    # Fire scenario deltas per city (test rows; A/B/B0 share the same rows).
    bad = []
    for variant in ("operational", "after_publication"):
        for city in CITY_ORDER:
            for model in TRAINED:
                vals = {}
                for scenario, fire in (("A", "none"), ("B", "all_types"),
                                       ("B", "type0")):
                    name = [n for n, (s, i, f) in TABLES.items()
                            if s == scenario and i == variant and f == fire][0]
                    part = prd[name][(prd[name]["split"] == "test")
                                     & (prd[name]["City"] == city)]
                    vals[name] = block(part[TARGET], part[PRED_COL[model]])["mae"]
                a = vals[[n for n in vals if TABLES[n][0] == "A"][0]]
                b = vals[[n for n in vals if TABLES[n][2] == "all_types"][0]]
                b0 = vals[[n for n in vals if TABLES[n][2] == "type0"][0]]
                row = fire_city[(fire_city["issue_variant"] == variant)
                                & (fire_city["City"] == city)
                                & (fire_city["model"] == model)]
                if len(row) != 1:
                    bad.append(f"{variant}/{city}/{model}: missing")
                    continue
                row = row.iloc[0]
                if (not same(row["mae_a"], a) or not same(row["mae_b_all"], b)
                        or not same(row["mae_b_type0"], b0)
                        or not same(row["delta_b_all"], b - a)
                        or not same(row["delta_b_type0"], b0 - a)):
                    bad.append(f"{variant}/{city}/{model}")
    check("fire-scenario MAE deltas recomputed per city", not bad,
          f"{len(bad)} mismatches: {bad[:3]}")

    # Issue-time deltas on common test rows.
    bad = []
    for scenario, fire in (("A", "none"), ("B", "all_types"), ("B", "type0")):
        for city in CITY_ORDER:
            for model in TRAINED:
                names = [n for n, (s, i, f) in TABLES.items()
                         if s == scenario and f == fire]
                maes = {}
                for name in names:
                    p = prd[name]
                    part = p[(p["split"] == "test") & p["common_row"]
                             & (p["City"] == city)]
                    maes[TABLES[name][1]] = block(
                        part[TARGET], part[PRED_COL[model]])["mae"]
                row = issue_city[(issue_city["scenario"] == scenario)
                                 & (issue_city["fire_variant"] == fire)
                                 & (issue_city["City"] == city)
                                 & (issue_city["model"] == model)]
                if len(row) != 1:
                    bad.append(f"{scenario}/{fire}/{city}/{model}: missing")
                    continue
                row = row.iloc[0]
                if (not same(row["mae_operational"], maes["operational"])
                        or not same(row["mae_after_publication"],
                                    maes["after_publication"])
                        or not same(row["delta_after_minus_operational"],
                                    maes["after_publication"]
                                    - maes["operational"])):
                    bad.append(f"{scenario}/{fire}/{city}/{model}")
    check("issue-time deltas recomputed on common test rows", not bad,
          f"{len(bad)} mismatches: {bad[:3]}")
    common_sets = {}
    test_sets = {}
    for name in TABLES:
        p = prd[name]
        test = p[p["split"] == "test"]
        test_sets[name] = set(test["City"] + "|" + test["prediction_date"])
        common_sets[name] = set(
            test.loc[test["common_row"], "City"] + "|"
            + test.loc[test["common_row"], "prediction_date"])
    check("test_common keys are identical across all six tables",
          len(set(map(frozenset, common_sets.values()))) == 1,
          f"{len(common_sets['scenario_a_operational'])} common test rows")
    op_set = test_sets["scenario_a_operational"]
    pub_set = test_sets["scenario_a_after_publication"]
    op_only = sorted(op_set - pub_set)
    pub_only = sorted(pub_set - op_set)

    def pm_at(key: str, offset_days: int):
        city, date = key.split("|")
        day = (pd.Timestamp(date) + pd.Timedelta(days=offset_days)).strftime(
            "%Y-%m-%d")
        return pm.get((city, day), np.nan)

    check("issue-time test sets differ only where the issue-time input is "
          "missing (D34)",
          len(common_sets["scenario_a_operational"]) == 3009
          and all(key in pub_set for key in common_sets[
              "scenario_a_operational"])
          and all(np.isnan(pm_at(k, 0)) for k in op_only)
          and all(np.isnan(pm_at(k, -1)) for k in pub_only),
          f"op-only {len(op_only)} lack PM2.5(t); pub-only {len(pub_only)} "
          f"lack PM2.5(t-1)")

    # Summary effects and verdicts recomputed from predictions.
    bad = []
    for variant in ("operational", "after_publication"):
        for model in TRAINED:
            pooled = {}
            for scenario, fire in (("A", "none"), ("B", "all_types"),
                                   ("B", "type0")):
                name = [n for n, (s, i, f) in TABLES.items()
                        if s == scenario and i == variant and f == fire][0]
                p = prd[name]
                part = p[(p["split"] == "test") & p["common_row"]]
                pooled[name] = block(part[TARGET], part[PRED_COL[model]])
            a = pooled[[n for n in pooled if TABLES[n][0] == "A"][0]]
            b = pooled[[n for n in pooled if TABLES[n][2] == "all_types"][0]]
            b0 = pooled[[n for n in pooled if TABLES[n][2] == "type0"][0]]
            eff = summary["fire_scenario_effects"][variant][model]
            if (not same(eff["mae_a"], a["mae"], 1e-4)
                    or not same(eff["mae_b_all"], b["mae"], 1e-4)
                    or not same(eff["mae_b_type0"], b0["mae"], 1e-4)
                    or not same(eff["delta_b_all"], b["mae"] - a["mae"], 1e-4)
                    or not same(eff["delta_b_type0"], b0["mae"] - a["mae"], 1e-4)
                    or int(eff["n_common_test"]) != a["n"]):
                bad.append(f"{variant}/{model}")
    check("summary fire-scenario effects recomputed", not bad,
          f"{len(bad)} mismatches: {bad[:3]}")

    bad = []
    for key, payload in summary["issue_time_effects"].items():
        scenario, fire = key.split("_", 1)
        for model in TRAINED:
            sel = issue_city[(issue_city["scenario"] == scenario)
                             & (issue_city["fire_variant"] == fire)
                             & (issue_city["model"] == model)]
            own = float(sel["delta_after_minus_operational"].mean())
            if (not same(payload[model]["mean_delta_after_minus_operational_mae"],
                         own, 1e-4)
                    or int(payload[model]["n_common_test_rows"])
                    != int(sel["n_common_test"].iloc[0])
                    or int(payload[model]["n_cities"]) != 6):
                bad.append(f"{key}/{model}")
    check("summary issue-time effects recomputed", not bad,
          f"{len(bad)} mismatches: {bad[:3]}")

    bad = []
    for name in TABLES:
        p = prd[name]
        test = p[p["split"] == "test"]
        base = block(test[TARGET], test[PERSIST])["mae"]
        maes = {m: block(test[TARGET], test[PRED_COL[m]])["mae"] for m in TRAINED}
        verdict = summary["verdicts"][name]
        best = min(maes, key=maes.get)
        if (not same(verdict["persistence_test_mae"], base)
                or verdict["best_model"] != best
                or not same(verdict["best_test_mae"], maes[best])
                or not same(verdict["best_improvement_vs_persistence_pct"],
                            100.0 * (base - maes[best]) / base, 1e-3)
                or bool(verdict["tree_beats_persistence"])
                != (min(maes["random_forest"], maes["gradient_boosting"]) < base)
                or bool(verdict["random_forest_beats_persistence"])
                != (maes["random_forest"] < base)
                or bool(verdict["gradient_boosting_beats_persistence"])
                != (maes["gradient_boosting"] < base)):
            bad.append(name)
    check("verdicts recomputed (best model, improvement, tree-vs-persistence)",
          not bad, f"{len(bad)} mismatches: {bad}")
    negative = comparison[comparison["r2"] < 0]
    check("no negative R2 exists; none is hidden",
          len(negative) == 0,
          f"test R2 values: {comparison[comparison['split'] == 'test']['r2'].min():.3f}.."
          f"{comparison[comparison['split'] == 'test']['r2'].max():.3f}")

    # ---- D. importances and coefficients --------------------------------
    bad = []
    for name in TABLES:
        pre = summary["tables"][name]["preprocessing"]
        features = set(pre["features"])
        for model in ("random_forest", "gradient_boosting"):
            imp = importance[(importance["table"] == name)
                             & (importance["model"] == model)]
            if (set(imp["feature"]) != features
                    or sorted(imp["rank"].tolist())
                    != list(range(1, len(features) + 1))
                    or abs(float(imp["importance"].sum()) - 1.0) > 1e-6
                    or not ((imp["importance"] >= 0).all())):
                bad.append(f"{name}/{model}")
    check("tree importances: one row per feature, ranks permuted, sum to 1",
          not bad, f"{len(bad)} mismatches: {bad[:3]}")

    bad = []
    for name in TABLES:
        pre = summary["tables"][name]["preprocessing"]
        co = coefficients[coefficients["table"] == name]
        feats = pre["features"]
        if (len(co) != len(feats) or set(co["feature"]) != set(feats)
                or co["intercept_standardized"].nunique() != 1):
            bad.append(f"{name}: rows")
            continue
        for _, row in co.iterrows():
            if row["feature_kind"] == "predictor":
                expect = row["coefficient_standardized"] / row["scaler_std"]
                if not same(row["coefficient_per_original_unit"], expect, 1e-6):
                    bad.append(f"{name}/{row['feature']}: per-unit")
                    break
            elif not same(row["coefficient_per_original_unit"],
                          row["coefficient_standardized"], 1e-9):
                bad.append(f"{name}/{row['feature']}: indicator")
                break
    check("linear coefficients: one row per feature, per-unit = "
          "standardized / training std", not bad,
          f"{len(bad)} mismatches: {bad[:3]}")

    # ---- E. artifacts and figures ---------------------------------------
    bad = []
    for name in TABLES:
        arts = summary["tables"][name]["artifacts"]
        for model in TRAINED:
            meta = arts[model]
            path = Path(meta["path"])
            inv = inventory(path)
            if (not path.is_dir() or inv["files"] != meta["files"]
                    or inv["bytes"] != meta["bytes"]
                    or inv["sha256"] != meta["sha256"]
                    or not meta["reload_probe"]["ok"]):
                bad.append(f"{name}/{model}")
    check("18 model artifacts exist, inventory and hashes match, reload probe "
          "succeeded", not bad, f"{len(bad)} mismatches: {bad[:3]}")

    expected_figs = [f"stage5_actual_vs_pred_{n}.png" for n in TABLES] + \
                    [f"stage5_residuals_{n}.png" for n in TABLES] + \
                    ["stage5_model_comparison.png",
                     "stage5_fire_effect_operational.png",
                     "stage5_fire_effect_after_publication.png"]
    missing = [f for f in expected_figs
               if not (FIGURES / f).exists() or (FIGURES / f).stat().st_size < 10000]
    check("all 15 Stage 5 figures exist and are non-trivial", not missing,
          f"{len(expected_figs)} figures, missing={missing}")

    # ---- F. input integrity and determinism -----------------------------
    snap = json.loads(
        (RESULTS / "stage5_forecasting_input_snapshot.json").read_text(
            encoding="utf-8"))
    bad = []
    for name, path in [("aqi", ROOT / "data" / "raw" / "aqi"),
                       ("weather", ROOT / "data" / "raw" / "weather"),
                       ("fires", ROOT / "data" / "raw" / "fires")]:
        if inventory(path) != snap["raw"][name]:
            bad.append(f"raw/{name}")
    for name, path in [("fires", ROOT / "data" / "processed" / "fires"),
                       ("aqi", ROOT / "data" / "processed" / "aqi"),
                       ("weather", ROOT / "data" / "processed" / "weather")]:
        if inventory(path) != snap["stage2_processed"][name]:
            bad.append(f"stage2/{name}")
    for name in snap["stage3_features"]:
        if inventory(FEATURES / name) != snap["stage3_features"][name]:
            bad.append(f"stage3/{name}")
    for name in snap["forecasting_tables"]:
        if inventory(FORECAST / name) != snap["forecasting_tables"][name]:
            bad.append(f"forecast/{name}")
    support = {p.name: sha256(p) for p in sorted(FORECAST.glob("*"))
               if p.is_file()}
    if support != snap["forecasting_support"]:
        bad.append("forecast/support files")
    check("raw, Stage 2, Stage 3 and forecasting tables unchanged since the "
          "Stage 5 input snapshot", not bad, f"{len(bad)} changed: {bad[:3]}")

    # Earlier results: checkpoint-6 snapshot hashes and checkpoint-5 files.
    c6 = json.loads(
        (RESULTS / "stage4_forecasting_input_snapshot.json").read_text(
            encoding="utf-8"))
    drift = [rel for rel, digest in c6["prior_results"].items()
             if not (RESULTS / rel).exists() or sha256(RESULTS / rel) != digest]
    check("earlier result files unchanged since the checkpoint-6 snapshot",
          not drift, f"{len(c6['prior_results'])} files, changed={drift[:3]}")

    c5 = json.loads(
        (RESULTS / "stage4_checkpoint5_input_snapshot.json").read_text(
            encoding="utf-8"))
    drift = [rel for rel, meta in c5["files"].items()
             if not (ROOT / rel).exists()
             or sha256(ROOT / rel) != meta["sha256"]
             or (ROOT / rel).stat().st_size != meta["bytes"]]
    check("checkpoint 1-4 outputs unchanged since the checkpoint-5 snapshot",
          not drift, f"{len(c5['files'])} files, changed={drift[:3]}")

    section_drift = []
    for name, digest in c5["metrics_sections"].items():
        payload = metrics_doc.get("stage4_analysis", {}).get(name, {})
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        if hashlib.sha256(canonical.encode("utf-8")).hexdigest() != digest:
            section_drift.append(name)
    check("earlier stage4_analysis metrics sections unchanged",
          not section_drift,
          f"{len(c5['metrics_sections'])} sections, changed={section_drift}")
    check("metrics.json has exactly the four expected stage sections",
          set(metrics_doc) == {"stage2_etl", "stage3_features",
                               "stage4_analysis", "stage5_models"},
          sorted(metrics_doc))
    check("stage5 metrics section mirrors the evaluation summary",
          metrics_doc.get("stage5_models", {}).get("stage5_forecasting", {})
          .get("verdicts") == summary["verdicts"])

    det_path = RESULTS / "stage5_forecasting_determinism.json"
    if not det_path.exists():
        check("determinism record exists", False, str(det_path))
    else:
        det = json.loads(det_path.read_text(encoding="utf-8"))
        drift = [rel for rel, digest in det["files"].items()
                 if not (ROOT / rel).exists() or sha256(ROOT / rel) != digest]
        check("two independent producer runs produced identical result files "
              "and figures",
              bool(det.get("identical")) and not drift and len(det["files"]) >= 27,
              f"{len(det['files'])} files, changed={drift[:3]}")

    # Report.
    passed = sum(1 for c in checks if c["ok"])
    report = {
        "stage": "stage5_forecasting",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "checks_total": len(checks),
        "checks_passed": passed,
        "all_passed": passed == len(checks),
        "checks": checks,
        "counts": {
            "tables": len(TABLES),
            "models": len(MODELS),
            "predictions_rows": {n: int(len(prd[n])) for n in TABLES},
            "test_rows": {n: int((prd[n]["split"] == "test").sum())
                          for n in TABLES},
        },
    }
    out = RESULTS / "stage5_forecasting_validation.json"
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"\n{passed}/{len(checks)} checks passed -> {out}")
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        report = {
            "stage": "stage5_forecasting",
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "all_passed": False,
            "error": f"{type(exc).__name__}: {exc}",
            "checks": checks,
        }
        (RESULTS / "stage5_forecasting_validation.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8")
        raise
