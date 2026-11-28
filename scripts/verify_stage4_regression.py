"""Read-only verification of Stage 4, checkpoint 3 (regression).

The producer shifts fire counts by row on a daily grid and fits OLS with
numpy.linalg.lstsq. This script does NOT reuse that code path: it forms every
fire lag by an explicit calendar-date join, builds the design matrix by hand,
fits with a QR decomposition, and computes VIF by auxiliary regressions.
Checks:

 1. Stage 3 still passes 48/48; Stage 2 inventory, the five Stage 3 feature
    tables and the checkpoint-2 correlation outputs are unchanged.
 2. The computed fire lags 1-3 equal the Stage 3 `_lagN` columns, so lag k is
    fire on date t-k (no future information).
 3. Complete-case rows, train rows and test rows per scope match the recorded
    inventory; train target years are 2015-2018, test 2019-2020, disjoint;
    Chandigarh has zero training rows and is labelled in-sample only.
 4. Every published coefficient, classical and HC1 standard error, 95% CI,
    standardized beta, p-value and VIF matches the QR recomputation.
 5. R2, adjusted R2, RMSE and MAE on fit and test samples match, including
    test metrics recomputed from the published coefficients.
 6. Residual diagnostics (lag-1 autocorrelation, |residual| vs fitted) match.
 7. No PM2.5- or AQI-derived predictor is present; predictor set is the
    documented weather terms, fire lags 0-3 and month/city dummies.
 8. Comparison table, metrics payload, output files and figures agree with
    the CSVs and the recomputation.

Writes results/stage4_regression_validation.json (after backing up an existing
copy); exits non-zero on any failure.

Run from the project root:
    python -B scripts/verify_stage4_regression.py
"""

from __future__ import annotations

import json
import math
import struct
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.dataset as ds

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import config, join_features as jf, stage4_common as s4

CHECKS: list[dict] = []
WEATHER = ("wind_speed_mean_kmh", "temperature_mean_c", "rh_mean_pct", "precip_sum_mm")
SPECS = ("weather", "total", "upwind")
FIRE_LAGS = 3
CITY_ORDER = list(config.CITIES)
TRAIN = config.TRAIN_YEARS
TEST = config.TEST_YEARS
Z95 = 1.959963984540054
MIN_TRAIN_ROWS = 200
TOL_METRIC = 2e-6
TOL_COEF = 2e-8
TOL_ROUND4 = 6e-5


def check(name: str, ok: bool, detail) -> None:
    CHECKS.append({"check": name, "ok": bool(ok), "detail": detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")


def near(a, b, atol=TOL_COEF, rtol=1e-6) -> bool:
    a, b = float(a), float(b)
    if math.isnan(a) and math.isnan(b):
        return True
    if math.isnan(a) or math.isnan(b):
        return False
    return abs(a - b) <= atol + rtol * abs(b)


def spec_terms(spec: str) -> list[str]:
    terms = list(WEATHER) + ["wind_sin", "wind_cos"]
    if spec != "weather":
        terms += [f"{spec}_lag{k}" for k in range(FIRE_LAGS + 1)]
    return terms


def load() -> tuple[pd.DataFrame, pd.DataFrame]:
    stored = [f"fires_{m}_300km_lag{k}" for m in ("total", "upwind")
              for k in (1, 2, 3)]
    cols = (["City", "Date", "pm25_ugm3", *WEATHER, "wind_dir_from_deg",
             "fires_total_300km", "fires_upwind_300km"] + stored)
    table = ds.dataset(
        (config.PROCESSED_FEATURES / "city_daily_features_all_types").as_posix(),
        partitioning="hive").to_table(columns=cols)
    raw = table.to_pandas()
    raw["Date"] = pd.to_datetime(raw["Date"])
    raw = raw.sort_values(["City", "Date"], ignore_index=True)

    frame = raw[["City", "Date", "pm25_ugm3", *WEATHER, "wind_dir_from_deg", *stored]].copy()
    for label, col in (("total", "fires_total_300km"), ("upwind", "fires_upwind_300km")):
        src = raw[["City", "Date", col]]
        for k in range(FIRE_LAGS + 1):
            shifted = src.copy()
            shifted["Date"] = shifted["Date"] + pd.Timedelta(days=k)
            frame = frame.merge(shifted.rename(columns={col: f"{label}_lag{k}"}),
                                on=["City", "Date"], how="left")
    frame["month"] = frame["Date"].dt.month.astype(int)
    frame["year"] = frame["Date"].dt.year
    radians = np.deg2rad(frame["wind_dir_from_deg"].astype(float))
    frame["wind_sin"] = np.sin(radians)
    frame["wind_cos"] = np.cos(radians)
    return frame, raw


def complete_mask(sub: pd.DataFrame) -> pd.Series:
    need = ["pm25_ugm3"] + spec_terms("upwind")
    need += [f"total_lag{k}" for k in range(FIRE_LAGS + 1)]
    return sub[need].notna().all(axis=1)


def month_columns(fit: pd.DataFrame) -> list[str]:
    months = sorted(int(m) for m in fit["month"].unique())
    reference = 1 if 1 in months else months[0]
    return [f"month_{m}" for m in months if m != reference]


def design(frame: pd.DataFrame, spec: str, month_cols: list[str],
           city_cols: list[str]) -> tuple[np.ndarray, list[str]]:
    arrays = [np.ones(len(frame))]
    names = ["const"]
    for name in spec_terms(spec):
        arrays.append(frame[name].to_numpy(dtype=float))
        names.append(name)
    for col in month_cols:
        month = int(col.split("_")[1])
        arrays.append((frame["month"].to_numpy() == month).astype(float))
        names.append(col)
    for col in city_cols:
        city = col[len("city_"):]
        arrays.append((frame["City"].to_numpy() == city).astype(float))
        names.append(col)
    return np.column_stack(arrays), names


def qr_fit(X: np.ndarray, y: np.ndarray):
    Q, R = np.linalg.qr(X)
    beta = np.linalg.solve(R, Q.T @ y)
    resid = y - X @ beta
    return beta, resid, R


def fit_metrics(y: np.ndarray, resid: np.ndarray, k: int) -> dict:
    n = len(y)
    sse = float(resid @ resid)
    sst = float(((y - y.mean()) ** 2).sum())
    r2 = 1.0 - sse / sst
    dof = n - k - 1
    return {"n": n, "r2": r2, "adj_r2": 1.0 - (1.0 - r2) * (n - 1) / dof,
            "rmse": math.sqrt(sse / n), "mae": float(np.mean(np.abs(resid)))}


def standard_errors(X: np.ndarray, resid: np.ndarray, R: np.ndarray, k: int):
    n = X.shape[0]
    dof = n - k - 1
    Rinv = np.linalg.inv(R)
    xtx_inv = Rinv @ Rinv.T
    sigma2 = float(resid @ resid) / dof
    se_class = np.sqrt(np.diag(xtx_inv) * sigma2)
    meat = X.T @ (X * (resid ** 2)[:, None])
    cov_hc1 = xtx_inv @ meat @ xtx_inv * (n / dof)
    return se_class, np.sqrt(np.diag(cov_hc1))


def vif_by_auxiliary_regression(X: np.ndarray, names: list[str]) -> dict:
    out = {}
    for j in range(1, len(names)):
        y = X[:, j]
        rest = np.delete(X, [0, j], axis=1)
        Xo = np.column_stack([np.ones(len(X)), rest])
        beta, *_ = np.linalg.lstsq(Xo, y, rcond=None)
        resid = y - Xo @ beta
        sse = float(resid @ resid)
        sst = float(((y - y.mean()) ** 2).sum())
        r2 = 1.0 - sse / sst
        out[names[j]] = 1.0 / (1.0 - r2)
    return out


def eval_diagnostics(frame: pd.DataFrame, resid: np.ndarray, fitted: np.ndarray):
    dr = pd.DataFrame({"City": frame["City"].to_numpy(),
                       "Date": frame["Date"].to_numpy(),
                       "resid": resid, "fitted": fitted})
    values = []
    for _, sub in dr.groupby("City"):
        r = sub.sort_values("Date")["resid"].to_numpy(dtype=float)
        if len(r) > 3 and r[:-1].std(ddof=1) > 0 and r[1:].std(ddof=1) > 0:
            values.append(float(np.corrcoef(r[:-1], r[1:])[0, 1]))
    het = float(np.corrcoef(np.abs(resid), fitted)[0, 1])
    return float(np.mean(values)), het


def png_size(path: Path) -> tuple[int, int] | None:
    with open(path, "rb") as fh:
        head = fh.read(24)
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return struct.unpack(">II", head[16:24])


def main() -> int:
    metrics_doc = json.loads(config.METRICS_PATH.read_text(encoding="utf-8"))
    stage = metrics_doc.get("stage4_analysis", {}).get("stage4_regression", {})
    check("metrics section stage4_analysis.stage4_regression present", bool(stage),
          f"sections={list(metrics_doc.get('stage4_analysis', {}))}")

    # ---- 1. upstream stages and preserved outputs -------------------------
    s3 = json.loads((config.RESULTS_DIR / "stage3_validation.json").read_text(encoding="utf-8"))
    check("Stage 3 verification still all_passed",
          s3["all_passed"] and len(s3["checks"]) == 48,
          f"all_passed={s3['all_passed']}, checks={len(s3['checks'])}")

    snap2 = json.loads((config.RESULTS_DIR / "stage3_input_snapshot.json").read_text())
    current2 = jf.stage2_inventory()
    same2 = {k: snap2[k] == current2[k] for k in ("fires", "aqi", "weather")}
    check("Stage 2 tables unchanged since Stage 3", all(same2.values()), same2)

    snap4 = json.loads((config.RESULTS_DIR / "stage4_input_snapshot.json").read_text())
    drift = []
    for name, meta in snap4.items():
        root = config.PROCESSED_FEATURES / name
        for rel, digest in meta["sha256"].items():
            if jf.sha256(root / rel) != digest:
                drift.append(f"{name}/{rel}")
    check("Stage 3 feature tables unchanged since checkpoint 1",
          not drift, f"{len(snap4)} tables, changed files={drift[:3]}")

    snap3 = json.loads((config.RESULTS_DIR / "stage4_checkpoint3_input_snapshot.json")
                       .read_text(encoding="utf-8"))
    corr_drift = [f for f, meta in snap3.items()
                  if jf.sha256(Path(f)) != meta["sha256"]
                  or Path(f).stat().st_size != meta["bytes"]]
    check("checkpoint-2 correlation outputs unchanged",
          not corr_drift, f"{len(snap3)} files, changed={corr_drift}")

    # ---- 2. independent frame and lag direction ---------------------------
    frame, raw = load()
    anchor = {}
    for label in ("total", "upwind"):
        col = f"fires_{label}_300km"
        for k in (1, 2, 3):
            stored = frame[f"{col}_lag{k}"]
            computed = frame[f"{label}_lag{k}"]
            both = stored.notna() & computed.notna()
            anchor[f"{col}_lag{k}"] = int((stored[both] != computed[both]).sum())
    check("date-joined fire lags 1-3 equal the Stage 3 `_lagN` columns",
          not any(anchor.values()), anchor)

    steps = frame.groupby("City")["Date"].diff().dropna()
    check("feature grid is one row per city-day",
          len(frame) == 13_152 and (steps == pd.Timedelta(days=1)).all(),
          f"{len(frame):,} rows, {frame['Date'].min().date()}..{frame['Date'].max().date()}")

    # ---- 3. recompute every model ----------------------------------------
    models = pd.read_csv(config.RESULTS_DIR / "regression_models.csv")
    coefs = pd.read_csv(config.RESULTS_DIR / "regression_coefficients.csv")
    comparison = pd.read_csv(config.RESULTS_DIR / "regression_comparison.csv")
    check("published tables have the expected shape",
          len(models) == 21 and len(comparison) == 7
          and len(coefs) == len(coefs.drop_duplicates(["scope", "spec", "term"])),
          f"models={len(models)}, comparison={len(comparison)}, coefficients={len(coefs)}")

    inventory, metric_diffs, coef_diffs, vif_diffs, p_diffs = [], [], [], [], []
    diag_diffs, test_diffs, rule_bad, boundary_bad = [], [], [], []
    trained = [city for city in CITY_ORDER
               if int((frame["City"].eq(city) & frame["pm25_ugm3"].notna()
                       & frame["Date"].dt.year.between(*TRAIN)).sum()) >= MIN_TRAIN_ROWS]
    check("pooled model covers exactly the cities with a training period",
          trained == [c for c in CITY_ORDER if c != "Chandigarh"]
          and stage.get("method", {}).get("pooled_cities") == trained,
          f"pooled cities={trained}")

    for scope in CITY_ORDER + ["pooled"]:
        if scope == "pooled":
            sub = frame[frame["City"].isin(trained)]
        else:
            sub = frame[frame["City"] == scope]
        sub = sub[complete_mask(sub)].reset_index(drop=True)
        train = sub[sub["year"].between(*TRAIN)]
        test = sub[sub["year"].between(*TEST)]
        has_training = len(train) >= MIN_TRAIN_ROWS
        inventory.append({"scope": scope, "complete_rows": int(len(sub)),
                          "train_rows": int(len(train)), "test_rows": int(len(test)),
                          "has_training": bool(has_training)})

        if has_training:
            train_years = set(int(y) for y in train["year"].unique())
            test_years = set(int(y) for y in test["year"].unique())
            if not train_years <= set(range(TRAIN[0], TRAIN[1] + 1)) or not train_years:
                boundary_bad.append(f"{scope} train years {sorted(train_years)}")
            if not test_years <= set(range(TEST[0], TEST[1] + 1)):
                boundary_bad.append(f"{scope} test years {sorted(test_years)}")
            if len(set(train["Date"]) & set(test["Date"])):
                boundary_bad.append(f"{scope} overlapping dates")
        elif len(train):
            boundary_bad.append(f"{scope} has {len(train)} train rows but is in-sample")

        for spec in SPECS:
            fit_df = train if has_training else sub
            month_cols = month_columns(fit_df)
            city_cols = ([f"city_{c}" for c in sorted(fit_df["City"].unique())
                          if c != "Delhi"] if scope == "pooled" else [])
            X, names = design(fit_df, spec, month_cols, city_cols)
            y = fit_df["pm25_ugm3"].to_numpy(dtype=float)
            beta, resid, R = qr_fit(X, y)
            k = X.shape[1] - 1
            fit = fit_metrics(y, resid, k)
            se_class, se_hc1 = standard_errors(X, resid, R, k)
            vif = vif_by_auxiliary_regression(X, names)

            row = models[(models["scope"] == scope) & (models["spec"] == spec)].iloc[0]
            for field, value in (("r2_fit", fit["r2"]), ("adj_r2_fit", fit["adj_r2"]),
                                 ("rmse_fit", fit["rmse"]), ("mae_fit", fit["mae"]),
                                 ("n_fit", fit["n"]), ("k_predictors", k)):
                if not near(row[field], value, TOL_METRIC):
                    metric_diffs.append(f"{scope}/{spec}/{field}: {row[field]} vs {value}")

            if has_training:
                Xt, _ = design(test, spec, month_cols, city_cols)
                yt = test["pm25_ugm3"].to_numpy(dtype=float)
                resid_t = yt - Xt @ beta
                test_score = fit_metrics(yt, resid_t, k)
                published = coefs[(coefs["scope"] == scope) & (coefs["spec"] == spec)]
                beta_pub = np.array([
                    float(published.loc[published["term"] == n, "coef"].iloc[0])
                    for n in names])
                resid_pub = yt - Xt @ beta_pub
                test_pub = fit_metrics(yt, resid_pub, k)
                for field, value in (("r2_test", test_score["r2"]),
                                     ("rmse_test", test_score["rmse"]),
                                     ("mae_test", test_score["mae"]),
                                     ("n_test", test_score["n"])):
                    if not near(row[field], value, TOL_METRIC):
                        test_diffs.append(f"{scope}/{spec}/{field}: {row[field]} vs {value}")
                for field in ("r2_test", "rmse_test", "mae_test"):
                    if not near(row[field], test_pub[field.replace("_test", "")], TOL_METRIC):
                        test_diffs.append(f"{scope}/{spec}/published-coef {field}: "
                                          f"{row[field]} vs {test_pub[field.replace('_test', '')]}")
                eval_frame, eval_resid, eval_fitted = test, resid_t, yt - resid_t
                eval_sample = "test"
            else:
                if not (pd.isna(row["r2_test"]) and row["n_test"] == 0):
                    rule_bad.append(f"{scope}/{spec} has test metrics despite no training rows")
                eval_frame, eval_resid, eval_fitted = fit_df, resid, y - resid
                eval_sample = "fit"
            if row["eval_sample"] != eval_sample:
                rule_bad.append(f"{scope}/{spec} eval_sample {row['eval_sample']}")
            if not near(row["r2_eval"], fit["r2"] if not has_training else row["r2_test"], TOL_METRIC):
                rule_bad.append(f"{scope}/{spec} r2_eval not consistent")
            if row["split"] != ("train_test" if has_training else "in_sample_only"):
                rule_bad.append(f"{scope}/{spec} split label {row['split']}")

            ac1, het = eval_diagnostics(eval_frame, eval_resid, eval_fitted)
            for field, value in (("eval_resid_ac1", ac1),
                                 ("eval_corr_absresid_fitted", het),
                                 ("eval_rows", len(eval_resid))):
                if not near(row[field], value, TOL_METRIC):
                    diag_diffs.append(f"{scope}/{spec}/{field}: {row[field]} vs {value}")

            published = coefs[(coefs["scope"] == scope) & (coefs["spec"] == spec)]
            if sorted(published["term"]) != sorted(names):
                coef_diffs.append(f"{scope}/{spec} term set differs")
                continue
            published = published.set_index("term").loc[names]
            for j, name in enumerate(names):
                if name in spec_terms(spec):
                    reference_x = fit_df[name].to_numpy(dtype=float)
                    std_beta = float(beta[j] * reference_x.std(ddof=1) / y.std(ddof=1))
                else:
                    std_beta = float("nan")
                z = beta[j] / se_hc1[j]
                expected = {
                    "coef": beta[j], "se_classical": se_class[j], "se_hc1": se_hc1[j],
                    "ci95_low_hc1": beta[j] - Z95 * se_hc1[j],
                    "ci95_high_hc1": beta[j] + Z95 * se_hc1[j],
                    "std_beta": std_beta,
                }
                got = published.loc[name]
                for field, value in expected.items():
                    if not near(got[field], value):
                        coef_diffs.append(f"{scope}/{spec}/{name}/{field}")
                if not near(got["vif"], vif.get(name, float("nan")), TOL_ROUND4):
                    vif_diffs.append(f"{scope}/{spec}/{name}: {got['vif']} vs {vif.get(name, float('nan')):.4f}")
                p_expected = math.erfc(abs(z) / math.sqrt(2.0))
                if not near(got["p_hc1_approx"], p_expected, TOL_ROUND4):
                    p_diffs.append(f"{scope}/{spec}/{name}")

    check("inventory (complete / train / test rows) matches metrics",
          inventory == stage.get("inventory"), f"{len(inventory)} scopes, "
          f"mismatch={'yes' if inventory != stage.get('inventory') else 'no'}")
    check("train/test target-date boundaries and Chandigarh coverage",
          not boundary_bad,
          "; ".join(boundary_bad) if boundary_bad else
          "train years 2015-2018, test 2019-2020, no overlap; Chandigarh 0 train rows")
    check("fit metrics (R2, adjusted R2, RMSE, MAE) match QR recomputation",
          not metric_diffs, metric_diffs[:3] or "21 models agree")
    check("test metrics match, including published-coefficient test fit",
          not test_diffs, test_diffs[:3] or "5 cities + pooled agree")
    check("evaluation-sample and split labels are consistent",
          not rule_bad, rule_bad[:3] or "21 models agree")
    check("coefficients, classical/HC1 SEs, 95% CIs, std betas, p-values match",
          not coef_diffs, coef_diffs[:3] or "all terms agree")
    check("VIF matches auxiliary-regression recomputation",
          not vif_diffs, vif_diffs[:3] or f"{len(coefs)} terms agree")
    check("p-values match the normal approximation of the HC1 z-value",
          not p_diffs, p_diffs[:3] or "all terms agree")
    check("residual diagnostics match (lag-1 AC, |resid| vs fitted)",
          not diag_diffs, diag_diffs[:3] or "21 models agree")

    # ---- 4. leakage guards ------------------------------------------------
    predictors = set(coefs["term"]) - {"const"}
    bad_names = [c for c in predictors if "pm25" in c.lower() or "aqi" in c.lower()]
    fire_terms = {f"{m}_lag{k}" for m in ("total", "upwind") for k in range(FIRE_LAGS + 1)}
    allowed = set(WEATHER) | {"wind_sin", "wind_cos"} | fire_terms
    extra = [c for c in predictors if c not in allowed
             and not c.startswith("month_") and not c.startswith("city_")]
    check("no PM2.5/AQI predictor and only documented fire lags 0-3",
          not bad_names and not extra
          and not [c for c in predictors if "lag4" in c or "lag5" in c],
          f"bad={bad_names}, unexpected={extra}")

    # ---- 5. comparison table ---------------------------------------------
    comp_bad = []
    for _, row in comparison.iterrows():
        base = models[(models["scope"] == row["scope"]) & (models["spec"] == "weather")].iloc[0]
        total = models[(models["scope"] == row["scope"]) & (models["spec"] == "total")].iloc[0]
        up = models[(models["scope"] == row["scope"]) & (models["spec"] == "upwind")].iloc[0]
        for field, value in (("delta_r2_total", total["r2_eval"] - base["r2_eval"]),
                             ("delta_r2_upwind", up["r2_eval"] - base["r2_eval"]),
                             ("upwind_minus_total", up["r2_eval"] - total["r2_eval"]),
                             ("rmse_upwind", up["rmse_eval"]),
                             ("eval_sample", base["eval_sample"])):
            got = row[field]
            if isinstance(value, str):
                ok = str(got) == value
            else:
                ok = near(got, value, TOL_METRIC)
            if not ok:
                comp_bad.append(f"{row['scope']}/{field}")
    check("comparison table derives from the model metrics", not comp_bad,
          comp_bad[:3] or "7 scopes agree")

    # ---- 6. metrics payload ----------------------------------------------
    def records(df: pd.DataFrame) -> list[dict]:
        return json.loads(df.to_json(orient="records"))

    payload_bad = []
    if records(models) != stage.get("models"):
        payload_bad.append("models")
    if records(comparison) != stage.get("comparison"):
        payload_bad.append("comparison")
    pool = coefs[(coefs["scope"] == "pooled") & coefs["term"].str.contains("_lag")]
    if records(pool) != stage.get("pooled_fire_terms"):
        payload_bad.append("pooled_fire_terms")
    with_test = comparison[comparison["eval_sample"] == "test"]
    summary = stage.get("summary", {})
    if (summary.get("upwind_beats_total_r2") != int((with_test["upwind_minus_total"] > 0).sum())
            or summary.get("total_beats_upwind_r2") != int((with_test["upwind_minus_total"] < 0).sum())):
        payload_bad.append("summary counts")
    if not near(summary.get("pooled_delta_r2_upwind", float("nan")),
                float(with_test.loc[with_test["scope"] == "pooled", "delta_r2_upwind"].iloc[0]),
                TOL_METRIC):
        payload_bad.append("pooled delta")
    check("metrics payload models/comparison/pooled terms/summary match the CSVs",
          not payload_bad, payload_bad or "20 keys agree")

    method = stage.get("method", {})
    check("metrics records the method, split, complete-case and leakage policy",
          method.get("train_years") == list(TRAIN)
          and method.get("test_years") == list(TEST)
          and method.get("fire_lags") == FIRE_LAGS
          and "PM2.5 never a predictor" in method.get("leakage", "")
          and method.get("specs", {}).get("upwind") == spec_terms("upwind")
          and method.get("min_train_rows") == MIN_TRAIN_ROWS,
          f"keys={sorted(method)}")

    # ---- 7. files and figures --------------------------------------------
    out_rows = {Path(o["path"]).name: o["rows"] for o in stage.get("outputs", [])}
    check("output row counts match the CSVs",
          out_rows == {"regression_models.csv": len(models),
                       "regression_coefficients.csv": len(coefs),
                       "regression_comparison.csv": len(comparison)},
          out_rows)
    figures = stage.get("figures", [])
    problems = []
    for item in figures:
        path = Path(item["path"])
        size = png_size(path) if path.exists() else None
        if size is None or path.stat().st_size != item["bytes"] or min(size) < 400:
            problems.append(path.name)
    expected = {"stage4_regression_r2_by_spec.png", "stage4_regression_residuals.png"}
    on_disk = {p.name for p in config.FIGURES_DIR.glob("stage4_regression_*.png")}
    check("regression figures are real PNGs with recorded sizes",
          len(figures) == 2 and not problems and expected <= on_disk,
          f"figures={len(figures)}, problems={problems}")

    input_meta = stage.get("input", {})
    check("metrics input matches the feature table",
          input_meta.get("rows") == len(frame) == 13_152
          and input_meta.get("pm25_observed") == int(frame["pm25_ugm3"].notna().sum()) == 7_923
          and stage.get("command") == "python -B src/regression.py",
          f"rows={input_meta.get('rows')}, pm25={input_meta.get('pm25_observed')}")

    passed = sum(1 for c in CHECKS if c["ok"])
    result = {
        "stage": "stage4_checkpoint3_regression",
        "checks": CHECKS,
        "passed": passed,
        "failed": len(CHECKS) - passed,
        "all_passed": passed == len(CHECKS),
    }
    out = config.RESULTS_DIR / "stage4_regression_validation.json"
    backup = s4.backup_copy(out)
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    if backup:
        print(f"previous validation kept as {backup.name}")
    print(f"\n{passed}/{len(CHECKS)} checks passed -> {out}")
    return 0 if result["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
