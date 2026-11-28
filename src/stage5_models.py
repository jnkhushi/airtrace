"""Stage 5 - next-day PM2.5 forecasting models (PySpark MLlib).

Trains and evaluates three models on the six approved forecasting datasets:

  * Linear Regression (ordinary least squares, z-scored features),
  * Random Forest Regressor,
  * Gradient-Boosted Trees Regressor,

against the persistence baseline already stored in every dataset. The
operational tables are the primary experiment; after-publication tables are a
separate conditional experiment (D34) and are never pooled with operational
metrics.

Protocol (fixed here, not tuned against the test years):

  * split is the dataset column: train = target year <= 2018, test = 2019-2020;
  * missing predictors are filled with the median of the TRAINING rows only and
    flagged with a `<column>__missing` 0/1 indicator; measured zero fire counts
    stay zero and are never imputed;
  * Linear Regression uses z-scores from training means/standard deviations
    (indicators are not scaled); the tree models receive the imputed values
    unscaled;
  * no feature selection, no scaler/imputer fitted on test rows, no random
    split, and the target/persistence columns are never features;
  * Random Forest and GBT use a fixed seed (config.RANDOM_SEED); no
    hyperparameter search is run.

Outputs
  models/forecasting/<table>/<model>/        Spark ML artifacts
  results/forecasting/predictions_<table>.csv
  results/forecasting/model_comparison.csv
  results/forecasting/per_city_metrics.csv
  results/forecasting/metrics_by_pm25_band.csv
  results/forecasting/feature_importance.csv
  results/forecasting/linear_coefficients.csv
  results/forecasting/fire_scenario_by_city.csv
  results/forecasting/issue_time_by_city.csv
  results/forecasting/evaluation_summary.json
  results/stage5_forecasting_input_snapshot.json
  results/figures/stage5_*.png
  results/metrics.json -> stage5_models.stage5_forecasting

Run from the project root:
    python -B src/stage5_models.py
"""

from __future__ import annotations

import hashlib
import json
import math
import shutil
import sys
import time
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pyarrow.dataset as ds

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import config, etl_common, join_features as jf, stage4_common as s4

FORECAST_DIR = config.PROCESSED_DIR / "forecasting"
MODELS_DIR = config.PROJECT_ROOT / "models" / "forecasting"
RESULTS5 = config.RESULTS_DIR / "forecasting"
FIGURES = config.FIGURES_DIR
SEED = config.RANDOM_SEED
TARGET = "target_pm25_ugm3"
PERSIST = "persistence_pred_pm25"

TABLES = [
    ("scenario_a_operational", "A", "operational", "none"),
    ("scenario_a_after_publication", "A", "after_publication", "none"),
    ("scenario_b_operational", "B", "operational", "all_types"),
    ("scenario_b_after_publication", "B", "after_publication", "all_types"),
    ("scenario_b_operational_type0", "B", "operational", "type0"),
    ("scenario_b_after_publication_type0", "B", "after_publication", "type0"),
]
TABLE_SPEC = {t[0]: t[1:] for t in TABLES}
MODELS = ("persistence", "linear_regression", "random_forest",
          "gradient_boosting")
TRAINED = ("linear_regression", "random_forest", "gradient_boosting")
PRED_COL = {
    "linear_regression": "lr_prediction",
    "random_forest": "rf_prediction",
    "gradient_boosting": "gb_prediction",
}
METRIC_COLS = ["n", "mae", "rmse", "r2", "bias", "resid_p05", "resid_p25",
               "resid_p50", "resid_p75", "resid_p95"]
CITY_ORDER = list(config.CITIES)
CITY_COLORS = {
    "Delhi": "#d62728", "Gurugram": "#ff7f0e", "Amritsar": "#9467bd",
    "Chandigarh": "#2ca02c", "Jaipur": "#8c564b", "Lucknow": "#1f77b4",
}
MODEL_LABELS = {
    "persistence": "Persistence",
    "linear_regression": "Linear Regression",
    "random_forest": "Random Forest",
    "gradient_boosting": "Gradient Boosting",
}
MODEL_COLORS = {
    "persistence": "#7f7f7f",
    "linear_regression": "#1f77b4",
    "random_forest": "#2ca02c",
    "gradient_boosting": "#d62728",
}

# Approved feature lists (checked against forecasting_summary.json before use).
PREDICTORS_A = [
    "pm25_ugm3", "pm10_ugm3", "no2_ugm3",
    "pm25_lag_1", "pm25_lag_2", "pm25_lag_3", "pm25_lag_7",
    "pm25_rolling_mean_7", "pm25_rolling_mean_14",
    "pm10_lag_1", "no2_lag_1",
    "temperature_mean_c", "rh_mean_pct", "wind_speed_mean_kmh",
    "precip_sum_mm",
    "wind_dir_sin", "wind_dir_cos", "wind_dir_vector_strength",
    "day_of_year_sin", "day_of_year_cos", "month_sin", "month_cos", "month",
]
PREDICTORS_B_EXTRA = [
    "fires_total", "fires_upwind", "frp_total", "frp_upwind",
    "fires_lag_1", "fires_lag_3", "upwind_lag_1", "upwind_lag_3",
    "fires_rolling_mean_7", "fires_rolling_mean_14", "upwind_rolling_mean_7",
]

LINEAR_PARAMS = {
    "regParam": 0.0, "elasticNetParam": 0.0, "fitIntercept": True,
    "standardization": False, "solver": "normal", "maxIter": 100,
}
RF_PARAMS = {
    "numTrees": 150, "maxDepth": 8, "minInstancesPerNode": 5,
    "featureSubsetStrategy": "sqrt", "subsamplingRate": 1.0, "seed": SEED,
}
GBT_PARAMS = {
    "maxIter": 100, "maxDepth": 3, "stepSize": 0.05,
    "minInstancesPerNode": 5, "subsamplingRate": 1.0, "seed": SEED,
    "lossType": "squared",
}
BANDS = [(0, 30, "0-30"), (30, 60, "30-60"), (60, 90, "60-90"),
         (90, 120, "90-120"), (120, 250, "120-250"), (250, 1e9, ">250")]


def approved_predictors() -> dict:
    summary_path = FORECAST_DIR / "forecasting_summary.json"
    if not summary_path.exists():
        raise SystemExit(f"missing {summary_path}; run src/forecasting.py")
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    out = {}
    for name, scenario, variant, fire in TABLES:
        if name not in summary["tables"]:
            raise SystemExit(f"forecasting summary has no table {name}")
        want = list(PREDICTORS_A)
        if scenario == "B":
            want += PREDICTORS_B_EXTRA
        if variant == "operational":
            want = [c for c in want
                    if c not in ("pm25_ugm3", "pm10_ugm3", "no2_ugm3")]
        got = list(summary["tables"][name]["predictors"])
        if got != want:
            raise SystemExit(
                f"{name}: predictors in the summary differ from the approved "
                f"list; extra={sorted(set(got) - set(want))}, "
                f"missing={sorted(set(want) - set(got))}")
        out[name] = got
    return out


def load_table(name: str) -> pd.DataFrame:
    path = FORECAST_DIR / name
    pdf = ds.dataset(path, format="parquet",
                     partitioning="hive").to_table().to_pandas()
    pdf["prediction_date"] = pdf["prediction_date"].astype(str)
    pdf["target_date"] = pdf["target_date"].astype(str)
    pdf["City"] = pdf["City"].astype(str)
    pdf["split"] = pdf["split"].astype(str)
    return pdf.sort_values(["City", "prediction_date"]).reset_index(drop=True)


def _sha256(path: Path) -> str:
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
        "sha256": {p.relative_to(path).as_posix(): _sha256(p) for p in files},
    }


def metric_block(y: np.ndarray, yhat: np.ndarray) -> dict:
    err = np.asarray(yhat, dtype=float) - np.asarray(y, dtype=float)
    n = int(len(err))
    sse = float(np.sum(err ** 2))
    sst = float(np.sum((np.asarray(y, dtype=float) - np.mean(y)) ** 2))
    p05, p25, p50, p75, p95 = np.percentile(err, [5, 25, 50, 75, 95])
    return {
        "n": n,
        "mae": round(float(np.mean(np.abs(err))), 6),
        "rmse": round(math.sqrt(sse / n), 6),
        "r2": round(1.0 - sse / sst, 6) if sst > 0 else float("nan"),
        "bias": round(float(np.mean(err)), 6),
        "resid_p05": round(float(p05), 6),
        "resid_p25": round(float(p25), 6),
        "resid_p50": round(float(p50), 6),
        "resid_p75": round(float(p75), 6),
        "resid_p95": round(float(p95), 6),
    }


def build_design(pdf: pd.DataFrame, predictors: list[str]):
    """Fit imputation and scaling on TRAIN rows only, then transform all."""
    train = pdf[pdf["split"] == "train"]
    if len(train) == 0:
        raise SystemExit("no training rows")
    indicators = [c for c in predictors if train[c].isna().any()]
    medians = {c: float(train[c].median()) for c in predictors
               if pdf[c].isna().any()}
    for col, value in medians.items():
        if not math.isfinite(value):
            raise SystemExit(f"{col}: no observed training value for the median")
    test_only = sorted(set(c for c in predictors if pdf[c].isna().any())
                       - set(indicators))
    if test_only:
        raise SystemExit(
            "predictor(s) missing only on test rows, so a train-median rule "
            f"would silently extrapolate: {test_only}")

    design = pdf[predictors].astype("float64").copy()
    for col in medians:
        design[col] = design[col].fillna(medians[col])
    if design.isna().any().any():
        raise SystemExit("predictor nulls remain after median imputation")
    for col in indicators:
        design[f"{col}__missing"] = pdf[col].isna().astype("float64")

    imputed_train = design.loc[pdf["split"] == "train", predictors]
    means = {c: float(imputed_train[c].mean()) for c in predictors}
    stds = {}
    for c in predictors:
        sd = float(imputed_train[c].std(ddof=0))
        stds[c] = sd if sd > 1e-12 else 1.0
    for c in predictors:
        design[f"z__{c}"] = (design[c] - means[c]) / stds[c]

    features = predictors + [f"{c}__missing" for c in indicators]
    scaled = [f"z__{c}" for c in predictors] + [f"{c}__missing"
                                                for c in indicators]
    meta = {
        "predictors": predictors,
        "indicators": indicators,
        "medians": medians,
        "scaler_mean": means,
        "scaler_std": stds,
        "test_only_missing": test_only,
        "features": features,
        "scaled_features": scaled,
    }
    return design, features, scaled, meta


def make_work(pdf: pd.DataFrame, design: pd.DataFrame, features: list[str],
              scaled: list[str]) -> pd.DataFrame:
    work = pdf[["City", "split", "prediction_date", "target_date", TARGET,
                PERSIST, "common_row"]].copy()
    work["_row_id"] = np.arange(len(pdf), dtype="int64")
    work["target"] = work[TARGET].astype("float64")
    work["persistence"] = work[PERSIST].astype("float64")
    work["common_row"] = work["common_row"].astype(bool)
    for col in features:
        work[col] = design[col].to_numpy(dtype=float)
    for col in scaled:
        work[col] = design[col].to_numpy(dtype=float)
    if work[features].isna().any().any() or work[scaled].isna().any().any():
        raise SystemExit("design matrix contains nulls")
    return work


def save_model(model, target: Path) -> dict:
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    backup = s4.backup_copy(target)
    tmp = target.with_name(target.name + ".__tmp")
    if tmp.exists():
        shutil.rmtree(tmp)
    model.write().overwrite().save(tmp.as_posix())
    if target.exists():
        shutil.rmtree(target)
    tmp.rename(target)
    inv = dir_inventory(target)
    inv["path"] = str(target)
    inv["previous_backup"] = None if backup is None else str(backup)
    return inv


def probe_reload(model_name: str, target: Path) -> dict:
    """Load the saved artifact back through its model class, record outcome."""
    from pyspark.ml.regression import (GBTRegressionModel,
                                       LinearRegressionModel,
                                       RandomForestRegressionModel)
    cls = {"linear_regression": LinearRegressionModel,
           "random_forest": RandomForestRegressionModel,
           "gradient_boosting": GBTRegressionModel}[model_name]
    try:
        cls.load(Path(target).as_posix())
    except Exception as exc:  # noqa: BLE001 - outcome is the record
        first = str(exc).strip().splitlines()[0][:200]
        return {"ok": False, "error": f"{type(exc).__name__}: {first}"}
    return {"ok": True, "error": None}


def fit_table(spark, name: str, pdf: pd.DataFrame, predictors: list[str]) -> dict:
    from pyspark.ml.feature import VectorAssembler
    from pyspark.ml.regression import (GBTRegressor, LinearRegression,
                                       RandomForestRegressor)

    design, features, scaled, prep = build_design(pdf, predictors)
    work = make_work(pdf, design, features, scaled)
    sdf = spark.createDataFrame(work)
    assembler_raw = VectorAssembler(inputCols=features, outputCol="features",
                                    handleInvalid="error")
    assembler_scaled = VectorAssembler(inputCols=scaled,
                                       outputCol="features_scaled",
                                       handleInvalid="error")
    sdf = assembler_scaled.transform(assembler_raw.transform(sdf)).cache()
    train_df = sdf.filter(sdf["split"] == "train").cache()
    n_train = train_df.count()
    if n_train != int((pdf["split"] == "train").sum()):
        raise SystemExit(f"{name}: Spark train count {n_train} != pandas")
    print(f"  design: {len(features)} features, {n_train:,} training rows")

    specs = [
        ("linear_regression", LinearRegression(
            featuresCol="features_scaled", labelCol="target",
            predictionCol="prediction", **LINEAR_PARAMS)),
        ("random_forest", RandomForestRegressor(
            featuresCol="features", labelCol="target",
            predictionCol="prediction", **RF_PARAMS)),
        ("gradient_boosting", GBTRegressor(
            featuresCol="features", labelCol="target",
            predictionCol="prediction", **GBT_PARAMS)),
    ]
    predictions = work[["_row_id", "City", "split", "prediction_date",
                        "target_date", TARGET, PERSIST, "common_row"]].copy()
    artifacts, importances, coefficients, params, fit_seconds = {}, [], [], {}, {}
    for model_name, estimator in specs:
        started = time.perf_counter()
        model = estimator.fit(train_df)
        elapsed = round(time.perf_counter() - started, 2)
        fit_seconds[model_name] = elapsed
        pred = (model.transform(sdf).select("_row_id", "prediction")
                .toPandas())
        pred = pred.set_index("_row_id")["prediction"]
        predictions[PRED_COL[model_name]] = pred.reindex(
            predictions["_row_id"].to_numpy()).to_numpy()
        artifacts[model_name] = save_model(
            model, MODELS_DIR / name / model_name)
        artifacts[model_name]["reload_probe"] = probe_reload(
            model_name, MODELS_DIR / name / model_name)
        params[model_name] = (
            LINEAR_PARAMS if model_name == "linear_regression" else
            RF_PARAMS if model_name == "random_forest" else GBT_PARAMS)
        if model_name == "linear_regression":
            coefs = model.coefficients.toArray()
            if len(coefs) != len(scaled):
                raise SystemExit(f"{name}: LR coefficient length mismatch")
            for feature, coef in zip(scaled, coefs):
                base = feature[3:] if feature.startswith("z__") else feature
                kind = ("missing_indicator" if base.endswith("__missing")
                        else "predictor")
                per_unit = (coef / prep["scaler_std"][base]
                            if kind == "predictor" else coef)
                coefficients.append({
                    "table": name,
                    "feature": base,
                    "feature_kind": kind,
                    "coefficient_standardized": round(float(coef), 8),
                    "coefficient_per_original_unit": round(float(per_unit), 8),
                    "scaler_mean": round(prep["scaler_mean"][base], 8)
                    if kind == "predictor" else "",
                    "scaler_std": round(prep["scaler_std"][base], 8)
                    if kind == "predictor" else "",
                    "intercept_standardized": round(float(model.intercept), 8),
                })
            params[model_name] = dict(LINEAR_PARAMS,
                                      intercept=round(float(model.intercept), 8))
        else:
            imp = model.featureImportances.toArray()
            if len(imp) != len(features):
                raise SystemExit(f"{name}: importance length mismatch")
            order = np.argsort(-imp, kind="stable")
            rank = {int(i): r + 1 for r, i in enumerate(order)}
            for i, feature in enumerate(features):
                importances.append({
                    "table": name,
                    "model": model_name,
                    "feature": feature,
                    "feature_kind": ("missing_indicator"
                                     if feature.endswith("__missing")
                                     else "predictor"),
                    "importance": round(float(imp[i]), 8),
                    "rank": rank[i],
                })
        print(f"  {model_name}: fit {elapsed}s, "
              f"{predictions[PRED_COL[model_name]].isna().sum()} null predictions")
    sdf.unpersist()
    train_df.unpersist()

    if predictions[list(PRED_COL.values())].isna().any().any():
        raise SystemExit(f"{name}: some model predictions are null")
    # The normal-equation solver can differ in the last bits between runs
    # (multi-threaded BLAS reduction order, ~1e-13). Store and score at
    # 0.0001 ug/m3 so a re-run reproduces every stored number exactly; the
    # rounding is far below any sensor or model precision.
    for model_name in TRAINED:
        predictions[PRED_COL[model_name]] = (
            predictions[PRED_COL[model_name]].astype("float64").round(4))
    predictions = predictions.drop(columns="_row_id").sort_values(
        ["City", "split", "prediction_date"]).reset_index(drop=True)
    return {
        "predictions": predictions,
        "preprocessing": prep,
        "artifacts": artifacts,
        "importances": importances,
        "coefficients": coefficients,
        "params": params,
        "fit_seconds": fit_seconds,
        "n_train": n_train,
    }


def metric_rows(name: str, pred: pd.DataFrame) -> list[dict]:
    scenario, variant, fire = TABLE_SPEC[name]
    rows = []
    scopes = [("train", pred["split"] == "train"),
              ("test", pred["split"] == "test"),
              ("test_common", (pred["split"] == "test")
               & pred["common_row"].astype(bool))]
    for split, mask in scopes:
        part = pred[mask]
        for model in MODELS:
            col = PERSIST if model == "persistence" else PRED_COL[model]
            metrics = metric_block(part[TARGET].to_numpy(),
                                   part[col].to_numpy())
            rows.append({
                "table": name, "scenario": scenario,
                "issue_variant": variant, "fire_variant": fire,
                "split": split, "model": model, **metrics,
            })
    frame = pd.DataFrame(rows)
    for split in ("train", "test", "test_common"):
        base = frame.loc[(frame["split"] == split)
                         & (frame["model"] == "persistence"), "mae"]
        if len(base) != 1:
            raise SystemExit(f"{name}: persistence row missing for {split}")
        frame.loc[frame["split"] == split, "mae_delta_vs_persistence"] = (
            frame.loc[frame["split"] == split, "mae"] - float(base.iloc[0])
        ).round(6)
    return frame


def per_city_rows(name: str, pred: pd.DataFrame) -> list[dict]:
    rows = []
    for city in CITY_ORDER:
        part = pred[(pred["split"] == "test") & (pred["City"] == city)]
        n_train_city = int(((pred["split"] == "train")
                            & (pred["City"] == city)).sum())
        for model in MODELS:
            col = PERSIST if model == "persistence" else PRED_COL[model]
            metrics = metric_block(part[TARGET].to_numpy(),
                                   part[col].to_numpy())
            rows.append({"table": name, "City": city, "model": model,
                         "n_train_city": n_train_city,
                         "city_model_status": (
                             "pooled_train" if n_train_city > 0
                             else "test_only_no_city_training"),
                         **metrics})
    return rows


def band_rows(name: str, pred: pd.DataFrame) -> list[dict]:
    part = pred[pred["split"] == "test"].copy()
    values = part[TARGET].to_numpy(dtype=float)
    labels = np.full(len(part), "", dtype=object)
    for low, high, label in BANDS:
        labels[(values >= low) & (values < high)] = label
    if (labels == "").any():
        raise SystemExit(f"{name}: target outside the PM2.5 bands")
    part["band"] = labels
    rows = []
    for _, _, label in BANDS:
        chunk = part[part["band"] == label]
        for model in MODELS:
            col = PERSIST if model == "persistence" else PRED_COL[model]
            metrics = metric_block(chunk[TARGET].to_numpy(),
                                   chunk[col].to_numpy())
            rows.append({"table": name, "band": label, "model": model,
                         "n": metrics["n"], "mae": metrics["mae"],
                         "rmse": metrics["rmse"], "bias": metrics["bias"]})
    return rows


def city_counts(name: str, pred: pd.DataFrame) -> dict:
    out = {}
    for city in CITY_ORDER:
        out[city] = {
            "train": int(((pred["split"] == "train")
                          & (pred["City"] == city)).sum()),
            "test": int(((pred["split"] == "test")
                         & (pred["City"] == city)).sum()),
        }
    return out


def plot_actual_vs_pred(name: str, pred: pd.DataFrame, metrics: pd.DataFrame,
                        path: Path) -> dict:
    part = pred[pred["split"] == "test"]
    fig, axes = plt.subplots(1, 3, figsize=(15.5, 4.8), sharex=True,
                             sharey=True)
    for ax, model in zip(axes, TRAINED):
        col = PRED_COL[model]
        for city in CITY_ORDER:
            city_part = part[part["City"] == city]
            ax.scatter(city_part[TARGET], city_part[col], s=8, alpha=0.45,
                       color=CITY_COLORS[city], label=city, linewidths=0)
        lo = float(min(part[TARGET].min(), part[col].min()))
        hi = float(max(part[TARGET].max(), part[col].max()))
        ax.plot([lo, hi], [lo, hi], color="black", linewidth=1, alpha=0.6)
        m = metrics[(metrics["table"] == name)
                    & (metrics["split"] == "test")
                    & (metrics["model"] == model)].iloc[0]
        ax.set_title(f"{MODEL_LABELS[model]}\nMAE {m['mae']:.2f}  "
                     f"RMSE {m['rmse']:.2f}  R2 {m['r2']:.3f}")
        ax.set_xlabel("Observed PM2.5 day t+1 (ug/m3)")
        ax.grid(alpha=0.25)
    axes[0].set_ylabel("Predicted PM2.5 (ug/m3)")
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=6, frameon=False,
               bbox_to_anchor=(0.5, -0.02))
    fig.suptitle(f"{name}: test-period actual vs predicted")
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    out = s4.save_figure(fig, path)
    plt.close(fig)
    return out


def plot_residuals(name: str, pred: pd.DataFrame, path: Path) -> dict:
    part = pred[pred["split"] == "test"]
    fig, axes = plt.subplots(2, 2, figsize=(12.5, 7.5), sharex=True)
    for ax, model in zip(axes.ravel(), MODELS):
        col = PERSIST if model == "persistence" else PRED_COL[model]
        resid = part[col] - part[TARGET]
        ax.hist(resid, bins=60, color=MODEL_COLORS[model], alpha=0.85)
        ax.axvline(0, color="black", linewidth=1)
        ax.set_title(f"{MODEL_LABELS[model]} (MAE {np.mean(np.abs(resid)):.2f}, "
                     f"bias {np.mean(resid):+.2f})")
        ax.set_xlabel("Residual = predicted - observed (ug/m3)")
        ax.set_ylabel("Test days")
        ax.grid(alpha=0.25)
    fig.suptitle(f"{name}: test-period residual distributions")
    fig.tight_layout()
    out = s4.save_figure(fig, path)
    plt.close(fig)
    return out


def plot_comparison(metrics: pd.DataFrame, path: Path) -> dict:
    names = [t[0] for t in TABLES]
    fig, axes = plt.subplots(2, 1, figsize=(14, 8), sharex=True)
    width = 0.2
    x = np.arange(len(names))
    for ax, metric, label in ((axes[0], "mae", "Test MAE (ug/m3)"),
                              (axes[1], "rmse", "Test RMSE (ug/m3)")):
        for offset, model in zip((-1.5, -0.5, 0.5, 1.5), MODELS):
            values = [
                float(metrics[(metrics["table"] == n)
                              & (metrics["split"] == "test")
                              & (metrics["model"] == model)][metric].iloc[0])
                for n in names]
            ax.bar(x + offset * width, values, width, label=MODEL_LABELS[model],
                   color=MODEL_COLORS[model])
        ax.set_ylabel(label)
        ax.grid(axis="y", alpha=0.25)
    axes[1].set_xticks(x)
    axes[1].set_xticklabels([n.replace("scenario_", "").replace("_", " ")
                             for n in names], rotation=12)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=4, frameon=False,
               bbox_to_anchor=(0.5, -0.01))
    fig.suptitle("Test-period model comparison (persistence included)")
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    out = s4.save_figure(fig, path)
    plt.close(fig)
    return out


def plot_fire_effect(fire_city: pd.DataFrame, variant: str,
                     path: Path) -> dict:
    part = fire_city[fire_city["issue_variant"] == variant]
    models = list(TRAINED)
    fig, axes = plt.subplots(1, 3, figsize=(15.5, 4.6), sharey=True)
    width = 0.36
    x = np.arange(len(CITY_ORDER))
    for ax, model in zip(axes, models):
        sub = part[part["model"] == model].set_index("City").reindex(CITY_ORDER)
        ax.bar(x - width / 2, sub["delta_b_all"], width,
               color="#e08214", label="B all types - A")
        ax.bar(x + width / 2, sub["delta_b_type0"], width,
               color="#b2abd2", label="B type0 - A")
        ax.axhline(0, color="black", linewidth=1)
        ax.set_title(MODEL_LABELS[model])
        ax.set_xticks(x)
        ax.set_xticklabels(CITY_ORDER, rotation=25)
        ax.grid(axis="y", alpha=0.25)
    axes[0].set_ylabel("Test MAE difference vs Scenario A (ug/m3)\n"
                       "negative = fire features help")
    axes[0].legend(frameon=False)
    label = "operational" if variant == "operational" else "after publication"
    fig.suptitle(f"Fire scenario effect by city, {label} issue time")
    fig.tight_layout()
    out = s4.save_figure(fig, path)
    plt.close(fig)
    return out


def input_snapshot() -> dict:
    prior_files = sorted(
        p for p in config.RESULTS_DIR.glob("*")
        if p.is_file() and p.suffix in {".csv", ".json"}
        and not p.name.startswith((".", "stage5_", "forecasting_"))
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
        "forecasting_tables": {
            name: dir_inventory(FORECAST_DIR / name) for name in TABLE_SPEC
        },
        "forecasting_support": {
            p.name: _sha256(p) for p in sorted(FORECAST_DIR.glob("*"))
            if p.is_file()
        },
        "prior_results": {p.name: _sha256(p) for p in prior_files},
    }


def chandigarh_note(counts: dict) -> str:
    c = counts["Chandigarh"]
    return (
        f"Chandigarh has {c['train']} training and {c['test']} test rows: its "
        f"PM2.5 record starts in 2019, so the pooled models never see "
        f"Chandigarh during training. Its test metrics are cross-city "
        f"extrapolation, not a Chandigarh-specific trained model."
    )


def json_ready(obj):
    """Convert numpy scalars/arrays to plain JSON types (pandas row records)."""
    if isinstance(obj, dict):
        return {str(k): json_ready(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [json_ready(v) for v in obj]
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.floating):
        return None if not math.isfinite(float(obj)) else float(obj)
    if isinstance(obj, float) and not math.isfinite(obj):
        return None
    return obj


def main() -> int:
    started = time.perf_counter()
    print("Stage 5 - next-day PM2.5 forecasting models")
    predictors_by_table = approved_predictors()
    FORECAST_DIR.mkdir(parents=True, exist_ok=True)
    RESULTS5.mkdir(parents=True, exist_ok=True)
    FIGURES.mkdir(parents=True, exist_ok=True)

    snapshot_path = config.RESULTS_DIR / "stage5_forecasting_input_snapshot.json"
    snapshot = input_snapshot()
    snapshot_path.write_text(json.dumps(snapshot, indent=2) + "\n",
                             encoding="utf-8")
    print(f"input snapshot: {snapshot_path} "
          f"({len(snapshot['prior_results'])} earlier result files)")

    spark = etl_common.get_spark("airtrace_stage5_models")
    summary4 = json.loads(
        (FORECAST_DIR / "forecasting_summary.json").read_text(encoding="utf-8"))
    comparison, per_city, bands = [], [], []
    importance_rows, coefficient_rows = [], []
    summaries = {}
    fire_city, issue_city = [], []
    figures = {}

    for name, scenario, variant, fire in TABLES:
        print(f"\n=== {name}")
        pdf = load_table(name)
        if "train" not in set(pdf["split"]) or "test" not in set(pdf["split"]):
            raise SystemExit(f"{name}: a split is missing")
        result = fit_table(spark, name, pdf, predictors_by_table[name])
        pred = result["predictions"]
        mrows = metric_rows(name, pred)
        comparison.append(mrows)
        per_city.extend(per_city_rows(name, pred))
        bands.extend(band_rows(name, pred))
        importance_rows.extend(result["importances"])
        coefficient_rows.extend(result["coefficients"])

        # Persistence must match the published Stage 4 numbers on the same rows.
        for split in ("train", "test"):
            published = summary4["tables"][name]["persistence"][split]
            row = mrows[(mrows["split"] == split)
                        & (mrows["model"] == "persistence")].iloc[0]
            for key in ("n", "mae", "rmse", "bias"):
                tolerance = 0 if key == "n" else 2e-4
                if abs(float(row[key]) - float(published[key])) > tolerance:
                    raise SystemExit(
                        f"{name}: persistence {split} {key} {row[key]} != "
                        f"published {published[key]}")

        summaries[name] = {
            "scenario": scenario, "issue_variant": variant,
            "fire_variant": fire,
            "rows": int(len(pred)),
            "city_counts": city_counts(name, pred),
            "preprocessing": result["preprocessing"],
            "model_params": result["params"],
            "fit_seconds": result["fit_seconds"],
            "metrics": {
                split: {model: {
                    k: mrows[(mrows["split"] == split)
                             & (mrows["model"] == model)].iloc[0][k]
                    for k in METRIC_COLS}
                    for model in MODELS}
                for split in ("train", "test", "test_common")
            },
            "artifacts": result["artifacts"],
        }

        pred_path = RESULTS5 / f"predictions_{name}.csv"
        written = s4.write_csv(pred, pred_path)
        summaries[name]["predictions_file"] = written
        figures[f"actual_vs_pred_{name}"] = plot_actual_vs_pred(
            name, pred, mrows,
            FIGURES / f"stage5_actual_vs_pred_{name}.png")
        figures[f"residuals_{name}"] = plot_residuals(
            name, pred, FIGURES / f"stage5_residuals_{name}.png")

        # Fire variant / issue-time city tables need the pooled metrics later;
        # collect the test rows needed by both sensitivity cuts.
        for city in CITY_ORDER:
            part = pred[(pred["split"] == "test") & (pred["City"] == city)]
            for model in TRAINED:
                fire_city.append({
                    "issue_variant": variant, "City": city, "model": model,
                    "table": name,
                    "mae": metric_block(part[TARGET].to_numpy(),
                                        part[PRED_COL[model]].to_numpy())["mae"],
                    "n": int(len(part)),
                })
                common = part[part["common_row"].astype(bool)]
                issue_city.append({
                    "scenario": scenario, "fire_variant": fire, "City": city,
                    "model": model, "issue_variant": variant,
                    "mae_common": metric_block(
                        common[TARGET].to_numpy(),
                        common[PRED_COL[model]].to_numpy())["mae"],
                    "n_common": int(len(common)),
                })

    comparison_df = pd.concat(comparison, ignore_index=True)
    per_city_df = pd.DataFrame(per_city)
    bands_df = pd.DataFrame(bands)
    importance_df = pd.DataFrame(importance_rows)
    coefficients_df = pd.DataFrame(coefficient_rows)
    fire_city_df = pd.DataFrame(fire_city)
    issue_city_df = pd.DataFrame(issue_city)

    # Fire scenario deltas per city: A vs B(all) vs B(type0) within issue time.
    fire_rows = []
    for variant in ("operational", "after_publication"):
        part = fire_city_df[fire_city_df["issue_variant"] == variant]
        for city in CITY_ORDER:
            for model in TRAINED:
                sub = part[(part["City"] == city) & (part["model"] == model)]
                a = sub[sub["table"] == (
                    "scenario_a_operational" if variant == "operational"
                    else "scenario_a_after_publication")]["mae"]
                b = sub[sub["table"] == (
                    "scenario_b_operational" if variant == "operational"
                    else "scenario_b_after_publication")]["mae"]
                b0 = sub[sub["table"] == (
                    "scenario_b_operational_type0"
                    if variant == "operational"
                    else "scenario_b_after_publication_type0")]["mae"]
                if len(a) != 1 or len(b) != 1 or len(b0) != 1:
                    raise SystemExit(f"fire sensitivity missing rows for "
                                     f"{variant}/{city}/{model}")
                fire_rows.append({
                    "issue_variant": variant, "City": city, "model": model,
                    "mae_a": float(a.iloc[0]), "mae_b_all": float(b.iloc[0]),
                    "mae_b_type0": float(b0.iloc[0]),
                    "delta_b_all": round(float(b.iloc[0] - a.iloc[0]), 6),
                    "delta_b_type0": round(float(b0.iloc[0] - a.iloc[0]), 6),
                })
    fire_city_out = pd.DataFrame(fire_rows)

    # Issue-time comparison on the common test rows of each table.
    issue_rows = []
    for scenario, fire in (("A", "none"), ("B", "all_types"), ("B", "type0")):
        for city in CITY_ORDER:
            for model in TRAINED:
                sub = issue_city_df[(issue_city_df["scenario"] == scenario)
                                    & (issue_city_df["fire_variant"] == fire)
                                    & (issue_city_df["City"] == city)
                                    & (issue_city_df["model"] == model)]
                op = sub[sub["issue_variant"] == "operational"]
                pub = sub[sub["issue_variant"] == "after_publication"]
                if len(op) != 1 or len(pub) != 1:
                    raise SystemExit(f"issue sensitivity missing rows for "
                                     f"{scenario}/{fire}/{city}/{model}")
                issue_rows.append({
                    "scenario": scenario, "fire_variant": fire, "City": city,
                    "model": model,
                    "n_common_test": int(op["n_common"].iloc[0]),
                    "mae_operational": float(op["mae_common"].iloc[0]),
                    "mae_after_publication": float(pub["mae_common"].iloc[0]),
                    "delta_after_minus_operational": round(
                        float(pub["mae_common"].iloc[0]
                              - op["mae_common"].iloc[0]), 6),
                })
    issue_out = pd.DataFrame(issue_rows)

    # Summary-level sensitivity and verdicts.
    effects = {}
    for variant in ("operational", "after_publication"):
        effects[variant] = {}
        for model in TRAINED:
            common_rows = comparison_df[(comparison_df["split"] == "test_common")
                                        & (comparison_df["model"] == model)]
            a_t = ("scenario_a_operational" if variant == "operational"
                   else "scenario_a_after_publication")
            b_t = ("scenario_b_operational" if variant == "operational"
                   else "scenario_b_after_publication")
            b0_t = ("scenario_b_operational_type0" if variant == "operational"
                    else "scenario_b_after_publication_type0")
            get = lambda table: float(common_rows[
                common_rows["table"] == table]["mae"].iloc[0])
            effects[variant][model] = {
                "mae_a": get(a_t), "mae_b_all": get(b_t),
                "mae_b_type0": get(b0_t),
                "delta_b_all": round(get(b_t) - get(a_t), 6),
                "delta_b_type0": round(get(b0_t) - get(a_t), 6),
                "n_common_test": int(common_rows[
                    common_rows["table"] == a_t]["n"].iloc[0]),
            }
    issue_effects = {}
    for scenario, fire in (("A", "none"), ("B", "all_types"), ("B", "type0")):
        issue_effects[f"{scenario}_{fire}"] = {}
        for model in TRAINED:
            sel = issue_out[(issue_out["scenario"] == scenario)
                            & (issue_out["fire_variant"] == fire)
                            & (issue_out["model"] == model)]
            deltas = (sel["mae_after_publication"] - sel["mae_operational"])
            issue_effects[f"{scenario}_{fire}"][model] = {
                "n_common_test_rows": int(sel["n_common_test"].iloc[0]),
                "mean_delta_after_minus_operational_mae": round(
                    float(deltas.mean()), 6),
                "n_cities": int(len(sel)),
            }

    fire_groups = {}
    for name in TABLE_SPEC:
        scenario = TABLE_SPEC[name][0]
        if scenario != "B":
            continue
        fire_groups[name] = {}
        for model in ("random_forest", "gradient_boosting"):
            imp = importance_df[(importance_df["table"] == name)
                                & (importance_df["model"] == model)]
            total = float(imp[imp["feature"].str.startswith(
                ("fires_", "frp_total"))]["importance"].sum())
            upwind = float(imp[imp["feature"].str.startswith(
                ("upwind_", "frp_upwind"))]["importance"].sum())
            fire_groups[name][model] = {
                "total_fire_importance": round(total, 6),
                "upwind_fire_importance": round(upwind, 6),
            }
        coefs = coefficients_df[coefficients_df["table"] == name]
        fire_groups[name]["linear_regression"] = {
            "total_fire_coef_sum": round(float(coefs[
                coefs["feature"].str.startswith(("fires_", "frp_total"))
            ]["coefficient_standardized"].sum()), 6),
            "upwind_fire_coef_sum": round(float(coefs[
                coefs["feature"].str.startswith(("upwind_", "frp_upwind"))
            ]["coefficient_standardized"].sum()), 6),
        }

    verdicts = {}
    for name in TABLE_SPEC:
        test = comparison_df[(comparison_df["table"] == name)
                             & (comparison_df["split"] == "test")]
        base = float(test[test["model"] == "persistence"]["mae"].iloc[0])
        best_row = (test[test["model"].isin(TRAINED)]
                    .sort_values("mae", kind="stable").iloc[0])
        rf = float(test[test["model"] == "random_forest"]["mae"].iloc[0])
        gb = float(test[test["model"] == "gradient_boosting"]["mae"].iloc[0])
        verdicts[name] = {
            "persistence_test_mae": base,
            "best_model": best_row["model"],
            "best_test_mae": float(best_row["mae"]),
            "best_improvement_vs_persistence_pct": round(
                100.0 * (base - float(best_row["mae"])) / base, 3),
            "tree_beats_persistence": bool(min(rf, gb) < base),
            "random_forest_beats_persistence": bool(rf < base),
            "gradient_boosting_beats_persistence": bool(gb < base),
        }

    # Write result tables.
    files = {}
    files["model_comparison"] = s4.write_csv(
        comparison_df, RESULTS5 / "model_comparison.csv")
    files["per_city_metrics"] = s4.write_csv(
        per_city_df, RESULTS5 / "per_city_metrics.csv")
    files["metrics_by_pm25_band"] = s4.write_csv(
        bands_df, RESULTS5 / "metrics_by_pm25_band.csv")
    files["feature_importance"] = s4.write_csv(
        importance_df, RESULTS5 / "feature_importance.csv")
    files["linear_coefficients"] = s4.write_csv(
        coefficients_df, RESULTS5 / "linear_coefficients.csv")
    files["fire_scenario_by_city"] = s4.write_csv(
        fire_city_out, RESULTS5 / "fire_scenario_by_city.csv")
    files["issue_time_by_city"] = s4.write_csv(
        issue_out, RESULTS5 / "issue_time_by_city.csv")

    figures["comparison"] = plot_comparison(
        comparison_df, FIGURES / "stage5_model_comparison.png")
    figures["fire_operational"] = plot_fire_effect(
        fire_city_out, "operational", FIGURES / "stage5_fire_effect_operational.png")
    figures["fire_after_publication"] = plot_fire_effect(
        fire_city_out, "after_publication",
        FIGURES / "stage5_fire_effect_after_publication.png")

    chandigarh = chandigarh_note(summaries["scenario_a_operational"]["city_counts"])
    runtime = round(time.perf_counter() - started, 1)
    summary = {
        "method": {
            "target": TARGET,
            "issue_time": {
                "operational": "primary; no day-t pollutant measurement; "
                               "persistence = PM2.5(t-1)",
                "after_publication": "secondary/conditional on day-t AQI "
                                     "publication; persistence = PM2.5(t)",
            },
            "split": "train target years <= 2018, test 2019-2020; chronological",
            "missing_data": "median of training rows + 0/1 missing indicator "
                            "per column with training nulls; zeros kept as zeros",
            "linear_scaling": "z-scores from training mean/std; indicators "
                              "unscaled; coefficients reported standardized and "
                              "per original unit",
            "tuning": "none; fixed hyperparameters documented below; no test "
                      "tuning and no feature selection",
            "prediction_storage": "predictions are rounded to 0.0001 ug/m3 "
                                  "before scoring and storage so BLAS last-bit "
                                  "jitter cannot change a stored result",
            "seed": SEED,
            "metrics": "MAE, RMSE, R2 (1 - SSE/SST on the evaluated rows), "
                       "bias (prediction - observed), residual percentiles",
        },
        "model_parameters": {
            "linear_regression": LINEAR_PARAMS,
            "random_forest": RF_PARAMS,
            "gradient_boosting": GBT_PARAMS,
        },
        "tables": summaries,
        "metrics": comparison_df.round(6).to_dict("records"),
        "per_city": per_city_df.round(6).to_dict("records"),
        "bands": bands_df.round(6).to_dict("records"),
        "fire_scenario_effects": effects,
        "fire_importance_groups": fire_groups,
        "issue_time_effects": issue_effects,
        "verdicts": verdicts,
        "city_coverage": {
            "chandigarh": chandigarh,
            "counts": {name: summaries[name]["city_counts"]
                       for name in TABLE_SPEC},
        },
        "files": files,
        "figures": figures,
        "outputs": {
            "models_root": str(MODELS_DIR),
            "results_root": str(RESULTS5),
            "input_snapshot": str(snapshot_path),
        },
        "runtime_seconds": runtime,
    }
    summary_path = RESULTS5 / "evaluation_summary.json"
    backup = s4.backup_copy(summary_path)
    summary = json_ready(summary)
    summary_path.write_text(json.dumps(summary, indent=2) + "\n",
                            encoding="utf-8")
    print(f"\nwrote {summary_path}")

    payload = {k: v for k, v in summary.items()
               if k not in ("metrics", "per_city", "bands")}
    payload["metrics"] = comparison_df.round(6).to_dict("records")
    payload["summary_file"] = {"path": str(summary_path),
                               "bytes": summary_path.stat().st_size}
    etl_common.update_metrics("stage5_forecasting", payload,
                              stage="stage5_models")
    spark.stop()
    print(f"\nDONE stage 5 models in {runtime}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
