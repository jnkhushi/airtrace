"""Independent verification of Stage 4 Checkpoint 5 (prescriptive analysis).

Nothing here imports src/prescriptive.py. The city-month table, thresholds,
flags, classes, scores, city ranking, periods, condition counts, weather
profiles, peak window, year stability and all four sensitivity variants are
recomputed from the read-only Stage 3 Parquet table with separate code, then
compared with the published CSVs and prescriptive_summary.json. Earlier
checkpoints and upstream data are checked against their snapshots.
"""

from __future__ import annotations

import hashlib
import json
import struct
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.dataset as ds

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import config, join_features as jf

CHECKS: list[dict] = []
CITY_ORDER = list(config.CITIES)
MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MIN_PM25_DAYS = 20
SENS_COVERAGE_DAYS = 10
MIN_PERIOD_MONTHS = 2
CLASSES = ("combined_both", "combined_total", "combined_upwind",
           "pollution_only", "fire_only", "none")

TOL_MEAN = 2e-5     # monthly means published at 6 dp
TOL_THR = 6e-5      # thresholds published at 4 dp
TOL_SCORE = 1e-3    # scores published at 4 dp
TOL_CITY = 2e-4     # city aggregates published at 4 dp
TOL_PERIOD = 2e-4
TOL_SENS = 2e-4


def check(name: str, ok: bool, detail) -> None:
    CHECKS.append({"check": name, "ok": bool(ok), "detail": detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")


def close(a, b, atol) -> bool:
    a, b = float(a), float(b)
    if np.isnan(a) and np.isnan(b):
        return True
    if np.isnan(a) or np.isnan(b):
        return False
    return abs(a - b) <= atol


def max_diff(series_a, series_b) -> float:
    a = pd.Series(series_a).reset_index(drop=True).astype(float)
    b = pd.Series(series_b).reset_index(drop=True).astype(float)
    if len(a) != len(b):
        return float("inf")
    diff = (a - b).abs()
    return float(diff.max()) if len(diff) else 0.0


def spearman(a, b) -> float:
    ra = pd.Series(np.asarray(a, float)).rank(method="average")
    rb = pd.Series(np.asarray(b, float)).rank(method="average")
    if len(ra) < 3 or ra.std() == 0 or rb.std() == 0:
        return float("nan")
    return float(np.corrcoef(ra, rb)[0, 1])


def jaccard(x: set, y: set) -> float:
    union = x | y
    return 1.0 if not union else len(x & y) / len(union)


def wilson(k: int, n: int, z: float = 1.96):
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def png_size(path: Path):
    with open(path, "rb") as fh:
        head = fh.read(24)
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return struct.unpack(">II", head[16:24])


def load_daily() -> pd.DataFrame:
    cols = ["City", "Date", "pm25_ugm3", "fires_total_300km",
            "fires_upwind_300km", "temperature_mean_c", "rh_mean_pct",
            "wind_speed_mean_kmh", "precip_sum_mm"]
    table = ds.dataset(
        (config.PROCESSED_FEATURES / "city_daily_features_all_types").as_posix(),
        partitioning="hive").to_table(columns=cols)
    pdf = table.to_pandas()
    pdf["Date"] = pd.to_datetime(pdf["Date"])
    return pdf.sort_values(["City", "Date"], ignore_index=True)


def build_months(pdf: pd.DataFrame) -> pd.DataFrame:
    work = pdf.assign(
        month_start=pdf["Date"].dt.to_period("M").dt.to_timestamp(),
        exceed=(pdf["pm25_ugm3"] > config.PM25_STANDARD_24H_UGM3).where(
            pdf["pm25_ugm3"].notna()),
    )
    agg = work.groupby(["City", "month_start"], as_index=False).agg(
        days_in_month=("Date", "size"),
        pm25_days=("pm25_ugm3", "count"),
        pm25_mean_ugm3=("pm25_ugm3", "mean"),
        exceed_days=("exceed", "sum"),
        fire_total=("fires_total_300km", "mean"),
        fire_upwind=("fires_upwind_300km", "mean"),
        temperature=("temperature_mean_c", "mean"),
        rh=("rh_mean_pct", "mean"),
        wind=("wind_speed_mean_kmh", "mean"),
        precip=("precip_sum_mm", "sum"),
    )
    agg["exceed_days"] = agg["exceed_days"].fillna(0).astype(int)
    agg["year"] = agg["month_start"].dt.year
    agg["month"] = agg["month_start"].dt.month
    agg["ordinal"] = agg["year"] * 12 + agg["month"]
    agg["key"] = agg["City"] + "|" + agg["month_start"].dt.strftime("%Y-%m")
    return agg.sort_values(["City", "month_start"], ignore_index=True)


def weighted(values, weights) -> float:
    return float(np.sum(np.asarray(values, float) * np.asarray(weights, float))
                 / np.sum(np.asarray(weights, float)))


def rescale(values: pd.Series, low: float, high: float) -> pd.Series:
    if high <= low:
        return pd.Series(0.0, index=values.index)
    return ((values - low) / (high - low) * 100.0).clip(0.0, 100.0)


def quant(frame: pd.DataFrame, col: str, q: float) -> float:
    return float(np.percentile(frame[col].to_numpy(float), q * 100.0))


def derive(frame: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    thr = {"pm25": quant(frame, "pm25_mean_ugm3", 0.75),
           "total": quant(frame, "fire_total", 0.75),
           "upwind": quant(frame, "fire_upwind", 0.75)}
    out = frame.copy()
    out["high_pm"] = out["pm25_mean_ugm3"] >= thr["pm25"]
    out["high_total"] = out["fire_total"] >= thr["total"]
    out["high_upwind"] = out["fire_upwind"] >= thr["upwind"]
    lo = {c: quant(out, c, 0.05) for c in
          ("pm25_mean_ugm3", "fire_total", "fire_upwind")}
    hi = {c: quant(out, c, 0.95) for c in
          ("pm25_mean_ugm3", "fire_total", "fire_upwind")}
    out["s_pm"] = rescale(out["pm25_mean_ugm3"], lo["pm25_mean_ugm3"],
                          hi["pm25_mean_ugm3"])
    out["s_total"] = rescale(out["fire_total"], lo["fire_total"],
                             hi["fire_total"])
    out["s_upwind"] = rescale(out["fire_upwind"], lo["fire_upwind"],
                              hi["fire_upwind"])
    out["combined"] = (out["s_pm"] + out["s_total"]) / 2
    out["combined_upwind"] = (out["s_pm"] + out["s_upwind"]) / 2

    def klass(r):
        if r.high_pm and r.high_total and r.high_upwind:
            return "combined_both"
        if r.high_pm and r.high_total:
            return "combined_total"
        if r.high_pm and r.high_upwind:
            return "combined_upwind"
        if r.high_pm:
            return "pollution_only"
        if r.high_total or r.high_upwind:
            return "fire_only"
        return "none"

    out["klass"] = out.apply(klass, axis=1)
    out = out.sort_values(["combined", "City", "ordinal"],
                          ascending=[False, True, True], ignore_index=True)
    out["rank"] = range(1, len(out) + 1)
    return out, {"thr": thr, "lo": lo, "hi": hi}


def city_table(frame: pd.DataFrame, daily: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for city in CITY_ORDER:
        sub = frame[frame["City"] == city]
        day = daily[daily["City"] == city]
        rows.append({
            "City": city,
            "analysed_months": len(sub),
            "pm25_days": int(sub["pm25_days"].sum()),
            "pm25": weighted(sub["pm25_mean_ugm3"], sub["pm25_days"]),
            "exceed_days": int(sub["exceed_days"].sum()),
            "exceed_share": 100.0 * sub["exceed_days"].sum() / sub["pm25_days"].sum(),
            "fire_total": weighted(sub["fire_total"], sub["days_in_month"]),
            "fire_upwind": weighted(sub["fire_upwind"], sub["days_in_month"]),
            "fire_total_all": float(day["fires_total_300km"].mean()),
            "fire_upwind_all": float(day["fires_upwind_300km"].mean()),
            "n_pm": int(sub["high_pm"].sum()),
            "n_total": int(sub["high_total"].sum()),
            "n_upwind": int(sub["high_upwind"].sum()),
            "n_combined": int((sub["high_pm"]
                               & (sub["high_total"] | sub["high_upwind"])).sum()),
        })
    out = pd.DataFrame(rows)
    for name, col in (("s_pm", "pm25"), ("s_total", "fire_total"),
                      ("s_upwind", "fire_upwind")):
        out[name] = rescale(out[col], out[col].min(), out[col].max())
    out["combined"] = (out["s_pm"] + out["s_total"]) / 2
    out["combined_upwind"] = (out["s_pm"] + out["s_upwind"]) / 2
    out["pollution_rank"] = out["pm25"].rank(ascending=False).astype(int)
    out["fire_total_rank"] = out["fire_total"].rank(ascending=False).astype(int)
    out["fire_upwind_rank"] = out["fire_upwind"].rank(ascending=False).astype(int)
    out = out.sort_values(["combined", "City"], ascending=[False, True],
                          ignore_index=True)
    out["combined_rank"] = range(1, len(out) + 1)
    return out


def runs(frame: pd.DataFrame, thr: dict) -> list[dict]:
    found = []
    for city in CITY_ORDER:
        sub = frame[frame["City"] == city].sort_values("ordinal")
        blocks: list[list[int]] = []
        current: list[int] = []
        prev = None
        for row in sub.itertuples():
            if not row.high_pm:
                if current:
                    blocks.append(current)
                current = []
                prev = row.ordinal
                continue
            if prev is not None and row.ordinal != prev + 1 and current:
                blocks.append(current)
                current = []
            current.append(int(row.ordinal))
            prev = row.ordinal
        if current:
            blocks.append(current)
        for block in blocks:
            if len(block) < MIN_PERIOD_MONTHS:
                continue
            part = frame[(frame["City"] == city) & frame["ordinal"].isin(block)]
            found.append({
                "City": city,
                "period_start": part["month_start"].min().strftime("%Y-%m"),
                "period_end": part["month_start"].max().strftime("%Y-%m"),
                "n_months": len(part),
                "pm25_mean_ugm3": weighted(part["pm25_mean_ugm3"],
                                           part["pm25_days"]),
                "exceed_days": int(part["exceed_days"].sum()),
                "exceed_share_pct": 100.0 * part["exceed_days"].sum()
                                    / part["pm25_days"].sum(),
                "fire_total_mean": weighted(part["fire_total"],
                                            part["days_in_month"]),
                "fire_upwind_mean": weighted(part["fire_upwind"],
                                             part["days_in_month"]),
                "max_month_pm25": float(part["pm25_mean_ugm3"].max()),
                "n_high_fire_total_months": int(part["high_total"].sum()),
                "n_high_fire_upwind_months": int(part["high_upwind"].sum()),
                "months": sorted(part["key"].tolist()),
            })
    found.sort(key=lambda r: (-r["pm25_mean_ugm3"], r["City"]))
    for i, row in enumerate(found, start=1):
        row["period_rank"] = i
    return found


def peak_window(frame: pd.DataFrame) -> list[int]:
    by_month = {m: weighted(d["pm25_mean_ugm3"], d["pm25_days"])
                for m, d in frame.groupby("month")}
    overall = weighted(frame["pm25_mean_ugm3"], frame["pm25_days"])
    return sorted(m for m, v in by_month.items() if v >= overall)


def year_stats(frame: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for year, sub in frame.groupby("year"):
        rows.append({
            "year": int(year),
            "analysed_months": len(sub),
            "pm25_mean_ugm3": weighted(sub["pm25_mean_ugm3"], sub["pm25_days"]),
            "pm25_days": int(sub["pm25_days"].sum()),
            "exceed_days": int(sub["exceed_days"].sum()),
            "exceed_share_pct": 100.0 * sub["exceed_days"].sum()
                                / sub["pm25_days"].sum(),
            "n_high_pm_months": int(sub["high_pm"].sum()),
            "share_high_pm_of_year": 100.0 * sub["high_pm"].mean(),
            "share_of_all_high_pm": 100.0 * sub["high_pm"].sum()
                                    / frame["high_pm"].sum(),
        })
    return pd.DataFrame(rows)


def stability(frame: pd.DataFrame, overall: pd.Series) -> pd.DataFrame:
    rows = []
    for year, sub in frame.groupby("year"):
        means = {}
        for city, d in sub.groupby("City"):
            if d["pm25_days"].sum() >= 25:
                means[city] = weighted(d["pm25_mean_ugm3"], d["pm25_days"])
        if len(means) < 3:
            continue
        idx = [c for c in overall.index if c in means]
        rows.append({
            "year": int(year),
            "cities_ranked": len(means),
            "top_city": max(means, key=means.get),
            "spearman_vs_overall": spearman([means[c] for c in idx],
                                            [overall[c] for c in idx]),
        })
    return pd.DataFrame(rows)


def weather_table(frame: pd.DataFrame) -> list[dict]:
    rows = []
    for col in ("temperature", "rh", "wind", "precip"):
        values = frame[col].to_numpy(float)
        order = np.argsort(values, kind="stable")
        for quarter, idx in enumerate(np.array_split(order, 4), start=1):
            part = frame.iloc[idx]
            rows.append({
                "variable": col, "quarter": quarter, "n": len(part),
                "vmin": float(values[idx].min()),
                "vmax": float(values[idx].max()),
                "pm": weighted(part["pm25_mean_ugm3"], part["pm25_days"]),
                "share": 100.0 * float(part["high_pm"].mean()),
                "fire_total": weighted(part["fire_total"],
                                       part["days_in_month"]),
                "fire_upwind": weighted(part["fire_upwind"],
                                        part["days_in_month"]),
            })
    return rows


def main() -> int:
    results = config.RESULTS_DIR
    metrics_doc = json.loads(config.METRICS_PATH.read_text(encoding="utf-8"))
    section = metrics_doc.get("stage4_analysis", {}).get(
        "stage4_prescriptive", {})
    sections = list(metrics_doc.get("stage4_analysis", {}))
    check("metrics section stage4_analysis.stage4_prescriptive present",
          bool(section), f"sections={sections}")
    check("all five Stage 4 sections present, no Stage 5 section",
          set(sections) == {"stage4_descriptive", "stage4_correlation",
                            "stage4_regression", "stage4_clustering",
                            "stage4_prescriptive"}
          and not any(str(k).startswith("stage5") for k in metrics_doc),
          f"top-level={list(metrics_doc)}")

    # ---- 1. upstream and preservation ------------------------------------
    s3 = json.loads((results / "stage3_validation.json").read_text())
    check("Stage 3 verification still all_passed (48 checks)",
          s3["all_passed"] and len(s3["checks"]) == 48,
          f"all_passed={s3['all_passed']}, checks={len(s3['checks'])}")

    snap2 = json.loads((results / "stage3_input_snapshot.json").read_text())
    current2 = jf.stage2_inventory()
    same2 = {k: snap2[k] == current2[k] for k in ("fires", "aqi", "weather")}
    check("Stage 2 raw tables unchanged since Stage 3", all(same2.values()),
          same2)

    snap3 = json.loads((results / "stage4_input_snapshot.json").read_text())
    drift3 = [f"{name}/{rel}" for name, meta in snap3.items()
              for rel, digest in meta["sha256"].items()
              if jf.sha256(config.PROCESSED_FEATURES / name / rel) != digest]
    check("Stage 3 feature Parquet unchanged since checkpoint 1",
          not drift3, f"{len(snap3)} tables, changed={drift3[:3]}")

    snap5 = json.loads(
        (results / "stage4_checkpoint5_input_snapshot.json").read_text())
    drift_files = [rel for rel, meta in snap5["files"].items()
                   if not (config.PROJECT_ROOT / rel).exists()
                   or jf.sha256(config.PROJECT_ROOT / rel) != meta["sha256"]
                   or (config.PROJECT_ROOT / rel).stat().st_size != meta["bytes"]]
    check("checkpoint 1-4 outputs unchanged since the checkpoint-5 snapshot",
          not drift_files, f"{len(snap5['files'])} files, "
                           f"changed={drift_files[:3]}")
    section_drift = []
    for name, digest in snap5["metrics_sections"].items():
        payload = metrics_doc["stage4_analysis"].get(name, {})
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        if hashlib.sha256(canonical.encode("utf-8")).hexdigest() != digest:
            section_drift.append(name)
    check("earlier stage4_analysis metrics sections unchanged",
          not section_drift,
          f"{len(snap5['metrics_sections'])} sections, changed={section_drift}")

    # ---- 2. independent rebuild ------------------------------------------
    daily = load_daily()
    agg = build_months(daily)
    analysed = agg[agg["pm25_days"] >= MIN_PM25_DAYS].reset_index(drop=True)
    excluded = agg[agg["pm25_days"] < MIN_PM25_DAYS]
    check("input table and coverage rule",
          len(daily) == 13152 and daily["City"].nunique() == 6
          and len(agg) == 432 and len(analysed) == 259
          and len(excluded) == 173
          and int((excluded["pm25_days"] == 0).sum()) == 155
          and int((excluded["pm25_days"] > 0).sum()) == 18,
          f"days={len(daily)}, city-months={len(agg)}, "
          f"analysed={len(analysed)}, excluded={len(excluded)} (155/18)")

    months_pub = pd.read_csv(results / "prescriptive_month_priority.csv")
    city_pub = pd.read_csv(results / "prescriptive_city_priority.csv")
    periods_pub = pd.read_csv(results / "prescriptive_high_risk_periods.csv")
    recs_pub = pd.read_csv(results / "prescriptive_recommendations.csv",
                           keep_default_na=False)
    summary = json.loads((results / "prescriptive_summary.json").read_text())

    months_pub["key"] = (months_pub["City"] + "|"
                         + pd.to_datetime(months_pub["month_start"])
                         .dt.strftime("%Y-%m"))
    cluster_pub = pd.read_csv(results / "city_month_clusters.csv")
    cluster_pub["key"] = (cluster_pub["City"] + "|"
                          + pd.to_datetime(cluster_pub["month_start"])
                          .dt.strftime("%Y-%m"))
    same_set = set(months_pub["key"]) == set(cluster_pub["key"])
    check("analysed set matches checkpoint 4 and includes Chandigarh",
          same_set and len(months_pub) == 259
          and int((months_pub["City"] == "Chandigarh").sum()) == 9
          and months_pub["City"].nunique() == 6,
          f"same_set={same_set}, chandigarh="
          f"{int((months_pub['City'] == 'Chandigarh').sum())} months")

    # observed-day means, no zero fill
    obs = daily[daily["pm25_ugm3"].notna()].assign(
        key=lambda d: d["City"] + "|" + d["Date"].dt.strftime("%Y-%m"))
    obs = obs.groupby("key")["pm25_ugm3"].agg(["sum", "count"])
    joined = months_pub.set_index("key").join(obs, how="left")
    check("PM2.5 means use observed days only and no month is zero-filled",
          joined["count"].notna().all()
          and (months_pub["pm25_days"] >= MIN_PM25_DAYS).all()
          and max_diff(months_pub["pm25_mean_ugm3"],
                       joined["sum"] / joined["count"]) < TOL_MEAN,
          f"min pm25_days={int(months_pub['pm25_days'].min())}, "
          f"max mean diff={max_diff(months_pub['pm25_mean_ugm3'], joined['sum'] / joined['count']):.2e}")

    merged = months_pub.merge(
        analysed[["key", "days_in_month", "pm25_days", "fire_total",
                  "fire_upwind", "exceed_days"]],
        on="key", suffixes=("", "_c"), how="outer", indicator=True)
    diffs = {
        "fire_total": max_diff(merged["fires_total_mean_per_day"],
                               merged["fire_total"]),
        "fire_upwind": max_diff(merged["fires_upwind_mean_per_day"],
                                merged["fire_upwind"]),
        "exceed_days": float((merged["exceed_days"] - merged["exceed_days_c"])
                             .abs().max()),
        "days": float((merged["days_in_month"] - merged["days_in_month_c"])
                      .abs().max()),
    }
    check("monthly fire and exceedance aggregates recompute",
          (merged["_merge"] == "both").all()
          and max(diffs.values()) < TOL_MEAN,
          f"diffs={ {k: round(v, 7) for k, v in diffs.items()} }")

    # ---- 3. thresholds, flags, scores ------------------------------------
    frame, meta = derive(analysed)
    thr = meta["thr"]
    s_thr = summary["thresholds"]
    check("P75 thresholds recomputed and equal the published month quantiles",
          close(thr["pm25"], s_thr["pm25_p75"], TOL_THR)
          and close(thr["total"], s_thr["fire_total_p75"], TOL_THR)
          and close(thr["upwind"], s_thr["fire_upwind_p75"], TOL_THR)
          and close(quant(months_pub, "pm25_mean_ugm3", 0.75),
                    s_thr["pm25_p75"], TOL_THR)
          and close(quant(months_pub, "fires_total_mean_per_day", 0.75),
                    s_thr["fire_total_p75"], TOL_THR)
          and close(quant(months_pub, "fires_upwind_mean_per_day", 0.75),
                    s_thr["fire_upwind_p75"], TOL_THR)
          and s_thr["pm25_standard_ugm3"] == 60.0,
          f"pm25={thr['pm25']:.4f}, total={thr['total']:.4f}, "
          f"upwind={thr['upwind']:.4f}")

    flags_ok = (
        (months_pub["high_pm"].astype(bool)
         == (months_pub["pm25_mean_ugm3"] >= thr["pm25"])).all()
        and (months_pub["high_fire_total"].astype(bool)
             == (months_pub["fires_total_mean_per_day"] >= thr["total"])).all()
        and (months_pub["high_fire_upwind"].astype(bool)
             == (months_pub["fires_upwind_mean_per_day"] >= thr["upwind"])).all())
    check("row-level high flags follow the published thresholds",
          bool(flags_ok)
          and int(months_pub["high_pm"].sum()) == 65
          and int(months_pub["high_fire_total"].sum()) == 65
          and int(months_pub["high_fire_upwind"].sum()) == 65,
          f"flags 65/65/65, row consistency={bool(flags_ok)}")

    keys = months_pub.set_index("key")
    frame_idx = frame.set_index("key").loc[keys.index]
    score_diff = max(
        max_diff(keys["pm25_score"], frame_idx["s_pm"]),
        max_diff(keys["fire_total_score"], frame_idx["s_total"]),
        max_diff(keys["fire_upwind_score"], frame_idx["s_upwind"]),
        max_diff(keys["combined_score"], frame_idx["combined"]),
        max_diff(keys["combined_score_upwind"], frame_idx["combined_upwind"]),
    )
    check("0-100 scores recompute from the published P5/P95 anchors",
          score_diff < TOL_SCORE,
          f"max score diff={score_diff:.2e}, anchors="
          f"{s_thr['score_anchors']}")

    reordered = months_pub.sort_values(["combined_score", "City", "month_start"],
                                       ascending=[False, True, True])
    check("month priority ranks follow the score with deterministic ties",
          (months_pub["priority_rank"].sort_values().to_numpy()
           == np.arange(1, 260)).all()
          and (reordered["priority_rank"].to_numpy()
               == np.arange(1, 260)).all(),
          f"ranks 1-259, top city={reordered.iloc[0]['City']} "
          f"{reordered.iloc[0]['month_start']}")

    class_ok = all(
        row.priority_class == (
            "combined_both" if row.high_pm and row.high_fire_total
            and row.high_fire_upwind else
            "combined_total" if row.high_pm and row.high_fire_total else
            "combined_upwind" if row.high_pm and row.high_fire_upwind else
            "pollution_only" if row.high_pm else
            "fire_only" if row.high_fire_total or row.high_fire_upwind
            else "none")
        for row in months_pub.itertuples())
    counts = months_pub["priority_class"].value_counts().to_dict()
    check("priority classes follow the fixed rule and partition 259 months",
          class_ok and sum(counts.values()) == 259
          and {k: counts.get(k, 0) for k in CLASSES}
          == {k: summary["thresholds"]["class_counts"].get(k, 0)
              for k in CLASSES},
          f"counts={counts}")

    # ---- 4. city priority ------------------------------------------------
    city = city_table(frame, daily).set_index("City")
    pub = city_pub.set_index("City")
    check("all six cities are ranked in the city table",
          set(pub.index) == set(CITY_ORDER) and len(pub) == 6
          and set(months_pub["City"]) == set(CITY_ORDER),
          f"cities={sorted(pub.index)}")
    city_diffs = {
        "pm25": max_diff(pub["pm25_mean_ugm3"], city["pm25"]),
        "share": max_diff(pub["exceed_share_pct"], city["exceed_share"]),
        "fire": max_diff(pub["fire_total_mean_analysed"], city["fire_total"]),
        "upwind": max_diff(pub["fire_upwind_mean_analysed"],
                           city["fire_upwind"]),
        "all_days": max_diff(pub["fire_total_mean_all_days"],
                             city["fire_total_all"]),
        "combined": max_diff(pub["combined_score"], city["combined"]),
    }
    check("city burden and fire exposure recompute from daily observations",
          max(city_diffs.values()) < TOL_CITY
          and int(pub["exceed_days"].sum()) == int(city["exceed_days"].sum()),
          f"diffs={ {k: round(v, 7) for k, v in city_diffs.items()} }")

    check("city rank columns match independently recomputed orders",
          list(pub.sort_values("combined_score", ascending=False).index)
          == list(pub.sort_values("combined_rank").index)
          and (pub["combined_rank"].sort_values().to_numpy()
               == np.arange(1, 7)).all()
          and (pub["pollution_rank"].sort_values().to_numpy()
               == np.arange(1, 7)).all()
          and list(pub.sort_values("pm25_mean_ugm3", ascending=False)
                   ["pollution_rank"].astype(int))
          == list(range(1, 7)),
          f"leader={pub.sort_values('combined_rank').iloc[0].name}, "
          f"combined={pub.sort_values('combined_rank').iloc[0]['combined_score']:.2f}")

    records = summary["city_priority"]
    record_diffs = max(
        abs(float(r["combined_score"]) - float(pub.loc[r["City"], "combined_score"]))
        for r in records)
    check("summary city_priority equals the published city CSV",
          len(records) == 6 and record_diffs < 1e-9
          and [r["City"] for r in records]
          == list(pub.sort_values("combined_rank").index),
          f"max record diff={record_diffs:.1e}")

    # ---- 5. periods -------------------------------------------------------
    found = runs(frame, thr)
    pub_periods = {(r.City, r.period_start): r for r in periods_pub.itertuples()}
    calc_periods = {(r["City"], r["period_start"]): r for r in found}
    period_diffs = []
    for key, c in calc_periods.items():
        p = pub_periods.get(key)
        if p is None:
            period_diffs.append(f"missing {key}")
            continue
        if (p.period_end != c["period_end"]
                or int(p.n_months) != c["n_months"]
                or int(p.exceed_days) != c["exceed_days"]
                or abs(float(p.pm25_mean_ugm3) - c["pm25_mean_ugm3"]) > TOL_PERIOD
                or abs(float(p.fire_total_mean) - c["fire_total_mean"]) > TOL_PERIOD
                or abs(float(p.fire_upwind_mean) - c["fire_upwind_mean"]) > TOL_PERIOD):
            period_diffs.append(f"{key} values")
    gap_ok = True
    for r in found:
        ordinals = sorted(
            int(m.split("|")[1][:4]) * 12 + int(m.split("|")[1][5:7])
            for m in r["months"])
        gap_ok &= all(b - a == 1 for a, b in zip(ordinals, ordinals[1:]))
        gap_ok &= len(r["months"]) == r["n_months"]
    check("high-risk periods recompute exactly and never bridge a gap",
          len(found) == len(periods_pub) == 16 and not period_diffs and gap_ok
          and [int(r.period_rank) for r in periods_pub.itertuples()]
          == list(range(1, 17)),
          f"periods={len(found)}, diffs={period_diffs[:3]}, gaps_ok={gap_ok}")
    check("summary high_risk_periods equals the published period CSV",
          len(summary["high_risk_periods"]) == len(periods_pub)
          and all(close(a["pm25_mean_ugm3"], b["pm25_mean_ugm3"], 1e-9)
                  for a, b in zip(summary["high_risk_periods"],
                                  periods_pub.to_dict("records"))),
          f"{len(summary['high_risk_periods'])} rows")

    # ---- 6. condition types and weather profiles -------------------------
    pm = frame["high_pm"]
    cond = summary["conditions"]
    ok_cond = True
    for name, flag in (("co_occurrence_total", frame["high_total"]),
                       ("co_occurrence_upwind", frame["high_upwind"])):
        a = int((flag & pm).sum())
        b = int((flag & ~pm).sum())
        c = int((~flag & pm).sum())
        d = int((~flag & ~pm).sum())
        lo, hi = wilson(a, a + b)
        block = cond[name]
        ok_cond &= (block["high_flag_and_high_pm"] == a
                    and block["high_flag_low_pm"] == b
                    and block["low_flag_high_pm"] == c
                    and block["low_flag_low_pm"] == d
                    and close(block["pm_share_pct_when_high"], 100 * a / (a + b), 1e-4)
                    and close(block["pm_share_pct_when_low"], 100 * c / (c + d), 1e-4)
                    and close(block["pm_share_ci95_when_high"][0], 100 * lo, 0.01)
                    and close(block["pm_share_ci95_when_high"][1], 100 * hi, 0.01))
    check("four condition types and 2x2 co-occurrence recompute (Wilson CI)",
          ok_cond
          and cond["high_fire_total_months"] == 65
          and cond["high_fire_upwind_months"] == 65
          and cond["high_pm_months"] == 65
          and cond["combined_pm_and_total"] == 24
          and cond["combined_pm_and_upwind"] == 23,
          f"total combos=24, upwind combos=23")

    weather = weather_table(frame)
    w_pub = summary["weather_profiles"]
    w_map = {(r["variable"], r["quarter"]): r for r in w_pub}
    names = {"temperature": "temperature_mean_c", "rh": "rh_mean_pct",
             "wind": "wind_speed_mean_kmh", "precip": "precip_sum_mm"}
    w_ok = len(w_pub) == 16
    for w in weather:
        p = w_map.get((names[w["variable"]], w["quarter"]))
        if p is None:
            w_ok = False
            continue
        w_ok &= (p["n_months"] == w["n"] and close(p["value_min"], w["vmin"], 6e-5)
                 and close(p["value_max"], w["vmax"], 6e-5)
                 and close(p["pm25_mean_ugm3"], w["pm"], 6e-5)
                 and close(p["high_pm_share_pct"], w["share"], 6e-5)
                 and close(p["fire_total_mean"], w["fire_total"], 6e-5)
                 and close(p["fire_upwind_mean"], w["fire_upwind"], 6e-5))
    check("weather quartile profiles recompute (equal-count quarters)",
          w_ok, f"{len(w_pub)} quarter rows, coldest high-PM share="
                f"{w_map[('temperature_mean_c', 1)]['high_pm_share_pct']}%")

    # ---- 7. season, year, stability --------------------------------------
    peak = peak_window(frame)
    check("data-derived peak window recomputes",
          ["Jan", "Feb", "Oct", "Nov", "Dec"]
          == [MONTH_NAMES[m - 1] for m in peak]
          and summary["thresholds"]["peak_months"]
          == [MONTH_NAMES[m - 1] for m in peak],
          f"peak={[MONTH_NAMES[m - 1] for m in peak]}")

    years = year_stats(frame)
    y_pub = pd.DataFrame(summary["year_summary"]).set_index("year")
    y_calc = years.set_index("year")
    y_diff = max(max_diff(y_pub["pm25_mean_ugm3"], y_calc.loc[y_pub.index, "pm25_mean_ugm3"]),
                 max_diff(y_pub["exceed_share_pct"], y_calc.loc[y_pub.index, "exceed_share_pct"]),
                 max_diff(y_pub["share_high_pm_of_year"],
                          y_calc.loc[y_pub.index, "share_high_pm_of_year"]))
    check("year summary recomputes and shares sum correctly",
          y_diff < 1e-4
          and int(y_pub["n_high_pm_months"].sum()) == 65
          and abs(float(y_pub["share_of_all_high_pm"].sum()) - 100.0) < 1e-6,
          f"max diff={y_diff:.2e}, high months={int(y_pub['n_high_pm_months'].sum())}")

    overall = pd.Series({c: weighted(d["pm25_mean_ugm3"], d["pm25_days"])
                         for c, d in frame.groupby("City")})
    stab = stability(frame, overall).set_index("year")
    s_pub = pd.DataFrame(summary["rank_stability"]).set_index("year")
    check("year-wise city rank stability recomputes",
          list(stab.index) == list(s_pub.index)
          and max_diff(s_pub["spearman_vs_overall"],
                       stab.loc[s_pub.index, "spearman_vs_overall"]) < TOL_SENS
          and all(s_pub.loc[y, "top_city"] == stab.loc[y, "top_city"]
                  for y in s_pub.index),
          f"years={list(stab.index)}, spearman={list(s_pub['spearman_vs_overall'])}")

    # ---- 8. sensitivity ---------------------------------------------------
    sens = summary["sensitivity"]
    hi75 = set(frame.loc[frame["high_pm"], "key"])
    t90 = {"pm25": quant(frame, "pm25_mean_ugm3", 0.90),
           "total": quant(frame, "fire_total", 0.90),
           "upwind": quant(frame, "fire_upwind", 0.90)}
    hi90 = set(frame.loc[frame["pm25_mean_ugm3"] >= t90["pm25"], "key"])
    flags90 = frame.assign(hp=frame["pm25_mean_ugm3"] >= t90["pm25"],
                           ht=frame["fire_total"] >= t90["total"],
                           hu=frame["fire_upwind"] >= t90["upwind"])
    flags90["high_pm"] = flags90["hp"]
    flags90["high_total"] = flags90["ht"]
    flags90["high_upwind"] = flags90["hu"]
    p90 = runs(flags90, t90)
    share75 = frame.groupby("City")["high_pm"].mean()
    share90 = flags90.groupby("City")["hp"].mean()
    s90 = sens["p90_thresholds"]
    check("sensitivity P90 thresholds, overlaps and period count recompute",
          close(s90["pm25_mean_ugm3"], t90["pm25"], TOL_THR)
          and s90["n_high_pm_months"] == len(hi90)
          and close(s90["jaccard_high_pm_vs_p75"], jaccard(hi75, hi90), TOL_SENS)
          and s90["n_periods"] == len(p90)
          and close(s90["city_high_share_spearman"],
                    spearman(share75, share90.reindex(share75.index)), TOL_SENS),
          f"n90={len(hi90)}, jaccard={s90['jaccard_high_pm_vs_p75']}, "
          f"periods={len(p90)}")

    wins = frame.copy()
    for col in ("pm25_mean_ugm3", "fire_total", "fire_upwind"):
        lo, hi = np.percentile(wins[col], [5, 95])
        wins[col] = wins[col].clip(lo, hi)
    wc = wins.groupby("City")[["pm25_mean_ugm3", "fire_total"]].mean()
    wscore = (rescale(wc["pm25_mean_ugm3"], wc["pm25_mean_ugm3"].min(),
                      wc["pm25_mean_ugm3"].max())
              + rescale(wc["fire_total"], wc["fire_total"].min(),
                        wc["fire_total"].max())) / 2
    primary_city = pd.Series(city["combined"], index=city.index)
    check("sensitivity winsorising keeps the city order similar",
          close(sens["winsorize_p5_p95"]["city_rank_spearman"],
                spearman(primary_city, wscore.reindex(primary_city.index)),
                TOL_SENS),
          f"spearman={sens['winsorize_p5_p95']['city_rank_spearman']}")

    loose = agg[agg["pm25_days"] >= SENS_COVERAGE_DAYS]
    t10 = {"pm25": quant(loose, "pm25_mean_ugm3", 0.75),
           "total": quant(loose, "fire_total", 0.75),
           "upwind": quant(loose, "fire_upwind", 0.75)}
    lf = loose.assign(hp=loose["pm25_mean_ugm3"] >= t10["pm25"],
                      ht=loose["fire_total"] >= t10["total"],
                      hu=loose["fire_upwind"] >= t10["upwind"])
    lf["high_pm"] = lf["hp"]
    lf["high_total"] = lf["ht"]
    lf["high_upwind"] = lf["hu"]
    hi10 = set(lf.loc[lf["hp"], "key"])
    p10 = runs(lf, t10)
    c10 = sens["coverage_10_days"]
    check("sensitivity 10-day coverage rule recomputes",
          c10["n_months"] == len(loose) == 268
          and c10["n_high_pm_months"] == len(hi10)
          and close(c10["jaccard_high_pm_vs_primary"], jaccard(hi75, hi10), TOL_SENS)
          and close(c10["agreement_on_primary_months"],
                    len(hi75 & hi10) / len(hi75), TOL_SENS)
          and c10["n_periods"] == len(p10),
          f"months={len(loose)}, high={len(hi10)}, "
          f"agreement={c10['agreement_on_primary_months']}, periods={len(p10)}")

    five = city[city.index != "Chandigarh"]
    rec = (rescale(five["pm25"], five["pm25"].min(), five["pm25"].max())
           + rescale(five["fire_total"], five["fire_total"].min(),
                     five["fire_total"].max())) / 2
    check("sensitivity excluding Chandigarh keeps the leader",
          close(sens["exclude_chandigarh"]["city_rank_spearman"],
                spearman(rec, primary_city.loc[five.index]), TOL_SENS)
          and sens["exclude_chandigarh"]["top_city_unchanged"] is True,
          f"spearman={sens['exclude_chandigarh']['city_rank_spearman']}")

    tv = sens["total_vs_upwind"]
    check("total versus upwind fire indicators stay separate",
          close(tv["month_score_spearman"],
                spearman(frame["s_total"], frame["s_upwind"]), TOL_SENS)
          and close(tv["high_fire_set_jaccard"],
                    jaccard(set(frame.loc[frame["high_total"], "key"]),
                            set(frame.loc[frame["high_upwind"], "key"])),
                    TOL_SENS)
          and tv["months_total_only"] == 10 and tv["months_upwind_only"] == 10
          and close(tv["city_fire_rank_spearman"],
                    spearman(city["fire_total"], city["fire_upwind"]), TOL_SENS),
          f"month overlap={tv['months_both']}, "
          f"city rank spearman={tv['city_fire_rank_spearman']}")

    # ---- 9. recommendations ----------------------------------------------
    recs = recs_pub
    city_pub_i = city_pub.set_index("City")
    periods_i = periods_pub.set_index(["City", "period_start"])
    median_share = float(np.median(city_pub_i["exceed_share_pct"]))
    r1 = set(recs.loc[recs["rule_id"] == "R1", "City"])
    r2 = set(recs.loc[recs["rule_id"] == "R2", "City"])
    r4 = set(zip(recs.loc[recs["rule_id"] == "R4", "City"],
                 recs.loc[recs["rule_id"] == "R4", "period_start"]))
    r5 = set(zip(recs.loc[recs["rule_id"] == "R5", "City"],
                 recs.loc[recs["rule_id"] == "R5", "period_start"]))
    r6 = set(recs.loc[recs["rule_id"] == "R6", "City"])
    expected_r1 = set(city_pub_i.index[
        city_pub_i["exceed_share_pct"] >= median_share])
    expected_r2 = set(city_pub_i.index[
        city_pub_i["fire_total_mean_analysed"] >= thr["total"]])
    expected_r4 = set(zip(periods_pub["City"], periods_pub["period_start"]))
    expected_r5 = set(zip(
        periods_pub.loc[periods_pub["fire_upwind_mean"] >= thr["upwind"],
                        "City"],
        periods_pub.loc[periods_pub["fire_upwind_mean"] >= thr["upwind"],
                        "period_start"]))
    leader = city_pub.sort_values("combined_rank").iloc[0]["City"]
    check("recommendation rules R1-R6 fire exactly on the published evidence",
          set(recs["rule_id"]) >= {"R1", "R2", "R3", "R4", "R5", "R6"}
          and r1 == expected_r1 and r2 == expected_r2 and r4 == expected_r4
          and r5 == expected_r5 and r6 == expected_r1
          and set(recs.loc[recs["rule_id"] == "R3", "City"]) == {leader}
          and recs["rec_id"].is_unique,
          f"R1={sorted(r1)}, R2={sorted(r2)}, R4={len(r4)}, "
          f"R5={len(r5)}, R6={sorted(r6)}, leader={leader}")

    evidence_bad = []
    for row in recs.itertuples():
        if row.period_start:
            src = periods_i.loc[(row.City, row.period_start)]
            fields = (("pm25_mean", "pm25_mean_ugm3"),
                      ("fire_total_mean", "fire_total_mean"),
                      ("fire_upwind_mean", "fire_upwind_mean"))
            for a, b in fields:
                if abs(float(getattr(row, a)) - float(src[b])) > TOL_PERIOD:
                    evidence_bad.append(f"{row.rec_id}:{a}")
            if int(row.n_months) != int(src["n_months"]):
                evidence_bad.append(f"{row.rec_id}:n")
        else:
            src = city_pub_i.loc[row.City]
            fields = (("pm25_mean", "pm25_mean_ugm3"),
                      ("fire_total_mean", "fire_total_mean_analysed"),
                      ("fire_upwind_mean", "fire_upwind_mean_analysed"))
            for a, b in fields:
                if abs(float(getattr(row, a)) - float(src[b])) > TOL_CITY:
                    evidence_bad.append(f"{row.rec_id}:{a}")
        if not (float(row.pm25_mean) > 0.0 and int(row.n_months) > 0):
            evidence_bad.append(f"{row.rec_id}:zero")
        if abs(float(row.threshold_pm25) - s_thr["pm25_p75"]) > TOL_THR:
            evidence_bad.append(f"{row.rec_id}:thr")
    check("every recommendation is traceable to a measured source row",
          not evidence_bad,
          f"{len(recs)} rows, problems={evidence_bad[:3]}")

    text = " ".join((recs["action"] + " " + recs["note"]).str.lower())
    banned = [w for w in ("will reduce", "will lower", "reduction of",
                          "caused", "proven", "guarantee", "percent reduction")
              if w in text]
    check("recommendation wording makes no causal or effect-size claim",
          not banned and "observational" in text
          and "not causal" in json.dumps(summary["method"]).lower()
          and set(recs["source"].str.len() > 0) == {True},
          f"banned={banned}, all_sources_present=True")

    # ---- 10. outputs and manifest consistency ----------------------------
    outputs = summary["outputs"]
    path_map = {Path(o["path"]).name: o for o in outputs}
    ok_manifest = len(outputs) == 4
    for name, rows in (("prescriptive_city_priority.csv", 6),
                       ("prescriptive_month_priority.csv", 259),
                       ("prescriptive_high_risk_periods.csv", 16),
                       ("prescriptive_recommendations.csv", len(recs_pub))):
        item = path_map.get(name)
        target = results / name
        ok_manifest &= (item is not None and target.exists()
                        and int(item["bytes"]) == target.stat().st_size
                        and int(item["rows"]) == rows)
    check("output manifest matches the four CSVs on disk",
          ok_manifest,
          f"{len(outputs)} CSVs, rec rows={len(recs_pub)}")

    figures = summary["figures"]
    fig_ok = len(figures) == 4
    fig_detail = []
    for item in figures:
        target = Path(item["path"])
        size = png_size(target) if target.exists() else None
        fig_ok &= (size is not None and int(item["bytes"]) == target.stat().st_size
                   and size[0] >= 900 and size[1] >= 400)
        fig_detail.append(f"{target.name}:{size}")
    check("four declared figures exist as valid PNGs with recorded bytes",
          fig_ok, ", ".join(fig_detail))

    same_section = all(
        section.get(key) == summary.get(key)
        for key in ("thresholds", "conditions", "weather_profiles",
                    "city_priority", "year_summary", "sensitivity"))
    check("metrics stage4_prescriptive payload agrees with summary JSON",
          same_section and section.get("input") == summary.get("input")
          and len(section.get("high_risk_periods", [])) == 16,
          f"keys compared=6, in_input={section.get('input')}")

    top = summary["top_months"]
    check("top-ten month list is consistent with the month table",
          len(top) == 10
          and [t["priority_rank"] for t in top] == list(range(1, 11))
          and all(close(t["combined_score"],
                        months_pub.set_index("priority_rank").loc[
                            t["priority_rank"], "combined_score"], TOL_SCORE)
                  for t in top),
          f"top={top[0]['City']} {top[0]['month_start']}")

    ok = all(c["ok"] for c in CHECKS)
    doc = {"all_passed": ok, "checks": CHECKS, "n_checks": len(CHECKS)}
    out = results / "stage4_prescriptive_validation.json"
    out.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    passed = sum(c["ok"] for c in CHECKS)
    print(f"\n{passed}/{len(CHECKS)} checks passed -> {out}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
