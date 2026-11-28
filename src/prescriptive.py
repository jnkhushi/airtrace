"""Stage 4 Checkpoint 5 - prescriptive priority analysis (observational).

This checkpoint turns the measured Stage 4 evidence into transparent,
reproducible priority rules. It does not estimate the effect of any
intervention and makes no causal claim: every number is an observed
measurement or a deterministic indicator computed from one.

Unit. City x calendar month, built exactly as in Checkpoint 4 from the
read-only Stage 3 table `city_daily_features_all_types` (13,152 city-days).
A month enters when PM2.5 was observed on at least 20 of its days; the
monthly PM2.5 mean uses the observed days only. Missing PM2.5 is never
treated as zero and nothing is interpolated. Fire and weather aggregates use
every day of the month because those archives are complete.

Thresholds. Three "high" flags are defined on the analysed city-months, each
at the 75th percentile of its own observed distribution (numpy linear
quantile): monthly PM2.5, monthly mean total fires and monthly mean upwind
fires. The 75th percentile is the smallest round upper-quartile cut and gives
a workable number of months per city; P90 and the pooled median are computed
as sensitivity and secondary thresholds. The only non-derived threshold is
the CPCB 24-hour PM2.5 standard (60 ug/m3, config), used to count exceedance
days; it is external to the dataset.

Scores. Percentile positions within the 259 analysed months (pandas average
rank / n). combined_score = mean of the PM2.5 and total-fire percentiles;
combined_score_upwind uses the upwind-fire percentile. Total and upwind fires
are kept as separate indicators throughout; nothing assumes upwind is better.

Periods. A high-risk period is a run of at least two consecutive analysed
months flagged high-PM. Months excluded by the coverage rule break a run,
so a period never bridges a gap in the PM2.5 record.

Recommendations. Rule-based rows (R1-R6) whose evidence columns repeat the
measured values of the source table. Actions are limited to monitoring and
planning steps; no expected pollution reduction is stated.

Sensitivity. P90 thresholds, 5th/95th percentile winsorising, a 10-day
coverage rule, Chandigarh removed, and the total-versus-upwind comparison,
each reported as a rank correlation and a set overlap against the primary
result.

Clustering-like similarity and these priorities describe the measured data.
They are not causal and not experimentally validated.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

from src import config, etl_common, stage4_common as s4

CITY_ORDER = list(config.CITIES)
MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
CITY_MARKERS = {"Delhi": "o", "Gurugram": "s", "Amritsar": "^",
                "Chandigarh": "D", "Jaipur": "v", "Lucknow": "P"}
CLASS_COLORS = {
    "combined_both": "#7f0000",
    "combined_total": "#b2182b",
    "combined_upwind": "#d6604d",
    "pollution_only": "#2166ac",
    "fire_only": "#e08214",
    "none": "#d9d9d9",
}

MIN_PM25_DAYS = 20
SENS_COVERAGE_DAYS = 10
QUANTILE = 0.75
QUANTILE_SENSITIVITY = 0.90
PM25_STANDARD = config.PM25_STANDARD_24H_UGM3   # external CPCB 24-h standard
MIN_PERIOD_MONTHS = 2
OUTPUT_NAMES = (
    "prescriptive_city_priority.csv",
    "prescriptive_month_priority.csv",
    "prescriptive_high_risk_periods.csv",
    "prescriptive_recommendations.csv",
    "prescriptive_summary.json",
)
REQUIRED_REC_RULES = ("R1", "R2", "R3", "R4", "R5", "R6")


def month_table(pdf: pd.DataFrame) -> pd.DataFrame:
    """One row per city-month; PM2.5 and exceedance from observed days."""
    work = pdf.assign(
        month_start=pdf["Date"].dt.to_period("M").dt.to_timestamp(),
        exceed_day=(pdf["pm25_ugm3"] > PM25_STANDARD).where(
            pdf["pm25_ugm3"].notna()),
    )
    agg = work.groupby(["City", "month_start"], as_index=False).agg(
        days_in_month=("Date", "size"),
        pm25_days=("pm25_ugm3", "count"),
        pm25_mean_ugm3=("pm25_ugm3", "mean"),
        exceed_days=("exceed_day", "sum"),
        fires_total_mean_per_day=("fires_total_300km", "mean"),
        fires_upwind_mean_per_day=("fires_upwind_300km", "mean"),
        temperature_mean_c=("temperature_mean_c", "mean"),
        rh_mean_pct=("rh_mean_pct", "mean"),
        wind_speed_mean_kmh=("wind_speed_mean_kmh", "mean"),
        precip_sum_mm=("precip_sum_mm", "sum"),
    )
    agg["exceed_days"] = agg["exceed_days"].fillna(0).astype(int)
    agg["year"] = agg["month_start"].dt.year.astype(int)
    agg["month"] = agg["month_start"].dt.month.astype(int)
    agg["ordinal"] = agg["year"] * 12 + agg["month"]
    agg["key"] = agg["City"] + "|" + agg["month_start"].dt.strftime("%Y-%m")
    return agg.sort_values(["City", "month_start"], ignore_index=True)


def split_coverage(agg: pd.DataFrame):
    analysed = agg[agg["pm25_days"] >= MIN_PM25_DAYS].copy()
    excluded = agg[agg["pm25_days"] < MIN_PM25_DAYS].copy()
    excluded["reason"] = np.where(excluded["pm25_days"] == 0,
                                  "no_pm25_observations", "below_min_pm25_days")
    return analysed.reset_index(drop=True), excluded.reset_index(drop=True)


def thresholds(frame: pd.DataFrame, q: float = QUANTILE) -> dict:
    cols = ("pm25_mean_ugm3", "fires_total_mean_per_day",
            "fires_upwind_mean_per_day")
    out = {name: float(np.quantile(frame[name].to_numpy(float), q))
           for name in cols}
    out["quantile"] = q
    return out


def flag_months(frame: pd.DataFrame, thr: dict) -> pd.DataFrame:
    out = frame.copy()
    out["high_pm"] = out["pm25_mean_ugm3"] >= thr["pm25_mean_ugm3"]
    out["high_fire_total"] = (
        out["fires_total_mean_per_day"] >= thr["fires_total_mean_per_day"])
    out["high_fire_upwind"] = (
        out["fires_upwind_mean_per_day"] >= thr["fires_upwind_mean_per_day"])
    return out


def priority_class(row) -> str:
    if row.high_pm and row.high_fire_total and row.high_fire_upwind:
        return "combined_both"
    if row.high_pm and row.high_fire_total:
        return "combined_total"
    if row.high_pm and row.high_fire_upwind:
        return "combined_upwind"
    if row.high_pm:
        return "pollution_only"
    if row.high_fire_total or row.high_fire_upwind:
        return "fire_only"
    return "none"


def rescale(values: pd.Series, low: float, high: float) -> pd.Series:
    """Linear 0-100 position between two data-derived anchors, clipped."""
    if high <= low:
        return pd.Series(0.0, index=values.index)
    return ((values - low) / (high - low) * 100.0).clip(0.0, 100.0).round(4)


def month_anchors(frame: pd.DataFrame) -> dict:
    """P5/P95 anchors of each indicator over the analysed city-months."""
    return {name: (float(frame[name].quantile(0.05)),
                   float(frame[name].quantile(0.95)))
            for name in ("pm25_mean_ugm3", "fires_total_mean_per_day",
                         "fires_upwind_mean_per_day")}


def add_scores(frame: pd.DataFrame) -> pd.DataFrame:
    out = frame.copy()
    anchors = month_anchors(out)
    out["pm25_score"] = rescale(out["pm25_mean_ugm3"],
                                *anchors["pm25_mean_ugm3"])
    out["fire_total_score"] = rescale(out["fires_total_mean_per_day"],
                                      *anchors["fires_total_mean_per_day"])
    out["fire_upwind_score"] = rescale(out["fires_upwind_mean_per_day"],
                                       *anchors["fires_upwind_mean_per_day"])
    out["combined_score"] = (
        (out["pm25_score"] + out["fire_total_score"]) / 2).round(4)
    out["combined_score_upwind"] = (
        (out["pm25_score"] + out["fire_upwind_score"]) / 2).round(4)
    out["priority_class"] = out.apply(priority_class, axis=1)
    out = out.sort_values(["combined_score", "City", "month_start"],
                          ascending=[False, True, True], ignore_index=True)
    out["priority_rank"] = range(1, len(out) + 1)
    return out


def weighted_mean(values, weights) -> float:
    values = np.asarray(values, dtype=float)
    weights = np.asarray(weights, dtype=float)
    return float((values * weights).sum() / weights.sum())


def city_priority(frame: pd.DataFrame, daily: pd.DataFrame,
                  excluded: pd.DataFrame) -> pd.DataFrame:
    counts = excluded.groupby("City").size().to_dict()
    rows = []
    for city in CITY_ORDER:
        sub = frame[frame["City"] == city]
        day = daily[daily["City"] == city]
        rows.append({
            "City": city,
            "analysed_months": int(len(sub)),
            "pm25_days": int(sub["pm25_days"].sum()),
            "pm25_mean_ugm3": round(weighted_mean(
                sub["pm25_mean_ugm3"], sub["pm25_days"]), 4),
            "exceed_days": int(sub["exceed_days"].sum()),
            "exceed_share_pct": round(
                100.0 * sub["exceed_days"].sum() / sub["pm25_days"].sum(), 4),
            "fire_total_mean_analysed": round(weighted_mean(
                sub["fires_total_mean_per_day"], sub["days_in_month"]), 4),
            "fire_upwind_mean_analysed": round(weighted_mean(
                sub["fires_upwind_mean_per_day"], sub["days_in_month"]), 4),
            "fire_total_mean_all_days": round(
                float(day["fires_total_300km"].mean()), 4),
            "fire_upwind_mean_all_days": round(
                float(day["fires_upwind_300km"].mean()), 4),
            "n_high_pm_months": int(sub["high_pm"].sum()),
            "n_high_fire_total_months": int(sub["high_fire_total"].sum()),
            "n_high_fire_upwind_months": int(sub["high_fire_upwind"].sum()),
            "n_combined_months": int(
                (sub["high_pm"] & (sub["high_fire_total"]
                                   | sub["high_fire_upwind"])).sum()),
            "excluded_months": int(counts.get(city, 0)),
        })
    out = pd.DataFrame(rows)
    # City scores rescale each aggregate across the six observed cities
    # (min-max position); months use P5/P95 anchors, so city scores are
    # compressed versions of the same 0-100 idea and remain ordered.
    for name, col in (("pm25_score", "pm25_mean_ugm3"),
                      ("fire_total_score", "fire_total_mean_analysed"),
                      ("fire_upwind_score", "fire_upwind_mean_analysed")):
        out[name] = rescale(out[col], out[col].min(), out[col].max())
    out["combined_score"] = (
        (out["pm25_score"] + out["fire_total_score"]) / 2).round(4)
    out["combined_score_upwind"] = (
        (out["pm25_score"] + out["fire_upwind_score"]) / 2).round(4)
    out["pollution_rank"] = out["pm25_mean_ugm3"].rank(
        ascending=False, method="average").astype(int)
    out["fire_total_rank"] = out["fire_total_mean_analysed"].rank(
        ascending=False, method="average").astype(int)
    out["fire_upwind_rank"] = out["fire_upwind_mean_analysed"].rank(
        ascending=False, method="average").astype(int)
    out = out.sort_values(["combined_score", "City"],
                          ascending=[False, True], ignore_index=True)
    out["combined_rank"] = range(1, len(out) + 1)
    return out


def high_risk_periods(frame: pd.DataFrame, thr: dict) -> pd.DataFrame:
    rows = []
    for city in CITY_ORDER:
        sub = frame[frame["City"] == city].sort_values("ordinal")
        run: list[int] = []

        def flush():
            if len(run) < MIN_PERIOD_MONTHS:
                return
            part = frame[(frame["City"] == city)
                         & frame["ordinal"].isin(run)].sort_values("ordinal")
            rows.append({
                "City": city,
                "period_start": part["month_start"].min().strftime("%Y-%m"),
                "period_end": part["month_start"].max().strftime("%Y-%m"),
                "n_months": int(len(part)),
                "pm25_mean_ugm3": round(weighted_mean(
                    part["pm25_mean_ugm3"], part["pm25_days"]), 4),
                "exceed_days": int(part["exceed_days"].sum()),
                "exceed_share_pct": round(
                    100.0 * part["exceed_days"].sum() / part["pm25_days"].sum(), 4),
                "fire_total_mean": round(weighted_mean(
                    part["fires_total_mean_per_day"], part["days_in_month"]), 4),
                "fire_upwind_mean": round(weighted_mean(
                    part["fires_upwind_mean_per_day"], part["days_in_month"]), 4),
                "max_month_pm25": round(float(part["pm25_mean_ugm3"].max()), 4),
                "n_high_fire_total_months": int(part["high_fire_total"].sum()),
                "n_high_fire_upwind_months": int(part["high_fire_upwind"].sum()),
                "threshold_pm25": round(thr["pm25_mean_ugm3"], 4),
            })

        previous = None
        for row in sub.itertuples():
            if not row.high_pm:
                flush()
                run = []
                previous = row.ordinal
                continue
            if previous is not None and row.ordinal != previous + 1:
                flush()
                run = []
            run.append(int(row.ordinal))
            previous = row.ordinal
        flush()

    out = pd.DataFrame(rows)
    if out.empty:
        return out
    out = out.sort_values(["pm25_mean_ugm3", "City"],
                          ascending=[False, True], ignore_index=True)
    out.insert(0, "period_rank", range(1, len(out) + 1))
    return out


def year_summary(frame: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for year, sub in frame.groupby("year"):
        rows.append({
            "year": int(year),
            "analysed_months": int(len(sub)),
            "pm25_mean_ugm3": round(weighted_mean(
                sub["pm25_mean_ugm3"], sub["pm25_days"]), 4),
            "pm25_days": int(sub["pm25_days"].sum()),
            "exceed_days": int(sub["exceed_days"].sum()),
            "exceed_share_pct": round(
                100.0 * sub["exceed_days"].sum() / sub["pm25_days"].sum(), 4),
            "n_high_pm_months": int(sub["high_pm"].sum()),
            "share_high_pm_of_year": round(
                100.0 * sub["high_pm"].sum() / len(sub), 4),
            "share_of_all_high_pm": round(
                100.0 * sub["high_pm"].sum() / frame["high_pm"].sum(), 4),
        })
    return pd.DataFrame(rows)


def spearman(a, b) -> float:
    ra = pd.Series(np.asarray(a, float)).rank(method="average")
    rb = pd.Series(np.asarray(b, float)).rank(method="average")
    if len(ra) < 3 or ra.std() == 0 or rb.std() == 0:
        return float("nan")
    return float(np.corrcoef(ra, rb)[0, 1])


def jaccard(set_a: set, set_b: set) -> float:
    union = set_a | set_b
    return 1.0 if not union else len(set_a & set_b) / len(union)


def rank_stability(frame: pd.DataFrame, city_table: pd.DataFrame) -> pd.DataFrame:
    overall = city_table.set_index("City")["pm25_mean_ugm3"]
    rows = []
    for year, sub in frame.groupby("year"):
        annual = sub.groupby("City").apply(
            lambda d: weighted_mean(d["pm25_mean_ugm3"], d["pm25_days"]),
            include_groups=False)
        annual = annual[sub.groupby("City")["pm25_days"].sum() >= 25]
        if len(annual) < 3:
            continue
        rows.append({
            "year": int(year),
            "cities_ranked": int(len(annual)),
            "top_city": annual.idxmax(),
            "spearman_vs_overall": round(
                spearman(annual.loc[overall.index.intersection(annual.index)],
                         overall.loc[overall.index.intersection(annual.index)]), 4),
            "annual_means": {c: round(float(v), 2) for c, v in annual.items()},
        })
    return pd.DataFrame(rows)


def sensitivity(frame: pd.DataFrame, daily: pd.DataFrame,
                city_table: pd.DataFrame) -> dict:
    result = {}
    base_high = set(frame.loc[frame["high_pm"], "key"])
    base_total = set(frame.loc[frame["high_fire_total"], "key"])
    base_upwind = set(frame.loc[frame["high_fire_upwind"], "key"])

    thr90 = thresholds(frame, QUANTILE_SENSITIVITY)
    flagged90 = flag_months(frame, thr90)
    high90 = set(flagged90.loc[flagged90["high_pm"], "key"])
    periods90 = high_risk_periods(flagged90, thr90)
    share75 = (city_table.set_index("City")["n_high_pm_months"]
               / city_table.set_index("City")["analysed_months"])
    counts90 = flagged90.groupby("City")["high_pm"].sum()
    sizes90 = flagged90.groupby("City").size()
    share90 = (counts90 / sizes90).reindex(share75.index)
    result["p90_thresholds"] = {
        **{k: round(v, 4) for k, v in thr90.items() if k != "quantile"},
        "n_high_pm_months": len(high90),
        "jaccard_high_pm_vs_p75": round(jaccard(base_high, high90), 4),
        "n_periods": int(len(periods90)),
        "city_high_share_spearman": round(spearman(share75, share90), 4),
    }

    wins = frame.copy()
    for col in ("pm25_mean_ugm3", "fires_total_mean_per_day",
                "fires_upwind_mean_per_day"):
        low, high = wins[col].quantile([0.05, 0.95])
        wins[col] = wins[col].clip(low, high)
    wins_city = wins.groupby("City")[["pm25_mean_ugm3",
                                      "fires_total_mean_per_day"]].mean()
    wins_score = (
        (rescale(wins_city["pm25_mean_ugm3"],
                 wins_city["pm25_mean_ugm3"].min(),
                 wins_city["pm25_mean_ugm3"].max())
         + rescale(wins_city["fires_total_mean_per_day"],
                   wins_city["fires_total_mean_per_day"].min(),
                   wins_city["fires_total_mean_per_day"].max())) / 2)
    result["winsorize_p5_p95"] = {
        "city_rank_spearman": round(spearman(
            city_table.set_index("City")["combined_score"],
            wins_score.reindex(city_table["City"])), 4),
        "note": "city score from equal-month means of clipped values",
    }

    loose_agg = month_table(daily)
    loose = loose_agg[loose_agg["pm25_days"] >= SENS_COVERAGE_DAYS]
    thr10 = thresholds(loose)
    loose_flagged = flag_months(loose, thr10)
    high10 = set(loose_flagged.loc[loose_flagged["high_pm"], "key"])
    result["coverage_10_days"] = {
        "n_months": int(len(loose)),
        "n_high_pm_months": len(high10),
        "jaccard_high_pm_vs_primary": round(jaccard(base_high, high10), 4),
        "agreement_on_primary_months": round(
            len(base_high & high10) / len(base_high), 4),
        "n_periods": int(len(high_risk_periods(loose_flagged, thr10))),
    }

    five = city_table[city_table["City"] != "Chandigarh"].copy()
    five["score_recomputed"] = (
        (rescale(five["pm25_mean_ugm3"], five["pm25_mean_ugm3"].min(),
                 five["pm25_mean_ugm3"].max())
         + rescale(five["fire_total_mean_analysed"],
                   five["fire_total_mean_analysed"].min(),
                   five["fire_total_mean_analysed"].max())) / 2)
    primary_five = city_table.set_index("City")["combined_score"].loc[
        five["City"]]
    result["exclude_chandigarh"] = {
        "city_rank_spearman": round(spearman(
            five["score_recomputed"], primary_five), 4),
        "top_city_unchanged": bool(
            five.sort_values("score_recomputed").iloc[-1]["City"]
            == city_table.sort_values("combined_score").iloc[-1]["City"]),
    }

    result["total_vs_upwind"] = {
        "month_score_spearman": round(spearman(
            frame["fire_total_score"], frame["fire_upwind_score"]), 4),
        "high_fire_set_jaccard": round(jaccard(base_total, base_upwind), 4),
        "months_total_only": len(base_total - base_upwind),
        "months_upwind_only": len(base_upwind - base_total),
        "months_both": len(base_total & base_upwind),
        "city_fire_rank_spearman": round(spearman(
            city_table["fire_total_mean_analysed"],
            city_table["fire_upwind_mean_analysed"]), 4),
        "note": "no assumption that upwind fires are the stronger indicator",
    }
    return result


def wilson_ci(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def contingency(flagged: pd.Series, pm: pd.Series) -> dict:
    a = int((flagged & pm).sum())
    b = int((flagged & ~pm).sum())
    c = int((~flagged & pm).sum())
    d = int((~flagged & ~pm).sum())
    lo_f, hi_f = wilson_ci(a, a + b)
    lo_n, hi_n = wilson_ci(c, c + d)
    return {
        "high_flag_and_high_pm": a,
        "high_flag_low_pm": b,
        "low_flag_high_pm": c,
        "low_flag_low_pm": d,
        "pm_share_pct_when_high": round(100.0 * a / (a + b), 4) if a + b else None,
        "pm_share_ci95_when_high": [round(100 * lo_f, 2), round(100 * hi_f, 2)],
        "pm_share_pct_when_low": round(100.0 * c / (c + d), 4) if c + d else None,
        "pm_share_ci95_when_low": [round(100 * lo_n, 2), round(100 * hi_n, 2)],
    }


def weather_profiles(frame: pd.DataFrame) -> list[dict]:
    """Equal-count quarters of city-months by each weather variable."""
    rows = []
    for col in ("temperature_mean_c", "rh_mean_pct", "wind_speed_mean_kmh",
                "precip_sum_mm"):
        values = frame[col].to_numpy(float)
        order = np.argsort(values, kind="stable")
        for quarter, idx in enumerate(np.array_split(order, 4), start=1):
            part = frame.iloc[idx]
            rows.append({
                "variable": col,
                "quarter": quarter,
                "n_months": int(len(part)),
                "value_min": round(float(values[idx].min()), 4),
                "value_max": round(float(values[idx].max()), 4),
                "pm25_mean_ugm3": round(weighted_mean(
                    part["pm25_mean_ugm3"], part["pm25_days"]), 4),
                "high_pm_share_pct": round(
                    100.0 * float(part["high_pm"].mean()), 4),
                "fire_total_mean": round(weighted_mean(
                    part["fires_total_mean_per_day"], part["days_in_month"]), 4),
                "fire_upwind_mean": round(weighted_mean(
                    part["fires_upwind_mean_per_day"], part["days_in_month"]), 4),
            })
    return rows


def peak_months(frame: pd.DataFrame) -> list[int]:
    """Calendar months whose pooled mean PM2.5 is at or above the pooled mean."""
    by_month = frame.groupby("month").apply(
        lambda d: weighted_mean(d["pm25_mean_ugm3"], d["pm25_days"]),
        include_groups=False)
    overall = weighted_mean(frame["pm25_mean_ugm3"], frame["pm25_days"])
    return sorted(int(m) for m, v in by_month.items() if v >= overall)


def recommendations(frame: pd.DataFrame, city_table: pd.DataFrame,
                    periods: pd.DataFrame, thr: dict,
                    peak: list[int]) -> pd.DataFrame:
    rows = []
    median_share = float(np.median(city_table["exceed_share_pct"]))
    note_common = ("observational priority; no intervention effect is "
                   "estimated")

    def add(rule: str, action: str, **kwargs):
        rows.append({
            "rec_id": f"{rule}-{sum(r['rule_id'] == rule for r in rows) + 1:02d}",
            "rule_id": rule, "action": action, **kwargs})

    for row in city_table.itertuples():
        if row.exceed_share_pct >= median_share:
            add("R1",
                f"Maintain continuous PM2.5 monitoring and public advisories "
                f"for {row.City}: measured exceedance share "
                f"{row.exceed_share_pct:.1f}% of PM2.5 days.",
                City=row.City, period_start="", period_end="",
                n_months=int(row.analysed_months),
                pm25_mean=float(row.pm25_mean_ugm3),
                exceed_days=int(row.exceed_days),
                exceed_share_pct=float(row.exceed_share_pct),
                fire_total_mean=float(row.fire_total_mean_analysed),
                fire_upwind_mean=float(row.fire_upwind_mean_analysed),
                threshold_pm25=round(thr["pm25_mean_ugm3"], 4),
                threshold_fire_total=round(
                    thr["fires_total_mean_per_day"], 4),
                threshold_fire_upwind=round(
                    thr["fires_upwind_mean_per_day"], 4),
                source="prescriptive_city_priority.csv",
                note=f"median city exceedance share {median_share:.2f}%; "
                     + note_common)
        if row.fire_total_mean_analysed >= thr["fires_total_mean_per_day"]:
            add("R2",
                f"Prepare fire-season monitoring and preventive outreach for "
                f"{row.City}: mean {row.fire_total_mean_analysed:.1f} total "
                f"detections/day in analysed months.",
                City=row.City, period_start="", period_end="",
                n_months=int(row.analysed_months),
                pm25_mean=float(row.pm25_mean_ugm3),
                exceed_days=int(row.exceed_days),
                exceed_share_pct=float(row.exceed_share_pct),
                fire_total_mean=float(row.fire_total_mean_analysed),
                fire_upwind_mean=float(row.fire_upwind_mean_analysed),
                threshold_pm25=round(thr["pm25_mean_ugm3"], 4),
                threshold_fire_total=round(
                    thr["fires_total_mean_per_day"], 4),
                threshold_fire_upwind=round(
                    thr["fires_upwind_mean_per_day"], 4),
                source="prescriptive_city_priority.csv",
                note="fire threshold is the city-month P75; " + note_common)

    leader = city_table.sort_values("combined_score", ascending=False).iloc[0]
    add("R3",
        f"Treat {leader['City']} as the lead priority city for joint "
        f"fire-pollution monitoring (combined score "
        f"{leader['combined_score']:.1f}, rank 1 of {len(city_table)}).",
        City=leader["City"], period_start="", period_end="",
        n_months=int(leader["analysed_months"]),
        pm25_mean=float(leader["pm25_mean_ugm3"]),
        exceed_days=int(leader["exceed_days"]),
        exceed_share_pct=float(leader["exceed_share_pct"]),
        fire_total_mean=float(leader["fire_total_mean_analysed"]),
        fire_upwind_mean=float(leader["fire_upwind_mean_analysed"]),
        threshold_pm25=round(thr["pm25_mean_ugm3"], 4),
        threshold_fire_total=round(thr["fires_total_mean_per_day"], 4),
        threshold_fire_upwind=round(thr["fires_upwind_mean_per_day"], 4),
        source="prescriptive_city_priority.csv",
        note="score = mean of the PM2.5 and total-fire city percentiles; "
             + note_common)

    for row in periods.itertuples():
        add("R4",
            f"Intensify PM2.5 monitoring and advisory checks in {row.City} "
            f"during {row.period_start}..{row.period_end}: "
            f"{row.n_months} consecutive high-pollution months, mean "
            f"{row.pm25_mean_ugm3:.1f} ug/m3, {row.exceed_days} exceedance "
            f"days.",
            City=row.City, period_start=row.period_start,
            period_end=row.period_end, n_months=int(row.n_months),
            pm25_mean=float(row.pm25_mean_ugm3),
            exceed_days=int(row.exceed_days),
            exceed_share_pct=float(row.exceed_share_pct),
            fire_total_mean=float(row.fire_total_mean),
            fire_upwind_mean=float(row.fire_upwind_mean),
            threshold_pm25=round(thr["pm25_mean_ugm3"], 4),
            threshold_fire_total=round(thr["fires_total_mean_per_day"], 4),
            threshold_fire_upwind=round(thr["fires_upwind_mean_per_day"], 4),
            source=f"prescriptive_high_risk_periods.csv rank {row.period_rank}",
            note=note_common)
        if row.fire_upwind_mean >= thr["fires_upwind_mean_per_day"]:
            add("R5",
                f"Track upwind fire detections as a monitoring indicator in "
                f"{row.City} during {row.period_start}..{row.period_end} "
                f"(upwind mean {row.fire_upwind_mean:.1f}/day).",
                City=row.City, period_start=row.period_start,
                period_end=row.period_end, n_months=int(row.n_months),
                pm25_mean=float(row.pm25_mean_ugm3),
                exceed_days=int(row.exceed_days),
                exceed_share_pct=float(row.exceed_share_pct),
                fire_total_mean=float(row.fire_total_mean),
                fire_upwind_mean=float(row.fire_upwind_mean),
                threshold_pm25=round(thr["pm25_mean_ugm3"], 4),
                threshold_fire_total=round(
                    thr["fires_total_mean_per_day"], 4),
                threshold_fire_upwind=round(
                    thr["fires_upwind_mean_per_day"], 4),
                source=f"prescriptive_high_risk_periods.csv rank {row.period_rank}",
                note="association only, not an attributed source; "
                     + note_common)

    first_peak = MONTH_NAMES[peak[0] - 1] if peak else ""
    for row in city_table.itertuples():
        if row.exceed_share_pct >= median_share:
            add("R6",
                f"Complete sensor calibration and advisory planning for "
                f"{row.City} before the data-derived peak window "
                f"({', '.join(MONTH_NAMES[m - 1] for m in peak)}).",
                City=row.City, period_start="", period_end="",
                n_months=int(row.analysed_months),
                pm25_mean=float(row.pm25_mean_ugm3),
                exceed_days=int(row.exceed_days),
                exceed_share_pct=float(row.exceed_share_pct),
                fire_total_mean=float(row.fire_total_mean_analysed),
                fire_upwind_mean=float(row.fire_upwind_mean_analysed),
                threshold_pm25=round(thr["pm25_mean_ugm3"], 4),
                threshold_fire_total=round(
                    thr["fires_total_mean_per_day"], 4),
                threshold_fire_upwind=round(
                    thr["fires_upwind_mean_per_day"], 4),
                source="prescriptive_summary.json peak_months",
                note=f"peak window starts in {first_peak}; " + note_common)
    return pd.DataFrame(rows)


def fig_city(priority: pd.DataFrame, thr: dict):
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.2))
    order = priority.sort_values("pm25_mean_ugm3", ascending=False)
    x = np.arange(len(order))
    bars = axes[0].bar(x, order["pm25_mean_ugm3"], color="#2166ac",
                       width=0.62)
    for rect, share in zip(bars, order["exceed_share_pct"]):
        axes[0].text(rect.get_x() + rect.get_width() / 2,
                     rect.get_height() + 2, f"{share:.0f}%",
                     ha="center", fontsize=7, color="0.25")
    axes[0].axhline(config.PM25_STANDARD_24H_UGM3, color="black", ls="--",
                    lw=1, label=f"CPCB 24-h standard "
                               f"({config.PM25_STANDARD_24H_UGM3:g})")
    axes[0].set_xticks(x)
    axes[0].set_xticklabels(order["City"], rotation=20, ha="right",
                            fontsize=8)
    axes[0].set_ylabel("mean PM2.5 over observed days (ug/m3)")
    axes[0].set_title("Pollution burden (labels: % of days > 60)")
    axes[0].legend(fontsize=7, frameon=False)
    axes[0].grid(alpha=0.25, axis="y")

    order2 = priority.sort_values("combined_rank")
    x = np.arange(len(order2))
    width = 0.38
    axes[1].bar(x - width / 2, order2["fire_total_mean_analysed"], width,
                color="#e08214", label="total fires")
    axes[1].bar(x + width / 2, order2["fire_upwind_mean_analysed"], width,
                color="#b2182b", label="upwind fires")
    axes[1].axhline(thr["fires_total_mean_per_day"], color="#e08214",
                    ls="--", lw=1)
    axes[1].axhline(thr["fires_upwind_mean_per_day"], color="#b2182b",
                    ls=":", lw=1)
    axes[1].set_xticks(x)
    axes[1].set_xticklabels(order2["City"], rotation=20, ha="right",
                            fontsize=8)
    axes[1].set_ylabel("mean detections/day, analysed months")
    axes[1].set_title("Fire exposure (dashed/dotted: P75 thresholds)")
    axes[1].legend(fontsize=7, frameon=False)
    axes[1].grid(alpha=0.25, axis="y")
    fig.suptitle("City priority: measured burden and fire exposure, "
                 "2015-2020 analysed months")
    fig.tight_layout()
    return fig


def fig_month_profile(frame: pd.DataFrame):
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.0))
    med = frame.groupby("month")["pm25_mean_ugm3"].median()
    q1 = frame.groupby("month")["pm25_mean_ugm3"].quantile(0.25)
    q3 = frame.groupby("month")["pm25_mean_ugm3"].quantile(0.75)
    axes[0].fill_between(med.index, q1, q3, color="#2166ac", alpha=0.2,
                         label="IQR of city-months")
    axes[0].plot(med.index, med, marker="o", ms=4, color="#2166ac",
                 label="median")
    axes[0].axhline(config.PM25_STANDARD_24H_UGM3, color="black", ls="--",
                    lw=1, label="CPCB 24-h standard")
    axes[0].set_xticks(range(1, 13))
    axes[0].set_xticklabels(MONTH_NAMES, fontsize=8)
    axes[0].set_ylabel("monthly mean PM2.5 (ug/m3)")
    axes[0].set_title("PM2.5 risk profile by calendar month")
    axes[0].legend(fontsize=7, frameon=False)
    axes[0].grid(alpha=0.25)

    axes[1].plot(med.index, frame.groupby("month")[
        "fires_total_mean_per_day"].median(), marker="o", ms=4,
        color="#e08214", label="total fires (median)")
    axes[1].plot(med.index, frame.groupby("month")[
        "fires_upwind_mean_per_day"].median(), marker="s", ms=4,
        color="#b2182b", label="upwind fires (median)")
    axes[1].set_xticks(range(1, 13))
    axes[1].set_xticklabels(MONTH_NAMES, fontsize=8)
    axes[1].set_ylabel("detections/day (log scale)")
    axes[1].set_title("Fire activity by calendar month")
    axes[1].set_yscale("log")
    axes[1].legend(fontsize=7, frameon=False)
    axes[1].grid(alpha=0.25)
    fig.suptitle("Monthly risk profile across the 259 analysed city-months")
    fig.tight_layout()
    return fig


def fig_fire_pm(frame: pd.DataFrame, thr: dict):
    fig, axes = plt.subplots(1, 2, figsize=(12, 5), sharey=True)
    panels = (("fires_total_mean_per_day", "high_fire_total",
               "total fires", thr["fires_total_mean_per_day"]),
              ("fires_upwind_mean_per_day", "high_fire_upwind",
               "upwind fires", thr["fires_upwind_mean_per_day"]))
    for ax, (col, flag, title, threshold) in zip(axes, panels):
        for city, marker in CITY_MARKERS.items():
            sub = frame[frame["City"] == city]
            for cls, colour in CLASS_COLORS.items():
                sel = sub[sub["priority_class"] == cls]
                if sel.empty:
                    continue
                ax.scatter(sel[col], sel["pm25_mean_ugm3"], s=36,
                           marker=marker, color=colour, edgecolor="white",
                           linewidth=0.5, zorder=3)
        ax.axvline(threshold, color="0.35", ls="--", lw=1)
        ax.axhline(thr["pm25_mean_ugm3"], color="0.35", ls="--", lw=1)
        ax.set_xscale("symlog", linthresh=1, linscale=0.5)
        ax.set_xlim(0, None)
        ax.set_xlabel(f"monthly mean {title} per day "
                      f"(symmetric log, ticks show 0 and 1)")
        ax.set_title(f"PM2.5 vs {title}")
        ax.grid(alpha=0.25)
    axes[0].set_ylabel("monthly mean PM2.5 (ug/m3)")
    cluster_handles = [Patch(color=c, label=k)
                       for k, c in CLASS_COLORS.items()]
    city_handles = [Line2D([], [], ls="none", marker=m, color="0.4",
                           markersize=6, label=city)
                    for city, m in CITY_MARKERS.items()]
    fig.legend(handles=cluster_handles, loc="lower center", ncol=6,
               fontsize=7, frameon=False,
               title="priority class (dashed lines: P75 thresholds)",
               title_fontsize=7, bbox_to_anchor=(0.5, -0.01))
    axes[1].legend(handles=city_handles, fontsize=6, frameon=True,
                   framealpha=0.9, loc="lower right", ncol=2)
    fig.suptitle("Fire activity versus PM2.5: measured city-months, "
                 "2015-2020", y=0.995)
    fig.tight_layout(rect=(0, 0.07, 1, 0.96))
    return fig


def fig_heatmap(frame: pd.DataFrame):
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.4))
    share = pd.DataFrame(index=CITY_ORDER, columns=range(1, 13), dtype=float)
    counts = share.copy().astype(object)
    for city in CITY_ORDER:
        for month in range(1, 13):
            sub = frame[(frame["City"] == city) & (frame["month"] == month)]
            share.loc[city, month] = (
                float(sub["high_pm"].mean()) if len(sub) else np.nan)
            counts.loc[city, month] = f"{int(sub['high_pm'].sum())}/{len(sub)}"
    matrix = share.to_numpy(float)
    im = axes[0].imshow(matrix, aspect="auto", cmap="Reds", vmin=0, vmax=1)
    axes[0].set_xticks(range(12))
    axes[0].set_xticklabels(MONTH_NAMES, fontsize=8)
    axes[0].set_yticks(range(len(CITY_ORDER)))
    axes[0].set_yticklabels(CITY_ORDER, fontsize=8)
    for i in range(matrix.shape[0]):
        for j in range(matrix.shape[1]):
            if np.isnan(matrix[i, j]):
                axes[0].text(j, i, "-", ha="center", va="center",
                             fontsize=7, color="0.5")
            else:
                axes[0].text(j, i, counts.iloc[i, j], ha="center",
                             va="center", fontsize=6.5,
                             color="white" if matrix[i, j] > 0.6 else "black")
    fig.colorbar(im, ax=axes[0], label="share of analysed months above P75")
    axes[0].set_title("High-PM months by city and calendar month "
                      "(flagged/analysed)")

    years = sorted(int(y) for y in frame["year"].unique())
    share_y = pd.DataFrame(index=CITY_ORDER, columns=years, dtype=float)
    counts_y = share_y.copy().astype(object)
    for city in CITY_ORDER:
        for year in years:
            sub = frame[(frame["City"] == city) & (frame["year"] == year)]
            share_y.loc[city, year] = (
                float(sub["high_pm"].mean()) if len(sub) else np.nan)
            counts_y.loc[city, year] = f"{int(sub['high_pm'].sum())}/{len(sub)}"
    matrix_y = share_y.to_numpy(float)
    im2 = axes[1].imshow(matrix_y, aspect="auto", cmap="Reds", vmin=0, vmax=1)
    axes[1].set_xticks(range(len(years)))
    axes[1].set_xticklabels(years, fontsize=8)
    axes[1].set_yticks(range(len(CITY_ORDER)))
    axes[1].set_yticklabels(CITY_ORDER, fontsize=8)
    for i in range(matrix_y.shape[0]):
        for j in range(matrix_y.shape[1]):
            if np.isnan(matrix_y[i, j]):
                axes[1].text(j, i, "-", ha="center", va="center",
                             fontsize=7, color="0.5")
            else:
                axes[1].text(j, i, counts_y.iloc[i, j], ha="center",
                             va="center", fontsize=6.5,
                             color="white" if matrix_y[i, j] > 0.6 else "black")
    fig.colorbar(im2, ax=axes[1], label="share of analysed months above P75")
    axes[1].set_title("High-PM months by city and year (flagged/analysed)")
    fig.suptitle("High-priority city-month map")
    fig.tight_layout()
    return fig


def records(df: pd.DataFrame) -> list[dict]:
    return json.loads(df.to_json(orient="records", date_format="iso"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    started = time.time()

    spark = etl_common.get_spark("airtrace-stage4-prescriptive")
    daily = s4.daily_pandas(spark)
    total_days = len(daily)
    total_cities = int(daily["City"].nunique())
    agg = month_table(daily)
    analysed, excluded = split_coverage(agg)
    print(f"input: {total_days:,} city-days, {total_cities} cities, "
          f"{daily['Date'].min().date()}..{daily['Date'].max().date()}")
    print(f"city-months: {len(agg)} -> {len(analysed)} analysed, "
          f"{len(excluded)} excluded")

    thr = thresholds(analysed)
    flagged = flag_months(analysed, thr)
    scored = add_scores(flagged)
    print("\nP75 thresholds (analysed city-months):")
    for name in ("pm25_mean_ugm3", "fires_total_mean_per_day",
                 "fires_upwind_mean_per_day"):
        count = {"pm25_mean_ugm3": int(scored["high_pm"].sum()),
                 "fires_total_mean_per_day": int(scored["high_fire_total"].sum()),
                 "fires_upwind_mean_per_day": int(
                     scored["high_fire_upwind"].sum())}[name]
        print(f"  {name}: {thr[name]:.4f} ({count} months)")

    priority = city_priority(scored, daily, excluded)
    print("\ncity priority:")
    print(priority[["combined_rank", "City", "pm25_mean_ugm3",
                    "exceed_share_pct", "fire_total_mean_analysed",
                    "fire_upwind_mean_analysed", "combined_score"]]
          .to_string(index=False, float_format=lambda v: f"{v:.2f}"))

    pm_flag = scored["high_pm"].astype(bool)
    conditions = {
        "high_fire_total_months": int(scored["high_fire_total"].sum()),
        "high_fire_upwind_months": int(scored["high_fire_upwind"].sum()),
        "high_pm_months": int(scored["high_pm"].sum()),
        "combined_pm_and_total": int(
            (scored["high_fire_total"].astype(bool) & pm_flag).sum()),
        "combined_pm_and_upwind": int(
            (scored["high_fire_upwind"].astype(bool) & pm_flag).sum()),
        "co_occurrence_total": contingency(
            scored["high_fire_total"].astype(bool), pm_flag),
        "co_occurrence_upwind": contingency(
            scored["high_fire_upwind"].astype(bool), pm_flag),
    }
    weather = weather_profiles(scored)
    print("\ncondition types:")
    print(f"  high total fires {conditions['high_fire_total_months']}, "
          f"high upwind fires {conditions['high_fire_upwind_months']}, "
          f"high PM2.5 {conditions['high_pm_months']}")
    for key in ("co_occurrence_total", "co_occurrence_upwind"):
        c = conditions[key]
        print(f"  {key}: P(high PM | flag) = {c['pm_share_pct_when_high']:.1f}% "
              f"vs {c['pm_share_pct_when_low']:.1f}% without")

    periods = high_risk_periods(scored, thr)
    print(f"\nhigh-risk periods (runs of >= {MIN_PERIOD_MONTHS} high-PM "
          f"months): {len(periods)}")
    if not periods.empty:
        print(periods[["period_rank", "City", "period_start", "period_end",
                       "n_months", "pm25_mean_ugm3", "exceed_days"]]
              .head(8).to_string(index=False, float_format=lambda v: f"{v:.1f}"))

    peak = peak_months(scored)
    print(f"data-derived peak window: {[MONTH_NAMES[m - 1] for m in peak]}")
    recs = recommendations(scored, priority, periods, thr, peak)
    print(f"\nrecommendations by rule: "
          f"{recs.groupby('rule_id').size().to_dict()}")

    years = year_summary(scored)
    stability = rank_stability(scored, priority)
    print("\nrank stability (Spearman vs overall):")
    print(stability[["year", "cities_ranked", "top_city",
                     "spearman_vs_overall"]].to_string(index=False))

    sens = sensitivity(scored, daily, priority)
    print("\nsensitivity:")
    print(f"  P90 high-PM months: {sens['p90_thresholds']['n_high_pm_months']} "
          f"(Jaccard vs P75 {sens['p90_thresholds']['jaccard_high_pm_vs_p75']})")
    print(f"  winsorised city rank Spearman: "
          f"{sens['winsorize_p5_p95']['city_rank_spearman']}")
    print(f"  coverage 10 days: {sens['coverage_10_days']['n_months']} months, "
          f"agreement on primary flags "
          f"{sens['coverage_10_days']['agreement_on_primary_months']}")
    print(f"  exclude Chandigarh rank Spearman: "
          f"{sens['exclude_chandigarh']['city_rank_spearman']}")
    print(f"  total vs upwind month score Spearman: "
          f"{sens['total_vs_upwind']['month_score_spearman']}, fire-set "
          f"Jaccard {sens['total_vs_upwind']['high_fire_set_jaccard']}")
    spark.stop()

    # ---- publish ---------------------------------------------------------
    # Figures first, then the summary is written exactly once so the JSON is
    # byte-stable across reruns (no runtime field inside the file).
    figures = [
        s4.save_figure(fig_city(priority, thr),
                       config.FIGURES_DIR / "stage4_prescriptive_city_priority.png"),
        s4.save_figure(fig_month_profile(scored),
                       config.FIGURES_DIR / "stage4_prescriptive_month_risk.png"),
        s4.save_figure(fig_fire_pm(scored, thr),
                       config.FIGURES_DIR / "stage4_prescriptive_fire_pm.png"),
        s4.save_figure(fig_heatmap(scored),
                       config.FIGURES_DIR / "stage4_prescriptive_heatmap.png"),
    ]
    plt.close("all")

    month_out = scored[[
        "City", "year", "month", "month_start", "pm25_days", "days_in_month",
        "pm25_mean_ugm3", "exceed_days",
        "fires_total_mean_per_day", "fires_upwind_mean_per_day",
        "temperature_mean_c", "rh_mean_pct", "wind_speed_mean_kmh",
        "precip_sum_mm", "high_pm", "high_fire_total", "high_fire_upwind",
        "priority_class", "pm25_score", "fire_total_score",
        "fire_upwind_score", "combined_score", "combined_score_upwind",
        "priority_rank"]].copy()
    month_out["month_start"] = month_out["month_start"].dt.strftime("%Y-%m-%d")
    month_out["exceed_share_pct"] = (
        100.0 * month_out["exceed_days"] / month_out["pm25_days"]).round(4)
    for col in ("pm25_mean_ugm3", "fires_total_mean_per_day",
                "fires_upwind_mean_per_day", "temperature_mean_c",
                "rh_mean_pct", "wind_speed_mean_kmh", "precip_sum_mm"):
        month_out[col] = month_out[col].astype(float).round(6)
    month_out = month_out.sort_values(["City", "month_start"],
                                      ignore_index=True)

    city_out = priority.round({
        "pm25_mean_ugm3": 4, "exceed_share_pct": 4,
        "fire_total_mean_analysed": 4, "fire_upwind_mean_analysed": 4,
        "fire_total_mean_all_days": 4, "fire_upwind_mean_all_days": 4,
        "pm25_score": 4, "fire_total_score": 4,
        "fire_upwind_score": 4, "combined_score": 4,
        "combined_score_upwind": 4})

    outputs = [
        s4.write_csv(city_out, config.RESULTS_DIR / "prescriptive_city_priority.csv"),
        s4.write_csv(month_out, config.RESULTS_DIR / "prescriptive_month_priority.csv"),
        s4.write_csv(periods, config.RESULTS_DIR / "prescriptive_high_risk_periods.csv"),
        s4.write_csv(recs, config.RESULTS_DIR / "prescriptive_recommendations.csv"),
    ]

    top = scored.sort_values("priority_rank").head(10)[[
        "priority_rank", "City", "month_start", "pm25_mean_ugm3",
        "fires_total_mean_per_day", "fires_upwind_mean_per_day",
        "priority_class", "combined_score"]].copy()
    top["month_start"] = top["month_start"].dt.strftime("%Y-%m-%d")

    summary = {
        "method": {
            "unit": "city x calendar month (>= 20 observed PM2.5 days)",
            "thresholds": "P75 of the analysed city-month distribution per "
                          "indicator (numpy linear quantile)",
            "scores": "indicator scores rescaled to 0-100 (months: linear "
                      "between P5 and P95 of the analysed months, clipped; "
                      "cities: linear between the smallest and largest "
                      "observed city value); combined = mean of PM2.5 and "
                      "total-fire scores; upwind variant uses the upwind "
                      "fire score",
            "priority_class": "combined_both > combined_total > "
                              "combined_upwind > pollution_only > fire_only "
                              "> none (fix the flags first)",
            "periods": "runs of >= 2 consecutive analysed months flagged "
                       "high-PM; excluded months break a run",
            "peak_window": "calendar months whose pooled day-weighted PM2.5 "
                           "is at or above the pooled analysed mean",
            "recommendations": "rule-based (R1-R6) monitoring and planning "
                               "steps; evidence columns repeat measured values",
            "interpretation": "observational priorities; not causal, not an "
                              "intervention effect estimate",
        },
        "input": {
            "table": "city_daily_features_all_types",
            "rows": int(total_days),
            "cities": int(total_cities),
            "city_months": int(len(agg)),
            "analysed_months": int(len(analysed)),
            "excluded_months": int(len(excluded)),
            "excluded_no_pm25": int(
                (excluded["reason"] == "no_pm25_observations").sum()),
            "excluded_below_min": int(
                (excluded["reason"] == "below_min_pm25_days").sum()),
        },
        "thresholds": {
            "pm25_p75": round(thr["pm25_mean_ugm3"], 4),
            "fire_total_p75": round(thr["fires_total_mean_per_day"], 4),
            "fire_upwind_p75": round(thr["fires_upwind_mean_per_day"], 4),
            "n_high_pm_months": int(scored["high_pm"].sum()),
            "n_high_fire_total_months": int(scored["high_fire_total"].sum()),
            "n_high_fire_upwind_months": int(scored["high_fire_upwind"].sum()),
            "pm25_standard_ugm3": PM25_STANDARD,
            "peak_months": [MONTH_NAMES[m - 1] for m in peak],
            "score_anchors": {name: [round(lo, 4), round(hi, 4)]
                              for name, (lo, hi) in
                              month_anchors(scored).items()},
            "class_counts": {str(k): int(v) for k, v in
                             scored["priority_class"].value_counts().items()},
        },
        "city_priority": records(city_out),
        "conditions": conditions,
        "weather_profiles": weather,
        "high_risk_periods": records(periods),
        "recommendations": records(recs),
        "year_summary": records(years),
        "rank_stability": records(stability),
        "sensitivity": sens,
        "top_months": records(top),
        "outputs": [{k: v for k, v in item.items()
                     if k in ("path", "rows", "bytes")} for item in outputs],
        "figures": [{k: v for k, v in item.items()
                     if k in ("path", "bytes")} for item in figures],
        "command": "python -B src/prescriptive.py",
    }
    summary_path = config.RESULTS_DIR / "prescriptive_summary.json"
    backup = s4.backup_copy(summary_path)
    if backup:
        print(f"previous file kept as {backup.name}")
    summary_path.write_text(json.dumps(summary, indent=2) + "\n",
                            encoding="utf-8")
    for item in outputs + figures:
        if item["previous_backup"]:
            print(f"previous file kept as {Path(item['previous_backup']).name}")

    runtime = round(time.time() - started, 1)
    payload = {**summary,
               "summary_file": {"path": str(summary_path),
                                "bytes": summary_path.stat().st_size},
               "runtime_seconds": runtime}
    etl_common.update_metrics("stage4_prescriptive", payload,
                              stage="stage4_analysis")
    print(f"\nmetrics: stage4_analysis.stage4_prescriptive | {runtime}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
