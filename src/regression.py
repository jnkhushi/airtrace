"""Stage 4 Checkpoint 3 - linear regression of daily PM2.5 (descriptive).

Outcome: city-day PM2.5 (ug/m3). Predictors are same-day weather, the same-day
fire count and fire counts on the 1-3 preceding days, plus calendar-month fixed
effects. Nothing after day t enters any model, PM2.5 itself is never a
predictor, and no AQI-derived column is used: this is a same-day association
model, not a forecast. The two forecasting scenarios in DECISIONS.md (D34)
apply to Stage 5, where the target is day t+1 and day-t information
availability must be spelled out.

Three specifications are fitted on the same rows per scope:
    weather = weather terms + month effects
    total   = weather + fires_total_300km lag 0..3
    upwind  = weather + fires_upwind_300km lag 0..3
so the fire block's incremental contribution (delta R2) is comparable with and
without the wind-relative fire measure. Fire lags 0-3 are one collinear block;
individual lag coefficients are not interpreted separately.

Estimation: OLS via numpy least squares. Heteroscedasticity-robust (HC1)
standard errors sit next to the classical ones; 95% intervals use the normal
approximation (fit samples here exceed 250 rows, where a t critical value
differs only in the third decimal). VIF flags multicollinearity per term.
Residual diagnostics (lag-1 autocorrelation, |residual| vs fitted, skew,
quantiles) are recorded per model and plotted for the pooled upwind model.

Split: target-date years 2015-2018 train, 2019-2020 test (config.TRAIN_YEARS /
TEST_YEARS), the same boundary Stage 5 will use. Chandigarh's AQI record only
starts 2019-09-02, so it has no training rows; its models are fitted and scored
in-sample on all available days and labelled `in_sample_only`. For the same
reason the pooled model covers only the five cities that have a training
period, so its test sample never contains a city the fit never saw.

Run from the project root:
    python -B src/regression.py
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path
from statistics import NormalDist

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import config, etl_common, stage4_common as s4

WEATHER_TERMS = ("wind_speed_mean_kmh", "temperature_mean_c",
                 "rh_mean_pct", "precip_sum_mm")
FIRE_LAGS = 3
SPECS = ("weather", "total", "upwind")
SPEC_LABELS = {"weather": "weather + month",
               "total": "+ total fires (lag 0-3)",
               "upwind": "+ upwind fires (lag 0-3)"}
SPEC_COLORS = {"weather": "#9e9e9e", "total": "#e08214", "upwind": "#2166ac"}
CITY_ORDER = list(config.CITIES)
TRAIN = config.TRAIN_YEARS
TEST = config.TEST_YEARS
Z95 = 1.959963984540054
MIN_TRAIN_ROWS = 200
NORMAL = NormalDist()


def spec_terms(spec: str) -> list[str]:
    terms = list(WEATHER_TERMS) + ["wind_sin", "wind_cos"]
    if spec != "weather":
        terms += [f"{spec}_lag{k}" for k in range(FIRE_LAGS + 1)]
    return terms


def prepare(pdf: pd.DataFrame) -> pd.DataFrame:
    df = s4.add_fire_lags(pdf, FIRE_LAGS)
    df["month"] = df["Date"].dt.month.astype(int)
    radians = np.deg2rad(df["wind_dir_from_deg"].astype(float))
    df["wind_sin"] = np.sin(radians)
    df["wind_cos"] = np.cos(radians)
    return df


def complete_mask(frame: pd.DataFrame) -> pd.Series:
    need = ["pm25_ugm3"] + spec_terms("upwind")
    need += [f"total_lag{k}" for k in range(FIRE_LAGS + 1)]
    return frame[need].notna().all(axis=1)


def design_matrix(df: pd.DataFrame, spec: str, month_levels: list[str] | None = None,
                  city_levels: list[str] | None = None,
                  with_city: bool = False) -> tuple[pd.DataFrame, list[str], list[str]]:
    terms = spec_terms(spec)
    X = df[terms].astype(float).copy()
    dummies = pd.get_dummies(df["month"], prefix="month", dtype=float)
    if month_levels is None:
        reference = "month_1" if "month_1" in dummies.columns else min(dummies.columns)
        dummies = dummies.drop(columns=[reference])
        month_levels = list(dummies.columns)
    else:
        dummies = dummies.reindex(columns=month_levels, fill_value=0.0)
    X = pd.concat([X, dummies], axis=1)
    if with_city:
        city_dummies = pd.get_dummies(df["City"], prefix="city", dtype=float)
        if city_levels is None:
            city_dummies = city_dummies.drop(columns=["city_Delhi"])
            city_levels = list(city_dummies.columns)
        else:
            city_dummies = city_dummies.reindex(columns=city_levels, fill_value=0.0)
        X = pd.concat([X, city_dummies], axis=1)
    X.insert(0, "const", 1.0)
    return X, month_levels, city_levels or []


def ols(X: pd.DataFrame, y: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    Xv = X.to_numpy(dtype=float)
    yv = np.asarray(y, dtype=float)
    beta, *_ = np.linalg.lstsq(Xv, yv, rcond=None)
    return beta, yv - Xv @ beta, Xv


def score(y: np.ndarray, resid: np.ndarray, k: int) -> dict:
    n = int(len(y))
    sse = float(resid @ resid)
    sst = float(((y - y.mean()) ** 2).sum())
    r2 = 1.0 - sse / sst if sst > 0 else float("nan")
    dof = n - k - 1
    adj = 1.0 - (1.0 - r2) * (n - 1) / dof if dof > 0 else float("nan")
    return {"n": n, "r2": r2, "adj_r2": adj,
            "rmse": math.sqrt(sse / n), "mae": float(np.mean(np.abs(resid)))}


def standard_errors(Xv: np.ndarray, resid: np.ndarray, k: int):
    n = Xv.shape[0]
    dof = n - k - 1
    if dof <= 5:
        raise SystemExit(f"too few residual degrees of freedom (n={n}, k={k})")
    cond = float(np.linalg.cond(Xv))
    if not np.isfinite(cond) or cond > 1e10:
        raise SystemExit(f"design matrix is numerically singular (cond={cond:.3e})")
    xtx_inv = np.linalg.inv(Xv.T @ Xv)
    sigma2 = float(resid @ resid) / dof
    se_class = np.sqrt(np.diag(xtx_inv) * sigma2)
    meat = Xv.T @ (Xv * (resid ** 2)[:, None])
    cov_hc1 = xtx_inv @ meat @ xtx_inv * (n / dof)
    se_hc1 = np.sqrt(np.diag(cov_hc1))
    return se_class, se_hc1, cond


def vif_values(X: pd.DataFrame) -> dict:
    names = list(X.columns.drop("const"))
    Z = X[names].to_numpy(dtype=float)
    constant = [n for n, s in zip(names, Z.std(axis=0, ddof=1)) if s == 0]
    if constant:
        raise SystemExit(f"constant predictor columns: {constant}")
    inverse = np.linalg.inv(np.corrcoef(Z, rowvar=False))
    return {n: float(v) for n, v in zip(names, np.diag(inverse))}


def residual_ac1(eval_frame: pd.DataFrame) -> tuple[float, int]:
    values = []
    for _, sub in eval_frame.groupby("City"):
        r = sub.sort_values("Date")["resid"].to_numpy(dtype=float)
        if len(r) > 3 and r[:-1].std(ddof=1) > 0 and r[1:].std(ddof=1) > 0:
            values.append(float(np.corrcoef(r[:-1], r[1:])[0, 1]))
    return (float(np.mean(values)) if values else float("nan")), len(values)


def diagnostics(eval_frame: pd.DataFrame) -> dict:
    resid = eval_frame["resid"]
    fitted = eval_frame["fitted"]
    het = (float(np.corrcoef(np.abs(resid), fitted)[0, 1])
           if len(resid) > 3 and resid.abs().std(ddof=1) > 0 else float("nan"))
    ac1, groups = residual_ac1(eval_frame)
    return {
        "eval_rows": int(len(resid)),
        "eval_resid_mean": float(resid.mean()),
        "eval_resid_sd": float(resid.std(ddof=1)),
        "eval_resid_skew": float(resid.skew()),
        "eval_resid_q05": float(resid.quantile(0.05)),
        "eval_resid_q95": float(resid.quantile(0.95)),
        "eval_resid_ac1": ac1,
        "eval_ac1_groups": groups,
        "eval_corr_absresid_fitted": het,
    }


def fit_one(scope: str, frame: pd.DataFrame, spec: str, train: pd.DataFrame,
            test: pd.DataFrame, has_training: bool, with_city: bool):
    fit_df = train if has_training else frame
    X_fit, month_levels, city_levels = design_matrix(fit_df, spec, with_city=with_city)
    y_fit = fit_df["pm25_ugm3"].to_numpy(dtype=float)
    beta, resid_fit, Xv = ols(X_fit, y_fit)
    k = int(Xv.shape[1] - 1)
    fit_score = score(y_fit, resid_fit, k)
    se_class, se_hc1, cond = standard_errors(Xv, resid_fit, k)
    vif = vif_values(X_fit)

    if has_training and len(test) > 0:
        X_test, _, _ = design_matrix(test, spec, month_levels, city_levels, with_city)
        y_test = test["pm25_ugm3"].to_numpy(dtype=float)
        resid_test = y_test - X_test.to_numpy(dtype=float) @ beta
        test_score = score(y_test, resid_test, k)
        eval_frame = pd.DataFrame({
            "City": test["City"].to_numpy(), "Date": test["Date"].to_numpy(),
            "resid": resid_test, "fitted": y_test - resid_test})
        eval_sample = "test"
    else:
        test_score = {"n": 0, "r2": float("nan"), "adj_r2": float("nan"),
                      "rmse": float("nan"), "mae": float("nan")}
        eval_frame = pd.DataFrame({
            "City": fit_df["City"].to_numpy(), "Date": fit_df["Date"].to_numpy(),
            "resid": resid_fit, "fitted": y_fit - resid_fit})
        eval_sample = "fit"

    sd_y = float(np.std(y_fit, ddof=1))
    terms = spec_terms(spec)
    coef_rows = []
    for j, name in enumerate(X_fit.columns):
        coef, se_c, se_h = float(beta[j]), float(se_class[j]), float(se_hc1[j])
        z = coef / se_h if se_h > 0 else float("nan")
        coef_rows.append({
            "scope": scope, "spec": spec, "term": name, "n_fit": fit_score["n"],
            "coef": coef, "se_classical": se_c, "se_hc1": se_h,
            "ci95_low_hc1": coef - Z95 * se_h, "ci95_high_hc1": coef + Z95 * se_h,
            "p_hc1_approx": math.erfc(abs(z) / math.sqrt(2.0)) if se_h > 0 else float("nan"),
            "std_beta": (coef * float(X_fit[name].std(ddof=1)) / sd_y
                         if name in terms else float("nan")),
            "vif": vif.get(name, float("nan")),
        })

    diag = diagnostics(eval_frame)
    model = {
        "scope": scope, "spec": spec,
        "split": "train_test" if has_training else "in_sample_only",
        "fit_window": (f"{config.TRAIN_YEARS[0]}-{config.TRAIN_YEARS[1]}"
                       if has_training else
                       f"{fit_df['Date'].min().date()}..{fit_df['Date'].max().date()}"),
        "eval_sample": eval_sample,
        "n_fit": fit_score["n"], "k_predictors": k,
        "r2_fit": fit_score["r2"], "adj_r2_fit": fit_score["adj_r2"],
        "rmse_fit": fit_score["rmse"], "mae_fit": fit_score["mae"],
        "n_test": test_score["n"], "r2_test": test_score["r2"],
        "rmse_test": test_score["rmse"], "mae_test": test_score["mae"],
        "r2_eval": test_score["r2"] if has_training else fit_score["r2"],
        "rmse_eval": test_score["rmse"] if has_training else fit_score["rmse"],
        "mae_eval": test_score["mae"] if has_training else fit_score["mae"],
        "cond_number": cond, "max_vif": max(vif.values()),
    }
    model.update(diag)
    return model, coef_rows, eval_frame


def fit_all(frame: pd.DataFrame):
    models, coef_rows, eval_frames, inventory = [], [], {}, []
    trained = [city for city in CITY_ORDER
               if int((frame["City"].eq(city) & frame["pm25_ugm3"].notna()
                       & frame["Date"].dt.year.between(*TRAIN)).sum()) >= MIN_TRAIN_ROWS]
    scopes = [(city, frame[frame["City"] == city], False) for city in CITY_ORDER]
    # The pooled model needs a training period; Chandigarh has none, so it is
    # kept only as a per-city in-sample model.
    scopes.append(("pooled", frame[frame["City"].isin(trained)], True))
    for scope, sub, with_city in scopes:
        sub = sub[complete_mask(sub)].reset_index(drop=True)
        train = sub[sub["Date"].dt.year.between(*TRAIN)]
        test = sub[sub["Date"].dt.year.between(*TEST)]
        has_training = len(train) >= MIN_TRAIN_ROWS
        inventory.append({
            "scope": scope, "complete_rows": int(len(sub)),
            "train_rows": int(len(train)), "test_rows": int(len(test)),
            "has_training": bool(has_training),
        })
        for spec in SPECS:
            model, rows, eval_frame = fit_one(scope, sub, spec, train, test,
                                              has_training, with_city)
            models.append(model)
            coef_rows.extend(rows)
            eval_frames[(scope, spec)] = eval_frame
    return pd.DataFrame(models), pd.DataFrame(coef_rows), eval_frames, inventory, trained


def comparison_table(models_df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for scope in CITY_ORDER + ["pooled"]:
        sub = models_df[models_df["scope"] == scope].set_index("spec")
        base = sub.loc["weather"]
        total = sub.loc["total"]
        upwind = sub.loc["upwind"]
        rows.append({
            "scope": scope, "eval_sample": base["eval_sample"],
            "r2_weather": base["r2_eval"], "r2_total": total["r2_eval"],
            "r2_upwind": upwind["r2_eval"],
            "delta_r2_total": total["r2_eval"] - base["r2_eval"],
            "delta_r2_upwind": upwind["r2_eval"] - base["r2_eval"],
            "upwind_minus_total": upwind["r2_eval"] - total["r2_eval"],
            "rmse_weather": base["rmse_eval"], "rmse_total": total["rmse_eval"],
            "rmse_upwind": upwind["rmse_eval"],
        })
    return pd.DataFrame(rows)


def figure_r2(models_df: pd.DataFrame) -> plt.Figure:
    scopes = CITY_ORDER + ["pooled"]
    fig, ax = plt.subplots(figsize=(10.5, 4.8))
    width = 0.26
    x = np.arange(len(scopes))
    for i, spec in enumerate(SPECS):
        vals = []
        for scope in scopes:
            row = models_df[(models_df["scope"] == scope) & (models_df["spec"] == spec)].iloc[0]
            vals.append(0.0 if pd.isna(row["r2_eval"]) else float(row["r2_eval"]))
        bars = ax.bar(x + (i - 1) * width, vals, width,
                      label=SPEC_LABELS[spec], color=SPEC_COLORS[spec])
        for bar, scope in zip(bars, scopes):
            if scope == "Chandigarh":
                bar.set_hatch("//")
                bar.set_edgecolor("black")
    ax.set_xticks(x, [("pooled (5 cities)" if s == "pooled"
                       else s + ("*" if s == "Chandigarh" else "")) for s in scopes])
    ax.axhline(0.0, color="black", linewidth=0.8)
    ax.set_ylabel("R$^2$ on the evaluation sample")
    ax.set_title("Daily PM2.5 regression: weather-only vs fire specifications\n"
                 "2019-2020 held-out test for five cities and pooled; "
                 "*Chandigarh in-sample only (no 2015-2018 AQI)")
    ax.legend(frameon=False, ncols=3, loc="upper center", bbox_to_anchor=(0.5, -0.10))
    fig.tight_layout()
    return fig


def figure_residuals(eval_frame: pd.DataFrame) -> plt.Figure:
    resid = eval_frame["resid"].to_numpy(dtype=float)
    fitted = eval_frame["fitted"].to_numpy(dtype=float)
    fig, axes = plt.subplots(2, 2, figsize=(10.5, 7.5))

    ax = axes[0, 0]
    ax.scatter(fitted, resid, s=8, alpha=0.35, color="#2166ac", linewidths=0)
    ax.axhline(0.0, color="black", linewidth=0.8)
    ax.set_xlabel("fitted PM2.5 (ug/m3)")
    ax.set_ylabel("residual (observed - fitted)")
    ax.set_title("(a) residual vs fitted")

    ax = axes[0, 1]
    ax.hist(resid, bins=60, color="#2166ac", alpha=0.75, density=True)
    mean, sd = float(resid.mean()), float(resid.std(ddof=1))
    grid = np.linspace(resid.min(), resid.max(), 300)
    ax.plot(grid, np.exp(-0.5 * ((grid - mean) / sd) ** 2) / (sd * math.sqrt(2 * math.pi)),
            color="black", linewidth=1.2, label="normal, same mean/sd")
    ax.set_xlabel("residual (ug/m3)")
    ax.set_ylabel("density")
    ax.set_title(f"(b) residual distribution (skew {pd.Series(resid).skew():.2f})")
    ax.legend(frameon=False)

    ax = axes[1, 0]
    ordered = np.sort(resid)
    p = (np.arange(1, len(ordered) + 1) - 0.5) / len(ordered)
    q = np.array([NORMAL.inv_cdf(float(v)) for v in p])
    ax.scatter(q, ordered, s=6, alpha=0.5, color="#2166ac", linewidths=0)
    ax.plot(q, mean + sd * q, color="black", linewidth=1.0)
    ax.set_xlabel("normal quantile")
    ax.set_ylabel("residual (ug/m3)")
    ax.set_title("(c) normal Q-Q")

    ax = axes[1, 1]
    months = pd.to_datetime(eval_frame["Date"]).dt.month
    by_month = pd.DataFrame({"month": months, "resid": resid}).groupby("month")["resid"].mean()
    ax.bar(by_month.index, by_month.to_numpy(), color="#2166ac")
    ax.axhline(0.0, color="black", linewidth=0.8)
    ax.set_xticks(range(1, 13))
    ax.set_xlabel("calendar month")
    ax.set_ylabel("mean residual (ug/m3)")
    ax.set_title("(d) mean residual by month")

    fig.suptitle("Pooled upwind-fire specification, 2019-2020 held-out residuals", y=1.00)
    fig.tight_layout()
    return fig


def records(df: pd.DataFrame) -> list[dict]:
    return json.loads(df.to_json(orient="records"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    started = time.time()

    spark = etl_common.get_spark("airtrace-stage4-regression")
    pdf = s4.daily_pandas(spark)
    spark.stop()

    total_na = pdf["fires_total_300km"].isna()
    upwind_na = pdf["fires_upwind_300km"].isna()
    if not (total_na == upwind_na).all():
        raise SystemExit("total and upwind fire counts are not missing on the same days")
    frame = prepare(pdf)
    print(f"input: {len(frame):,} city-days, {frame['City'].nunique()} cities, "
          f"{frame['Date'].min().date()}..{frame['Date'].max().date()}")
    print(f"PM2.5 observed: {int(frame['pm25_ugm3'].notna().sum()):,} | "
          f"fire NaN days: {int(total_na.sum()):,}")

    models_df, coef_df, eval_frames, inventory, pooled_cities = fit_all(frame)
    comparison = comparison_table(models_df)

    num_models = ["r2_fit", "adj_r2_fit", "rmse_fit",
                  "mae_fit", "r2_test", "rmse_test", "mae_test",
                  "r2_eval", "rmse_eval", "mae_eval", "cond_number", "max_vif",
                  "eval_resid_mean", "eval_resid_sd", "eval_resid_skew",
                  "eval_resid_q05", "eval_resid_q95", "eval_resid_ac1",
                  "eval_corr_absresid_fitted"]
    int_models = ["n_fit", "k_predictors", "n_test", "eval_rows", "eval_ac1_groups"]
    models_df[num_models] = models_df[num_models].astype(float).round(6)
    models_df[int_models] = models_df[int_models].astype(int)
    comparison = comparison.round(6)
    coef_df[["coef", "se_classical", "se_hc1", "ci95_low_hc1", "ci95_high_hc1",
             "std_beta"]] = coef_df[["coef", "se_classical", "se_hc1", "ci95_low_hc1",
                                     "ci95_high_hc1", "std_beta"]].round(8)
    coef_df[["p_hc1_approx", "vif"]] = coef_df[["p_hc1_approx", "vif"]].round(4)

    print("\ncomplete-case rows per scope (fire lag 0-3 + weather + PM2.5):")
    print(pd.DataFrame(inventory).to_string(index=False))

    print("\nmodels (R2/RMSE on fit sample and on the 2019-2020 test sample):")
    show = models_df[["scope", "spec", "split", "n_fit", "k_predictors", "r2_fit",
                      "adj_r2_fit", "rmse_fit", "n_test", "r2_test", "rmse_test",
                      "mae_test", "max_vif", "eval_resid_ac1"]]
    print(show.to_string(index=False, float_format=lambda v: f"{v:.4f}"))

    print("\ntotal vs upwind comparison (evaluation sample: test where a training "
          "period exists, otherwise fit):")
    print(comparison.to_string(index=False, float_format=lambda v: f"{v:.4f}"))

    print("\npooled fire-block coefficients (HC1 SE, 95% CI):")
    pool = coef_df[(coef_df["scope"] == "pooled") & (coef_df["term"].str.contains("_lag"))]
    print(pool[["spec", "term", "coef", "se_hc1", "ci95_low_hc1", "ci95_high_hc1",
                "std_beta", "vif"]].to_string(index=False))

    up = eval_frames[("pooled", "upwind")]
    ac1, groups = residual_ac1(up)
    print(f"\npooled upwind test residuals: lag-1 autocorrelation {ac1:.3f} "
          f"(mean of {groups} per-city values); corr(|resid|, fitted) "
          f"{float(np.corrcoef(np.abs(up['resid']), up['fitted'])[0, 1]):.3f}")

    outputs = [
        s4.write_csv(models_df, config.RESULTS_DIR / "regression_models.csv"),
        s4.write_csv(coef_df, config.RESULTS_DIR / "regression_coefficients.csv"),
        s4.write_csv(comparison, config.RESULTS_DIR / "regression_comparison.csv"),
    ]
    figures = [
        s4.save_figure(figure_r2(models_df),
                       config.FIGURES_DIR / "stage4_regression_r2_by_spec.png"),
        s4.save_figure(figure_residuals(up),
                       config.FIGURES_DIR / "stage4_regression_residuals.png"),
    ]
    for item in outputs + figures:
        if item["previous_backup"]:
            print(f"previous file kept as {Path(item['previous_backup']).name}")

    scopes_with_test = comparison[comparison["eval_sample"] == "test"]
    payload = {
        "method": {
            "model": "OLS, levels of PM2.5, numpy least squares",
            "outcome": "pm25_ugm3 on the target date (same-day association)",
            "specs": {spec: spec_terms(spec) for spec in SPECS},
            "month_effects": "11 calendar-month dummies, January reference",
            "city_effects_pooled": "4 city dummies, Delhi reference; pooled model "
                                   "covers the five cities with a training period",
            "pooled_cities": pooled_cities,
            "fire_lags": FIRE_LAGS,
            "train_years": list(TRAIN), "test_years": list(TEST),
            "standard_errors": "classical and HC1; 95% CI from normal approximation",
            "multicollinearity": "VIF from the inverse predictor correlation matrix",
            "complete_cases": "rows complete on outcome, weather, wind and fire lag 0-3; no imputation",
            "leakage": "same-day or lagged predictors only; PM2.5 never a predictor; no AQI-derived term",
            "min_train_rows": MIN_TRAIN_ROWS,
        },
        "input": {"table": "city_daily_features_all_types", "rows": int(len(frame)),
                  "cities": int(frame["City"].nunique()),
                  "pm25_observed": int(frame["pm25_ugm3"].notna().sum())},
        "inventory": inventory,
        "models": records(models_df),
        "comparison": records(comparison),
        "pooled_fire_terms": records(pool),
        "summary": {
            "test_scopes": int(len(scopes_with_test)),
            "upwind_beats_total_r2": int((scopes_with_test["upwind_minus_total"] > 0).sum()),
            "total_beats_upwind_r2": int((scopes_with_test["upwind_minus_total"] < 0).sum()),
            "median_delta_r2_total": float(scopes_with_test["delta_r2_total"].median()),
            "median_delta_r2_upwind": float(scopes_with_test["delta_r2_upwind"].median()),
            "pooled_delta_r2_total": float(
                scopes_with_test.loc[scopes_with_test["scope"] == "pooled",
                                     "delta_r2_total"].iloc[0]),
            "pooled_delta_r2_upwind": float(
                scopes_with_test.loc[scopes_with_test["scope"] == "pooled",
                                     "delta_r2_upwind"].iloc[0]),
            "chandigarh_note": "no 2015-2018 AQI rows; in-sample fit only, "
                               "excluded from the pooled model",
        },
        "outputs": outputs,
        "figures": figures,
        "command": "python -B src/regression.py",
        "runtime_seconds": round(time.time() - started, 1),
    }
    etl_common.update_metrics("stage4_regression", payload, stage="stage4_analysis")
    print(f"\nmetrics: stage4_analysis.stage4_regression | "
          f"{payload['runtime_seconds']}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
