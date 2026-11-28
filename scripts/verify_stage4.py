"""Read-only verification of Stage 4, checkpoint 1 (descriptive).

Every published number is recomputed straight from the Parquet with pyarrow +
pandas, not by calling src/analysis.py, so a bug shared between producer and
checker is less likely. Checks:

 1. Stage 3 verification still reports 48/48 passed.
 2. Stage 2 tables still match results/stage3_input_snapshot.json.
 3. The five Stage 3 feature tables still match results/stage4_input_snapshot.json
    (baseline written on the first run) and the Stage 3 row counts.
 4. results/monthly_fires.csv, yearly_fires_pm25.csv, monthly_pm25.csv and
    city_pm25_summary.csv agree with an independent recomputation.
 5. The 60 ug/m3 comparison is strictly greater (two PM2.5 values are exactly
    60.0, so > and >= give different counts).
 6. The FIRMS request covered every day of 2015-01-01..2020-12-31 in 5-day
    chunks, so a zero fire count is a measured zero.
 7. Figures exist as real PNGs and the recorded byte sizes match.
 8. results/metrics.json stage4_analysis.stage4_descriptive matches the CSVs.

Writes results/stage4_validation.json; exits non-zero on any failure.

Run from the project root:
    python -B scripts/verify_stage4.py
"""

from __future__ import annotations

import json
import struct
import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pyarrow.dataset as ds

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import config, join_features as jf, stage4_common as s4

CHECKS: list[dict] = []
TOL = 5e-4  # published values are rounded to 3-4 decimals
STANDARD = config.PM25_STANDARD_24H_UGM3
COMMON_START = pd.Timestamp("2019-09-02")
COMMON_END = pd.Timestamp("2020-07-01")


def check(name: str, ok: bool, detail) -> None:
    CHECKS.append({"check": name, "ok": bool(ok), "detail": detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")


def close(a, b, tol: float = TOL) -> bool:
    if pd.isna(a) and pd.isna(b):
        return True
    if pd.isna(a) or pd.isna(b):
        return False
    return abs(float(a) - float(b)) <= tol


def read_table(path: Path) -> pd.DataFrame:
    table = ds.dataset(path.as_posix(), partitioning="hive").to_table()
    df = table.to_pandas()
    df["Date"] = pd.to_datetime(df["Date"])
    return df


def compare_frames(name: str, published: pd.DataFrame, expected: pd.DataFrame,
                   keys: list[str], columns: list[str], exact: list[str] = ()):
    merged = published.merge(expected, on=keys, suffixes=("_pub", "_exp"),
                             how="outer", indicator=True)
    bad_keys = int((merged["_merge"] != "both").sum())
    worst = 0.0
    worst_col = ""
    bad_cols = []
    for col in columns:
        a, b = merged[f"{col}_pub"], merged[f"{col}_exp"]
        for x, y in zip(a, b):
            if pd.isna(x) and pd.isna(y):
                continue
            if pd.isna(x) or pd.isna(y):
                bad_cols.append(col)
                continue
            diff = abs(float(x) - float(y))
            if diff > worst:
                worst, worst_col = diff, col
            if diff > TOL:
                bad_cols.append(col)
    for col in exact:
        bad_cols.extend([f"{col} (exact)"] if not (merged[f"{col}_pub"] == merged[f"{col}_exp"]).all() else [])
    ok = bad_keys == 0 and not bad_cols
    detail = (f"{len(published)} published vs {len(expected)} recomputed rows, "
              f"key mismatches={bad_keys}, max abs diff={worst:.2e} ({worst_col})")
    if bad_cols:
        detail += f", differing columns={sorted(set(bad_cols))}"
    check(name, ok, detail)


# ---- independent recomputation (mirrors the documented definitions) ------

def expected_monthly_fires(feat: pd.DataFrame) -> pd.DataFrame:
    df = feat.assign(month=feat["Date"].dt.month)
    out = df.groupby(["City", "month"], as_index=False).agg(
        city_days=("Date", "size"),
        mean_fires_total_300km=("fires_total_300km", "mean"),
        mean_fires_upwind_300km=("fires_upwind_300km", "mean"),
        mean_frp_upwind_300km_sum=("frp_upwind_300km_sum", "mean"),
    )
    return out


def expected_yearly(feat: pd.DataFrame) -> pd.DataFrame:
    df = feat.assign(year=feat["Date"].dt.year)
    return df.groupby(["City", "year"], as_index=False).agg(
        days=("Date", "size"),
        pm25_days=("pm25_ugm3", "count"),
        mean_pm25_ugm3=("pm25_ugm3", "mean"),
        mean_fires_total_300km=("fires_total_300km", "mean"),
        mean_fires_upwind_300km=("fires_upwind_300km", "mean"),
    )


def expected_monthly_pm25(feat: pd.DataFrame) -> pd.DataFrame:
    df = feat[feat["Date"].dt.year.between(2015, 2019)]
    df = df[df["pm25_ugm3"].notna()].assign(month=df["Date"].dt.month)
    rows = []
    for (city, month), sub in df.groupby(["City", "month"]):
        rows.append({
            "City": city,
            "month": int(month),
            "days": int(len(sub)),
            "years_covered": int(sub["Date"].dt.year.nunique()),
            "mean_pm25_ugm3": sub["pm25_ugm3"].mean(),
            "median_pm25_ugm3": sub["pm25_ugm3"].median(),
            "max_pm25_ugm3": sub["pm25_ugm3"].max(),
            "days_above_standard": int((sub["pm25_ugm3"] > STANDARD).sum()),
            "pct_days_above_standard": 100.0 * (sub["pm25_ugm3"] > STANDARD).mean(),
        })
    return pd.DataFrame(rows)


def expected_city_summary(feat: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for window, lo, hi in [
        ("full_2015_01_01_2020_12_31", pd.Timestamp("2015-01-01"), pd.Timestamp("2020-12-31")),
        ("common_2019_09_02_2020_07_01", COMMON_START, COMMON_END),
    ]:
        for city in config.CITIES:
            sub = feat[(feat["City"] == city) & feat["Date"].between(lo, hi)]
            pm = sub["pm25_ugm3"].dropna()
            above = int((pm > STANDARD).sum())
            rows.append({
                "City": city,
                "window": window,
                "days": int(len(sub)),
                "pm25_days": int(len(pm)),
                "pm25_missing": int(sub["pm25_ugm3"].isna().sum()),
                "mean_pm25_ugm3": pm.mean(),
                "median_pm25_ugm3": pm.median(),
                "p95_pm25_ugm3": pm.quantile(0.95),
                "max_pm25_ugm3": pm.max(),
                "max_pm25_date": sub.loc[sub["pm25_ugm3"].idxmax(), "Date"].date().isoformat(),
                "days_above_standard": above,
                "pct_days_above_standard": 100.0 * above / len(pm),
                "mean_fires_total_300km": sub["fires_total_300km"].mean(),
                "mean_fires_upwind_300km": sub["fires_upwind_300km"].mean(),
            })
    return pd.DataFrame(rows)


def png_size(path: Path) -> tuple[int, int] | None:
    with open(path, "rb") as fh:
        head = fh.read(24)
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return struct.unpack(">II", head[16:24])


def main() -> int:
    metrics = json.loads(config.METRICS_PATH.read_text(encoding="utf-8"))
    stage4 = metrics.get("stage4_analysis", {}).get("stage4_descriptive", {})
    check("metrics section stage4_analysis.stage4_descriptive present", bool(stage4),
          f"sections={list(metrics.get('stage4_analysis', {}))}")

    # ---- 1. Stage 3 verification and Stage 2 inventory ---------------------
    s3 = json.loads((config.RESULTS_DIR / "stage3_validation.json").read_text(encoding="utf-8"))
    check("Stage 3 verification still all_passed",
          s3["all_passed"] and len(s3["checks"]) == 48,
          f"all_passed={s3['all_passed']}, checks={len(s3['checks'])}")

    snap3 = json.loads((config.RESULTS_DIR / "stage3_input_snapshot.json").read_text())
    current = jf.stage2_inventory()
    same = {k: snap3[k] == current[k] for k in ("fires", "aqi", "weather")}
    check("Stage 2 tables unchanged since Stage 3", all(same.values()), same)

    # ---- 2. Stage 3 feature tables: baseline snapshot + row counts --------
    feat_current = {
        name: {
            "files": len([p for p in (config.PROCESSED_FEATURES / name).rglob("*") if p.is_file()]),
            "sha256": {
                p.relative_to(config.PROCESSED_FEATURES / name).as_posix(): jf.sha256(p)
                for p in sorted((config.PROCESSED_FEATURES / name).rglob("*")) if p.is_file()
            },
        }
        for name in sorted(p.name for p in config.PROCESSED_FEATURES.iterdir()
                           if p.is_dir() and ".__previous" not in p.name)
    }
    snap4_path = config.RESULTS_DIR / "stage4_input_snapshot.json"
    if snap4_path.exists():
        snap4 = json.loads(snap4_path.read_text())
        changed = [k for k in snap4 if snap4[k] != feat_current.get(k)]
        check("Stage 3 feature tables unchanged since checkpoint start",
              not changed, f"{len(snap4)} tables, changed={changed}")
    else:
        snap4_path.write_text(json.dumps(feat_current, indent=2) + "\n", encoding="utf-8")
        check("Stage 3 feature tables baseline snapshot written",
              True, f"{len(feat_current)} tables -> {snap4_path.name}")

    feat = read_table(config.PROCESSED_FEATURES / "city_daily_features_all_types").drop(
        columns=["year", "month", "variant"])
    check("feature rows / cities / window",
          len(feat) == 13_152 and feat["City"].nunique() == 6
          and feat["Date"].min() == pd.Timestamp("2015-01-01")
          and feat["Date"].max() == pd.Timestamp("2020-12-31"),
          f"{len(feat):,} rows, {feat['City'].nunique()} cities, "
          f"{feat['Date'].min().date()}..{feat['Date'].max().date()}")

    aqi = pd.concat([
        pd.read_parquet(p) for p in sorted(config.PROCESSED_AQI.rglob("*.parquet"))
    ], ignore_index=True)
    check("PM2.5 non-null rows reconcile with the Stage 2 AQI table",
          int(feat["pm25_ugm3"].notna().sum()) == len(aqi) - int(aqi["PM2.5"].isna().sum())
          == 7_923,
          f"features={int(feat['pm25_ugm3'].notna().sum()):,}, "
          f"aqi rows={len(aqi):,}, aqi PM2.5 null={int(aqi['PM2.5'].isna().sum())}")

    # ---- 3. CSV outputs vs recomputation ----------------------------------
    mf = pd.read_csv(config.RESULTS_DIR / "monthly_fires.csv")
    compare_frames("monthly_fires.csv matches recomputation", mf,
                   expected_monthly_fires(feat), ["City", "month"],
                   ["city_days", "mean_fires_total_300km",
                    "mean_fires_upwind_300km", "mean_frp_upwind_300km_sum"])

    delhi_nov = feat[(feat["City"] == "Delhi") & (feat["Date"].dt.month == 11)]
    pub = mf[(mf["City"] == "Delhi") & (mf["month"] == 11)].iloc[0]
    check("monthly mean x days equals the raw detection sum (Delhi, November)",
          close(pub["mean_fires_total_300km"] * pub["city_days"],
                delhi_nov["fires_total_300km"].sum(), 0.05),
          f"{pub['mean_fires_total_300km']:.4f} x {int(pub['city_days'])} = "
          f"{pub['mean_fires_total_300km'] * pub['city_days']:.2f} vs "
          f"{delhi_nov['fires_total_300km'].sum():,} detections")

    ys = pd.read_csv(config.RESULTS_DIR / "yearly_fires_pm25.csv")
    compare_frames("yearly_fires_pm25.csv matches recomputation", ys,
                   expected_yearly(feat), ["City", "year"],
                   ["days", "pm25_days", "mean_pm25_ugm3",
                    "mean_fires_total_300km", "mean_fires_upwind_300km"])

    mp = pd.read_csv(config.RESULTS_DIR / "monthly_pm25.csv")
    exp_mp = expected_monthly_pm25(feat)
    compare_frames("monthly_pm25.csv matches recomputation", mp, exp_mp,
                   ["City", "month"],
                   ["days", "years_covered", "mean_pm25_ugm3", "median_pm25_ugm3",
                    "max_pm25_ugm3", "days_above_standard", "pct_days_above_standard"],
                   exact=["days", "years_covered", "days_above_standard"])
    missing = set(map(tuple, exp_mp[["City", "month"]].values.tolist())) ^ set(
        map(tuple, mp[["City", "month"]].values.tolist()))
    chandigarh_gap = not mp[(mp["City"] == "Chandigarh") & (mp["month"] <= 8)].shape[0]
    check("monthly_pm25.csv holds every city-month with PM2.5 data",
          not missing and chandigarh_gap,
          f"{len(mp)} rows; Chandigarh Jan-Aug absent (record starts 2019-09-02); "
          f"no unexplained gaps")

    cs = pd.read_csv(config.RESULTS_DIR / "city_pm25_summary.csv")
    compare_frames("city_pm25_summary.csv matches recomputation", cs,
                   expected_city_summary(feat), ["City", "window"],
                   ["days", "pm25_days", "pm25_missing", "mean_pm25_ugm3",
                    "median_pm25_ugm3", "p95_pm25_ugm3", "max_pm25_ugm3",
                    "pct_days_above_standard", "mean_fires_total_300km",
                    "mean_fires_upwind_300km"],
                   exact=["days", "pm25_days", "pm25_missing", "max_pm25_date",
                          "days_above_standard"])
    common = cs[cs["window"] == "common_2019_09_02_2020_07_01"]
    check("common window contains all six cities within 2019-09-02..2020-07-01",
          len(common) == 6 and (common["days"] == common["pm25_days"] + common["pm25_missing"]).all(),
          f"{len(common)} rows, days={sorted(set(common['days'].astype(int)))}")

    # ---- 4. threshold is strictly greater ---------------------------------
    exact60 = int((feat["pm25_ugm3"] == STANDARD).sum())
    ge_days = int((feat["pm25_ugm3"] >= STANDARD).sum())
    gt_days = int((feat["pm25_ugm3"] > STANDARD).sum())
    stored_gt = int(cs[cs["window"].str.startswith("full")]["days_above_standard"].sum())
    check("60 ug/m3 exceedance uses strict greater-than",
          exact60 == 2 and ge_days - gt_days == 2 and stored_gt == gt_days,
          f"values exactly 60.0: {exact60}; >= gives {ge_days:,}, > gives "
          f"{gt_days:,}; per-city stored totals={stored_gt:,}")

    # ---- 5. pooled mean and peak months in metrics ------------------------
    pooled = float(common["mean_pm25_ugm3"].mean())
    check("metrics pooled mean equals the mean of the six city means",
          close(stage4.get("pooled_common_mean_pm25_ugm3"), pooled),
          f"published={stage4.get('pooled_common_mean_pm25_ugm3')}, "
          f"recomputed={pooled:.4f}")

    month_mean = mf.groupby("month")["mean_fires_total_300km"].mean()
    month_up = mf.groupby("month")["mean_fires_upwind_300km"].mean()
    pm_month = mp.groupby("month")["mean_pm25_ugm3"].mean()
    check("peak months reproducible (fires Nov, upwind Nov, PM2.5 Nov)",
          int(month_mean.idxmax()) == 11 and int(month_up.idxmax()) == 11
          and int(pm_month.idxmax()) == 11
          and stage4.get("fire_peak_month") == "Nov"
          and stage4.get("fire_upwind_peak_month") == "Nov"
          and stage4.get("pm25_peak_month_2015_2019") == "Nov",
          f"max months: fires={int(month_mean.idxmax())}, "
          f"upwind={int(month_up.idxmax())}, pm25={int(pm_month.idxmax())}")

    # ---- 6. FIRMS request covers every day of the window ------------------
    manifest = pd.read_csv(config.RAW_FIRES_DIR / "_download_manifest.csv")
    starts = sorted(pd.to_datetime(manifest["chunk_start"]).dt.date)
    ends = sorted(pd.to_datetime(manifest["chunk_end"]).dt.date)
    all_ok = bool((manifest["status"] == "ok").all())
    gaps = [(a, b) for a, b in zip(starts, starts[1:]) if (b - a) != timedelta(days=5)]
    # The API returns 5-day chunks; the final chunk is clipped at the window end.
    full_chunks = all((e - s).days == 4 for s, e in zip(starts[:-1], ends[:-1]))
    window_end = ends[-1] == date(2020, 12, 31)
    check("FIRMS request chunks cover 2015-01-01..2020-12-31 with no gaps",
          starts[0] == date(2015, 1, 1) and not gaps and window_end
          and full_chunks and all_ok,
          f"{len(starts)} chunks, {starts[0]}..{ends[-1]}, status_ok={all_ok}, "
          f"5-day chunks={full_chunks}, last chunk "
          f"{(ends[-1] - starts[-1]).days + 1} day(s), gaps={gaps[:3]}")

    s2f = metrics["stage2_etl"]["fires"]
    s3f = metrics["stage3_features"]["features"]
    check("every downloaded detection is reconciled through Stage 2 and 3",
          int(manifest["rows"].sum()) == s2f["rows_in"]
          and s2f["rows_in"] - s2f["excluded_low_confidence"] == s2f["rows_out"]
          == s3f["fires_input"] == 1_246_402,
          f"manifest={int(manifest['rows'].sum()):,}, rows_in={s2f['rows_in']:,}, "
          f"low-confidence dropped={s2f['excluded_low_confidence']:,}, "
          f"rows_out={s2f['rows_out']:,}, stage3 input={s3f['fires_input']:,}")

    # ---- 7. figures -------------------------------------------------------
    figures = stage4.get("figures", [])
    problems = []
    for item in figures:
        p = Path(item["path"])
        size = png_size(p) if p.exists() else None
        if size is None or p.stat().st_size != item["bytes"] or min(size) < 300:
            problems.append(p.name)
    check("all four figures are real PNGs recorded in metrics.json",
          len(figures) == 4 and not problems,
          f"{len(figures)} figures, problems={problems}")
    expected_figs = {
        "stage4_monthly_fires.png", "stage4_monthly_pm25_by_city.png",
        "stage4_pm25_timeseries.png", "stage4_city_month_pm25_heatmap.png",
    }
    on_disk = {p.name for p in config.FIGURES_DIR.glob("stage4_*.png")}
    check("expected Stage 4 figure set is present", expected_figs <= on_disk,
          f"on disk={sorted(on_disk)}")

    # ---- 8. metrics payload consistency ----------------------------------
    check("metrics input / threshold / command recorded",
          stage4.get("input", {}).get("rows") == len(feat)
          and stage4.get("threshold", {}).get("pm25_standard_24h_ugm3") == STANDARD
          and stage4.get("command", "").endswith("--checkpoint descriptive"),
          f"rows={stage4.get('input', {}).get('rows')}, "
          f"threshold={stage4.get('threshold', {}).get('pm25_standard_24h_ugm3')}")
    out_rows = {Path(o["path"]).name: o["rows"] for o in stage4.get("outputs", [])}
    check("metrics output row counts match the CSVs",
          out_rows == {
              "monthly_fires.csv": len(mf), "yearly_fires_pm25.csv": len(ys),
              "monthly_pm25.csv": len(mp), "city_pm25_summary.csv": len(cs)},
          out_rows)
    coverage = pd.DataFrame(stage4.get("coverage", []))
    check("metrics coverage matches the feature table",
          len(coverage) == 6 and all(
              int(row.pm25_days) == int(feat[feat["City"] == row.City]["pm25_ugm3"].notna().sum())
              for row in coverage.itertuples()),
          coverage[["City", "pm25_days"]].to_dict(orient="records") if len(coverage) else "missing")

    passed = sum(1 for c in CHECKS if c["ok"])
    result = {
        "stage": "stage4_checkpoint1_descriptive",
        "checks": CHECKS,
        "passed": passed,
        "failed": len(CHECKS) - passed,
        "all_passed": passed == len(CHECKS),
    }
    out = config.RESULTS_DIR / "stage4_validation.json"
    backup = s4.backup_copy(out)
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    if backup:
        print(f"previous validation kept as {backup.name}")
    print(f"\n{passed}/{len(CHECKS)} checks passed -> {out}")
    return 0 if result["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
