"""Stage 4 analysis, run one checkpoint at a time.

Checkpoint 1 (`--checkpoint descriptive`):
  * monthly and yearly fire / PM2.5 climatology per city,
  * per-city PM2.5 summary over the full record and over the fair common
    window (every city has data: 2019-09-02..2020-07-01),
  * city x calendar-month mean PM2.5,
  * four figures under results/figures/ and five CSV tables under results/.

Checkpoint 2 (`--checkpoint correlation`):
  * per-city Pearson r between PM2.5 and total / upwind fire counts at fire
    lead lags 0-5, with the pairwise-complete n for every cell,
  * a pooled r computed on within-city demeaned values (secondary; labelled),
  * lag-curve figures and three CSVs.

Checkpoint 3 lives in `src/regression.py` (same-day PM2.5 regression with a
2015-2018 / 2019-2020 split): it shares `stage4_common.add_fire_lags` and
`stage4_common.write_csv` with this module but is a separate entry point.

Lag convention: lag k pairs PM2.5 on date t with the fire count on date t-k.
A positive lag therefore means the fires come BEFORE the PM2.5 reading; the
data are never correlated with future fires (checked twice, in this script
against the Stage 3 lag columns and in scripts/verify_stage4_correlation.py
with an explicit date join).

Every figure is drawn here with matplotlib (Agg backend); no per-point data
is exported for plotting by another tool.

PM2.5 monthly climatology uses the full years 2015-2019 only: the AQI record
ends 2020-07-01, so including 2020 would mean comparing a truncated year of
summer months against complete years and exaggerating the seasonal cycle.
Fire climatology uses the full feature window 2015-01-01..2020-12-31: the
FIRMS archive was requested for that whole span, so a zero count is a measured
zero, not a missing month (checks in scripts/verify_stage4.py).

Run from the project root:
    python -B src/analysis.py --checkpoint descriptive
    python -B src/analysis.py --checkpoint correlation
"""

from __future__ import annotations

import argparse
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import config, etl_common, stage4_common as s4
from src.stage4_common import FIRE_METRICS

STANDARD = config.PM25_STANDARD_24H_UGM3
MONTH_LABELS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MAX_LAG = 5

# One colour per city, reused by every Stage 4 figure.
CITY_COLORS = {
    "Delhi": "#b2182b",
    "Gurugram": "#ef8a62",
    "Amritsar": "#2166ac",
    "Chandigarh": "#67a9cf",
    "Jaipur": "#1b7837",
    "Lucknow": "#7b3294",
}

# The window in which all six cities have PM2.5 data (Chandigarh starts
# 2019-09-02; every city's record ends 2020-07-01).
COMMON_START = pd.Timestamp("2019-09-02")
COMMON_END = pd.Timestamp("2020-07-01")


def _round(value, digits=4):
    return None if value is None or pd.isna(value) else round(float(value), digits)


def coverage_table(pdf: pd.DataFrame) -> pd.DataFrame:
    """PM2.5 coverage per city, read from the feature table itself."""
    rows = []
    for city in config.CITIES:
        sub = pdf[pdf["City"] == city]
        have = sub[sub["pm25_ugm3"].notna()]
        rows.append({
            "City": city,
            "feature_days": len(sub),
            "pm25_days": len(have),
            "pm25_first_date": have["Date"].min().date().isoformat(),
            "pm25_last_date": have["Date"].max().date().isoformat(),
        })
    return pd.DataFrame(rows)


def monthly_fires(pdf: pd.DataFrame) -> pd.DataFrame:
    df = pdf.assign(month=pdf["Date"].dt.month)
    out = (
        df.groupby(["City", "month"], as_index=False)
        .agg(
            city_days=("Date", "size"),
            mean_fires_total_300km=("fires_total_300km", "mean"),
            mean_fires_upwind_300km=("fires_upwind_300km", "mean"),
            mean_frp_upwind_300km_sum=("frp_upwind_300km_sum", "mean"),
        )
    )
    for col in ["mean_fires_total_300km", "mean_fires_upwind_300km",
                "mean_frp_upwind_300km_sum"]:
        out[col] = out[col].round(4)
    return out.sort_values(["City", "month"], ignore_index=True)


def yearly_summary(pdf: pd.DataFrame) -> pd.DataFrame:
    df = pdf.assign(year=pdf["Date"].dt.year)
    out = (
        df.groupby(["City", "year"], as_index=False)
        .agg(
            days=("Date", "size"),
            pm25_days=("pm25_ugm3", "count"),
            mean_pm25_ugm3=("pm25_ugm3", "mean"),
            mean_fires_total_300km=("fires_total_300km", "mean"),
            mean_fires_upwind_300km=("fires_upwind_300km", "mean"),
        )
    )
    for col in ["mean_pm25_ugm3", "mean_fires_total_300km",
                "mean_fires_upwind_300km"]:
        out[col] = out[col].round(3)
    return out


def monthly_pm25(pdf: pd.DataFrame) -> pd.DataFrame:
    """City x calendar month, full years 2015-2019 only (see module docstring)."""
    df = pdf[(pdf["Date"].dt.year >= 2015) & (pdf["Date"].dt.year <= 2019)]
    df = df[df["pm25_ugm3"].notna()].assign(month=df["Date"].dt.month)
    rows = []
    for (city, month), sub in df.groupby(["City", "month"]):
        above = int((sub["pm25_ugm3"] > STANDARD).sum())
        rows.append({
            "City": city,
            "month": int(month),
            "days": int(len(sub)),
            "years_covered": int(sub["Date"].dt.year.nunique()),
            "mean_pm25_ugm3": round(float(sub["pm25_ugm3"].mean()), 3),
            "median_pm25_ugm3": round(float(sub["pm25_ugm3"].median()), 3),
            "max_pm25_ugm3": round(float(sub["pm25_ugm3"].max()), 3),
            "days_above_standard": above,
            "pct_days_above_standard": round(100.0 * above / len(sub), 3),
        })
    return pd.DataFrame(rows).sort_values(["City", "month"], ignore_index=True)


def city_window_summary(sub: pd.DataFrame, city: str, window: str) -> dict:
    pm = sub["pm25_ugm3"].dropna()
    above = int((pm > STANDARD).sum())
    worst_date = None
    if len(pm):
        worst_date = sub.loc[sub["pm25_ugm3"].idxmax(), "Date"].date().isoformat()
    return {
        "City": city,
        "window": window,
        "days": int(len(sub)),
        "pm25_days": int(len(pm)),
        "pm25_missing": int(sub["pm25_ugm3"].isna().sum()),
        "mean_pm25_ugm3": _round(pm.mean(), 3),
        "median_pm25_ugm3": _round(pm.median(), 3),
        "p95_pm25_ugm3": _round(pm.quantile(0.95), 3),
        "max_pm25_ugm3": _round(pm.max(), 3),
        "max_pm25_date": worst_date,
        "days_above_standard": above,
        "pct_days_above_standard": (
            None if len(pm) == 0 else round(100.0 * above / len(pm), 3)
        ),
        "mean_fires_total_300km": _round(sub["fires_total_300km"].mean(), 3),
        "mean_fires_upwind_300km": _round(sub["fires_upwind_300km"].mean(), 3),
    }


def city_summaries(pdf: pd.DataFrame) -> pd.DataFrame:
    common = pdf[
        (pdf["Date"] >= COMMON_START) & (pdf["Date"] <= COMMON_END)
    ]
    rows = []
    for city in config.CITIES:
        rows.append(city_window_summary(
            pdf[pdf["City"] == city], city, "full_2015_01_01_2020_12_31"))
        rows.append(city_window_summary(
            common[common["City"] == city], city,
            "common_2019_09_02_2020_07_01"))
    return pd.DataFrame(rows)


def peak_month(series_by_month: pd.Series) -> int:
    return int(series_by_month.idxmax())


def make_figures(pdf: pd.DataFrame, mf: pd.DataFrame, mp: pd.DataFrame,
                 suffix: str = "") -> list[dict]:
    saved = []
    fig_dir = config.FIGURES_DIR

    # 1. Monthly fire climatology, total and upwind, one line per city.
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.5), sharey=False)
    for city in config.CITIES:
        sub = mf[mf["City"] == city]
        axes[0].plot(sub["month"], sub["mean_fires_total_300km"],
                     marker="o", ms=3, lw=1.4, color=CITY_COLORS[city], label=city)
        axes[1].plot(sub["month"], sub["mean_fires_upwind_300km"],
                     marker="o", ms=3, lw=1.4, color=CITY_COLORS[city], label=city)
    for ax, title in zip(
        axes, ["Fires within 300 km", "Upwind fires within 300 km"]
    ):
        ax.set_title(title)
        ax.set_xlabel("calendar month")
        ax.set_ylabel("mean detections per city-day")
        ax.set_xticks(range(1, 13))
        ax.set_xticklabels(MONTH_LABELS, fontsize=8)
        ax.grid(alpha=0.3)
    axes[0].legend(fontsize=8, frameon=False)
    fig.suptitle("Monthly fire climatology, 2015-2020 (all confidence N/H)")
    fig.tight_layout()
    saved.append(s4.save_figure(fig, fig_dir / f"stage4_monthly_fires{suffix}.png"))
    plt.close(fig)

    # 2. Monthly PM2.5 climatology, full years 2015-2019.
    fig, ax = plt.subplots(figsize=(8, 4.5))
    for city in config.CITIES:
        sub = mp[mp["City"] == city]
        ax.plot(sub["month"], sub["mean_pm25_ugm3"],
                marker="o", ms=3, lw=1.4, color=CITY_COLORS[city], label=city)
    ax.axhline(STANDARD, color="black", lw=1, ls="--",
               label=f"CPCB 24-h standard ({STANDARD:g} ug/m3)")
    ax.set_title("Monthly mean PM2.5, 2015-2019")
    ax.set_xlabel("calendar month")
    ax.set_ylabel("mean PM2.5 (ug/m3)")
    ax.set_xticks(range(1, 13))
    ax.set_xticklabels(MONTH_LABELS, fontsize=8)
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8, frameon=False)
    fig.tight_layout()
    saved.append(s4.save_figure(fig, fig_dir / f"stage4_monthly_pm25_by_city{suffix}.png"))
    plt.close(fig)

    # 3. Monthly mean PM2.5 through the record (2020 stops at the AQI end).
    fig, ax = plt.subplots(figsize=(11, 4.5))
    work = pdf[pdf["pm25_ugm3"].notna()].assign(
        month_start=lambda d: d["Date"].dt.to_period("M").dt.to_timestamp())
    monthly = (
        work.groupby(["City", "month_start"], as_index=False)
        .agg(mean_pm25=("pm25_ugm3", "mean"), days=("pm25_ugm3", "size"))
        .query("days >= 20")  # a month needs most of its days to be plotted
    )
    for city in config.CITIES:
        sub = monthly[monthly["City"] == city]
        ax.plot(sub["month_start"], sub["mean_pm25"],
                lw=1.2, color=CITY_COLORS[city], label=city)
    ax.axhline(STANDARD, color="black", lw=1, ls="--",
               label=f"CPCB 24-h standard ({STANDARD:g} ug/m3)")
    ax.set_title("Monthly mean PM2.5 by city (months with >= 20 PM2.5 days)")
    ax.set_ylabel("mean PM2.5 (ug/m3)")
    ax.set_xlabel("month")
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8, frameon=False, ncol=4)
    fig.tight_layout()
    saved.append(s4.save_figure(fig, fig_dir / f"stage4_pm25_timeseries{suffix}.png"))
    plt.close(fig)

    # 4. City x month mean PM2.5 heatmap (2015-2019).
    cities = list(config.CITIES)
    matrix = (
        mp.pivot(index="City", columns="month", values="mean_pm25_ugm3")
        .reindex(index=cities, columns=range(1, 13))
    )
    fig, ax = plt.subplots(figsize=(10, 3.6))
    im = ax.imshow(matrix.values, aspect="auto", cmap="YlOrRd")
    ax.set_xticks(range(12))
    ax.set_xticklabels(MONTH_LABELS)
    ax.set_yticks(range(len(cities)))
    ax.set_yticklabels(cities)
    for i in range(matrix.shape[0]):
        for j in range(matrix.shape[1]):
            value = matrix.values[i, j]
            if pd.notna(value):
                ax.text(j, i, f"{value:.0f}", ha="center", va="center",
                        fontsize=7,
                        color="black" if value < 120 else "white")
    fig.colorbar(im, ax=ax, label="mean PM2.5 (ug/m3)")
    ax.set_title("City x calendar month mean PM2.5, 2015-2019")
    fig.tight_layout()
    saved.append(s4.save_figure(fig, fig_dir / f"stage4_city_month_pm25_heatmap{suffix}.png"))
    plt.close(fig)
    return saved


def descriptive(build_suffix: str = "") -> int:
    spark = etl_common.get_spark("airtrace-stage4-descriptive")
    pdf = s4.daily_pandas(spark)
    spark.stop()

    print(f"feature rows: {len(pdf):,} | cities: {pdf['City'].nunique()} | "
          f"dates: {pdf['Date'].min().date()} .. {pdf['Date'].max().date()}")

    cov = coverage_table(pdf)
    print("\nPM2.5 coverage read from the feature table:")
    print(cov.to_string(index=False))

    mf = monthly_fires(pdf)
    ys = yearly_summary(pdf)
    mp = monthly_pm25(pdf)
    cs = city_summaries(pdf)

    outputs = [
        s4.write_csv(mf, config.RESULTS_DIR / f"monthly_fires{build_suffix}.csv"),
        s4.write_csv(ys, config.RESULTS_DIR / f"yearly_fires_pm25{build_suffix}.csv"),
        s4.write_csv(mp, config.RESULTS_DIR / f"monthly_pm25{build_suffix}.csv"),
        s4.write_csv(cs, config.RESULTS_DIR / f"city_pm25_summary{build_suffix}.csv"),
    ]
    figures = make_figures(pdf, mf, mp, suffix=build_suffix)

    # --- printed sanity checks (all measured) ---
    overall_month = mf.groupby("month")["mean_fires_total_300km"].mean()
    overall_upwind = mf.groupby("month")["mean_fires_upwind_300km"].mean()
    peak_fire_month = peak_month(overall_month)
    peak_upwind_month = peak_month(overall_upwind)
    print(f"\nregional monthly mean fires: peak in {MONTH_LABELS[peak_fire_month - 1]} "
          f"({overall_month.max():.2f} detections/city-day); "
          f"upwind peak in {MONTH_LABELS[peak_upwind_month - 1]} "
          f"({overall_upwind.max():.2f})")

    pm_month = mp.groupby("month")["mean_pm25_ugm3"].mean()
    print(f"mean PM2.5 (2015-2019) peaks in "
          f"{MONTH_LABELS[peak_month(pm_month) - 1]} ({pm_month.max():.1f} ug/m3)")

    print("\nper-city worst calendar month by mean PM2.5 (2015-2019):")
    for city in config.CITIES:
        sub = mp[mp["City"] == city]
        row = sub.loc[sub["mean_pm25_ugm3"].idxmax()]
        print(f"  {city:<11}{MONTH_LABELS[int(row['month']) - 1]:>4}  "
              f"{row['mean_pm25_ugm3']:7.1f} ug/m3  "
              f"({row['pct_days_above_standard']:.1f}% of days above {STANDARD:g})")

    common = cs[cs["window"] == "common_2019_09_02_2020_07_01"]
    print("\nfair common window 2019-09-02..2020-07-01:")
    print(common[["City", "pm25_days", "mean_pm25_ugm3", "p95_pm25_ugm3",
                  "days_above_standard", "mean_fires_upwind_300km"]]
          .to_string(index=False))
    pooled = common["mean_pm25_ugm3"].mean()
    print(f"pooled mean (unweighted mean of the six city means): {pooled:.2f} ug/m3")

    print("\nDelhi mean PM2.5 by year (full record):")
    d = ys[ys["City"] == "Delhi"]
    for _, r in d.iterrows():
        print(f"  {int(r['year'])}  {r['mean_pm25_ugm3']:7.2f} ug/m3  "
              f"({int(r['pm25_days'])} days)")

    payload = {
        "command": "python -B src/analysis.py --checkpoint descriptive",
        "variant": "all_types",
        "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "input": {
            "table": str(config.PROCESSED_FEATURES / "city_daily_features_all_types"),
            "rows": int(len(pdf)),
            "cities": int(pdf["City"].nunique()),
            "date_min": pdf["Date"].min().date().isoformat(),
            "date_max": pdf["Date"].max().date().isoformat(),
            "pm25_days": int(pdf["pm25_ugm3"].notna().sum()),
        },
        "threshold": {
            "pm25_standard_24h_ugm3": STANDARD,
            "basis": "CPCB National Ambient Air Quality Standard for PM2.5, "
                     "24-hour average; external standard used only to count "
                     "exceedance days",
            "comparison": "strictly greater than the standard",
        },
        "windows": {
            "fires": "2015-01-01..2020-12-31 (complete FIRMS archive window)",
            "pm25_monthly_climatology": "full years 2015-2019 only; 2020 AQI "
                                        "ends 2020-07-01",
            "common": f"{COMMON_START.date()}..{COMMON_END.date()}",
        },
        "pm25_city_months": {
            "expected_cells": len(config.CITIES) * 12,
            "with_data": int(len(mp)),
            "note": "cells missing because the city has no PM2.5 in those "
                    "calendar months before its record starts (Chandigarh has "
                    "no PM2.5 before 2019-09-02, so Jan-Aug do not exist)",
        },
        "coverage": cov.to_dict(orient="records"),
        "fire_peak_month": MONTH_LABELS[peak_fire_month - 1],
        "fire_peak_mean_monthly": round(float(overall_month.max()), 4),
        "fire_upwind_peak_month": MONTH_LABELS[peak_upwind_month - 1],
        "pm25_peak_month_2015_2019": MONTH_LABELS[peak_month(pm_month) - 1],
        "city_summary": cs.to_dict(orient="records"),
        "pooled_common_mean_pm25_ugm3": round(float(pooled), 3),
        "outputs": outputs,
        "figures": figures,
    }
    # A suffixed run is a verification run: keep its numbers out of the real
    # metrics file so a check cannot silently replace measured deliverables.
    section = "stage4_descriptive" if not build_suffix else "stage4_descriptive_verify"
    etl_common.update_metrics(section, payload, stage="stage4_analysis")

    print("\nwrote:")
    for item in outputs + figures:
        print(f"  {item['path']}  ({item.get('rows', '')}"
              f"{' rows, ' if 'rows' in item else ''}{item['bytes']:,} bytes)")
    return 0


def pearson_stats(x: np.ndarray, y: np.ndarray) -> dict:
    """Pearson r with pairwise-complete n.

    The 95% interval and the p-value use the Fisher z transform
    (atanh(r) * sqrt(n - 3)). They assume independent observations; daily
    series are autocorrelated, so both are optimistic and are reported as
    approximate, never as proof of an effect.
    """
    n = int(len(x))
    if n < 4:
        return {"n": n, "r": None, "ci_low": None, "ci_high": None,
                "p_approx": None}
    sx, sy = float(np.std(x, ddof=1)), float(np.std(y, ddof=1))
    if sx == 0.0 or sy == 0.0:
        return {"n": n, "r": None, "ci_low": None, "ci_high": None,
                "p_approx": None, "note": "zero variance"}
    r = float(((x - x.mean()) * (y - y.mean())).sum() / ((n - 1) * sx * sy))
    z = math.atanh(min(max(r, -0.999999), 0.999999))
    se = 1.0 / math.sqrt(n - 3)
    return {
        "n": n,
        "r": r,
        "ci_low": math.tanh(z - 1.96 * se),
        "ci_high": math.tanh(z + 1.96 * se),
        "p_approx": math.erfc(abs(z) / math.sqrt(2.0)),
    }


def stored_lag_mismatches(pdf: pd.DataFrame) -> dict:
    """Compare computed lags 1-3 with the Stage 3 `_lagN` columns."""
    out = {}
    for label, col in FIRE_METRICS:
        for k in (1, 2, 3):
            stored = pdf[f"{col}_lag{k}"]
            computed = pdf[f"{label}_lag{k}"]
            both = stored.notna() & computed.notna()
            mismatch = int((stored[both] != computed[both]).sum())
            out[f"{col}_lag{k}"] = mismatch
    return out


def correlation_by_city(pdf: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for city in config.CITIES:
        sub = pdf[pdf["City"] == city]
        for label, _ in FIRE_METRICS:
            for k in range(MAX_LAG + 1):
                pair = sub[["pm25_ugm3", f"{label}_lag{k}"]].dropna()
                stats = pearson_stats(pair["pm25_ugm3"].to_numpy(),
                                      pair[f"{label}_lag{k}"].to_numpy())
                rows.append({
                    "City": city,
                    "fire_metric": label,
                    "lag_days": k,
                    "n": stats["n"],
                    "r": stats["r"],
                    "r_ci_low": stats["ci_low"],
                    "r_ci_high": stats["ci_high"],
                    "p_approx_fisher_z": stats["p_approx"],
                })
    out = pd.DataFrame(rows)
    for col in ("r", "r_ci_low", "r_ci_high", "p_approx_fisher_z"):
        out[col] = out[col].astype(float).round(6)
    return out.sort_values(["City", "fire_metric", "lag_days"],
                           ignore_index=True)


def pooled_demeaned(pdf: pd.DataFrame) -> pd.DataFrame:
    """Secondary pooled r after subtracting each city's own mean.

    Both variables are demeaned inside the city on the same pairwise-complete
    rows used for that lag, then all cities are stacked. This removes
    between-city level differences (e.g. Delhi's high baseline) but it is not
    a hierarchical model and it does not remove seasonality.
    """
    rows = []
    for label, _ in FIRE_METRICS:
        for k in range(MAX_LAG + 1):
            fcol = f"{label}_lag{k}"
            pair = pdf[["City", "pm25_ugm3", fcol]].dropna()
            x = pair["pm25_ugm3"] - pair.groupby("City")["pm25_ugm3"].transform("mean")
            y = pair[fcol] - pair.groupby("City")[fcol].transform("mean")
            stats = pearson_stats(x.to_numpy(), y.to_numpy())
            rows.append({
                "fire_metric": label,
                "lag_days": k,
                "n": stats["n"],
                "n_cities": int(pair["City"].nunique()),
                "r_pooled_demeaned": stats["r"],
                "r_ci_low": stats["ci_low"],
                "r_ci_high": stats["ci_high"],
                "p_approx_fisher_z": stats["p_approx"],
            })
    out = pd.DataFrame(rows)
    for col in ("r_pooled_demeaned", "r_ci_low", "r_ci_high",
                "p_approx_fisher_z"):
        out[col] = out[col].astype(float).round(6)
    return out


def comparison_summary(by_city: pd.DataFrame,
                       pooled: pd.DataFrame) -> pd.DataFrame:
    """Per lag: mean per-city r for each metric, and how many cities prefer upwind."""
    rows = []
    for k in range(MAX_LAG + 1):
        cell = by_city[by_city["lag_days"] == k]
        total = cell[cell["fire_metric"] == "total"].set_index("City")["r"]
        upwind = cell[cell["fire_metric"] == "upwind"].set_index("City")["r"]
        rows.append({
            "lag_days": k,
            "mean_r_total": round(float(total.mean()), 6),
            "mean_r_upwind": round(float(upwind.mean()), 6),
            "mean_r_difference_upwind_minus_total": round(
                float((upwind - total).mean()), 6),
            "cities_upwind_stronger": int((upwind > total).sum()),
            "cities_total_stronger": int((total > upwind).sum()),
            "cities_tied": int((total == upwind).sum()),
            "pooled_r_total": float(
                pooled[(pooled["fire_metric"] == "total")
                       & (pooled["lag_days"] == k)]["r_pooled_demeaned"].iloc[0]),
            "pooled_r_upwind": float(
                pooled[(pooled["fire_metric"] == "upwind")
                       & (pooled["lag_days"] == k)]["r_pooled_demeaned"].iloc[0]),
        })
    return pd.DataFrame(rows)


def make_correlation_figures(by_city: pd.DataFrame, pooled: pd.DataFrame,
                             suffix: str = "") -> list[dict]:
    saved = []
    fig_dir = config.FIGURES_DIR

    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.2), sharey=True)
    for ax, label, title in zip(
        axes, ("total", "upwind"),
        ["Total fires within 300 km", "Upwind fires within 300 km"],
    ):
        sub_metric = by_city[by_city["fire_metric"] == label]
        for city in config.CITIES:
            sub = sub_metric[sub_metric["City"] == city]
            ax.plot(sub["lag_days"], sub["r"], marker="o", ms=3.5, lw=1.4,
                    color=CITY_COLORS[city], label=city)
        ax.axhline(0.0, color="black", lw=0.8)
        ax.set_title(title)
        ax.set_xlabel("fire lead lag k (days); k = 0 is the same day")
        ax.set_xticks(range(MAX_LAG + 1))
        ax.grid(alpha=0.3)
    axes[0].set_ylabel("Pearson r with PM2.5 on day t")
    axes[0].legend(fontsize=8, frameon=False)
    fig.suptitle("PM2.5(t) vs fires(t-k), pairwise-complete days per city")
    fig.tight_layout()
    saved.append(s4.save_figure(
        fig, fig_dir / f"stage4_lag_curves_by_city{suffix}.png"))
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(7.5, 4.2))
    styles = {"total": ("#333333", "s"), "upwind": ("#b2182b", "o")}
    for label, (color, marker) in styles.items():
        sub = pooled[pooled["fire_metric"] == label]
        ax.plot(sub["lag_days"], sub["r_pooled_demeaned"], marker=marker,
                lw=1.6, color=color, label=f"{label} fires")
    ax.axhline(0.0, color="black", lw=0.8)
    ax.set_xlabel("fire lead lag k (days); k = 0 is the same day")
    ax.set_ylabel("pooled r (within-city demeaned)")
    ax.set_xticks(range(MAX_LAG + 1))
    ax.grid(alpha=0.3)
    ax.legend(fontsize=9, frameon=False)
    ns = pooled.groupby("lag_days")["n"].first()
    ax.set_title(f"Pooled within-city demeaned r (n {ns.min():,}-{ns.max():,})")
    fig.tight_layout()
    saved.append(s4.save_figure(
        fig, fig_dir / f"stage4_lag_curves_pooled{suffix}.png"))
    plt.close(fig)
    return saved


def correlation(build_suffix: str = "") -> int:
    spark = etl_common.get_spark("airtrace-stage4-correlation")
    pdf = s4.daily_pandas(spark)
    spark.stop()

    pdf = s4.add_fire_lags(pdf, MAX_LAG)
    mismatch = stored_lag_mismatches(pdf)
    bad = {k: v for k, v in mismatch.items() if v}
    if bad:
        raise SystemExit(f"computed lags disagree with Stage 3 columns: {bad}")
    print(f"feature rows: {len(pdf):,} | grid: one row per calendar day per "
          f"city (6 cities x 2,192 days)")
    print(f"lag replay vs Stage 3 `_lag1..3` columns: 0 mismatches in "
          f"{len(mismatch)} columns")

    by_city = correlation_by_city(pdf)
    pooled = pooled_demeaned(pdf)
    summary = comparison_summary(by_city, pooled)

    outputs = [
        s4.write_csv(by_city, config.RESULTS_DIR / f"correlation_by_city{build_suffix}.csv"),
        s4.write_csv(pooled, config.RESULTS_DIR / f"correlation_pooled{build_suffix}.csv"),
        s4.write_csv(summary, config.RESULTS_DIR / f"correlation_summary{build_suffix}.csv"),
    ]
    figures = make_correlation_figures(by_city, pooled, suffix=build_suffix)

    # --- printed evidence: a worked alignment sample and the full tables ---
    sample = pdf[(pdf["City"] == "Delhi")
                 & (pdf["Date"].between("2019-11-01", "2019-11-05"))]
    print("\nalignment sample, Delhi 2019-11-01..05 (PM2.5 on day t against "
          "fires on day t-k):")
    print(sample[["Date", "pm25_ugm3", "total_lag0", "total_lag1",
                  "total_lag2", "upwind_lag0", "upwind_lag1"]]
          .to_string(index=False))

    print("\nper-city Pearson r (n in parentheses):")
    for city in config.CITIES:
        cell = by_city[by_city["City"] == city]
        parts = []
        for label in ("total", "upwind"):
            series = cell[cell["fire_metric"] == label]
            best = series.loc[series["r"].idxmax()]
            parts.append(f"{label} peak r={best['r']:+.3f} at lag "
                         f"{int(best['lag_days'])} (n={int(best['n']):,})")
        print(f"  {city:<11}" + " | ".join(parts))

    print("\npooled within-city demeaned r (secondary):")
    print(pooled[["fire_metric", "lag_days", "n", "n_cities",
                  "r_pooled_demeaned", "r_ci_low", "r_ci_high"]]
          .to_string(index=False))

    print("\nupwind vs total per lag (per-city mean r):")
    print(summary[["lag_days", "mean_r_total", "mean_r_upwind",
                   "cities_upwind_stronger", "cities_total_stronger",
                   "pooled_r_total", "pooled_r_upwind"]]
          .to_string(index=False))

    lag0 = summary[summary["lag_days"] == 0].iloc[0]
    print(f"\nlag 0 mean r: total {lag0['mean_r_total']:+.3f}, upwind "
          f"{lag0['mean_r_upwind']:+.3f}; upwind stronger in "
          f"{int(lag0['cities_upwind_stronger'])}/6 cities")

    payload = {
        "command": "python -B src/analysis.py --checkpoint correlation",
        "variant": "all_types",
        "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "input": {
            "table": str(config.PROCESSED_FEATURES / "city_daily_features_all_types"),
            "rows": int(len(pdf)),
            "pm25_days": int(pdf["pm25_ugm3"].notna().sum()),
        },
        "method": {
            "lag_direction": "lag k pairs PM2.5 on date t with the fire count "
                             "on date t-k (fires precede PM2.5; future fires "
                             "are never used)",
            "completeness": "pairwise complete observations per cell; PM2.5 "
                            "missing values are never filled or imputed",
            "fisher_z": "95% CI and p from atanh(r)*sqrt(n-3); approximate, "
                        "assumes independent observations, so anticonservative "
                        "for autocorrelated daily series",
            "pooled": "primary per-city r; secondary pooled r after "
                      "subtracting each city's mean on the same rows "
                      "(within-city demeaned, equal weight per city-day)",
            "causal_status": "descriptive association only; no causal claim",
        },
        "per_city": by_city.to_dict(orient="records"),
        "pooled": pooled.to_dict(orient="records"),
        "comparison": summary.to_dict(orient="records"),
        "outputs": outputs,
        "figures": figures,
    }
    section = ("stage4_correlation" if not build_suffix
               else "stage4_correlation_verify")
    etl_common.update_metrics(section, payload, stage="stage4_analysis")

    print("\nwrote:")
    for item in outputs + figures:
        print(f"  {item['path']}  ({item.get('rows', '')}"
              f"{' rows, ' if 'rows' in item else ''}{item['bytes']:,} bytes)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", required=True,
                        choices=["descriptive", "correlation"])
    parser.add_argument(
        "--suffix", default="",
        help="append to every output name (used by verification runs so they "
             "never touch the real results)",
    )
    args = parser.parse_args()
    if args.suffix and args.suffix[0] not in "-_":
        raise SystemExit("--suffix must start with '-' or '_'")
    if args.checkpoint == "descriptive":
        return descriptive(args.suffix)
    return correlation(args.suffix)


if __name__ == "__main__":
    raise SystemExit(main())
