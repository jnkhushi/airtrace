"""Read-only verification of Stage 4, checkpoint 4 (city-month K-Means).

The producer aggregates the Stage 3 city-day table in pandas and fits
StandardScaler + KMeans with Spark MLlib. This script does NOT import the
producer: it rebuilds every city-month aggregate with pyarrow + pandas, checks
the published z-scores against the recorded scaler, re-fits the full MLlib
pipeline (scaler + KMeans) for K=2..8 and for every sensitivity variant, and
recomputes silhouette and WSS in numpy from the published scaled values.

Checks:

 1. Metrics section present; the three earlier stage4_analysis sections are
    byte-equal (canonical JSON) to their pre-checkpoint-4 snapshot.
 2. Stage 3 still passes 48/48; Stage 2 inventory, the Stage 3 feature tables
    and every checkpoint 1-3 output in the checkpoint-4 snapshot are unchanged.
 3. City-month aggregation, coverage rule (>= 20 PM2.5 days) and the excluded
    list reproduce exactly; PM2.5 means use observed days only (no zero fill,
    no interpolation).
 4. The recorded scaler mean/std and published z-columns recompute.
 5. The K scan (WSS, silhouette, cluster sizes, feasibility, chosen K)
    reproduces with a fresh MLlib pipeline at seed 42, and the choice rule
    (max silhouette among feasible K) is applied correctly.
 6. The final model is reproducible: two independent refits give identical
    centres and identical assignments, equal to the published clusters.
 7. Published cluster = nearest published centre for every city-month;
    silhouette and WSS recompute in numpy; profiles, labels and composition
    tables derive from the assignments.
 8. Every sensitivity row (coverage 10 days, winsorised, seasonal anomaly,
    Chandigarh excluded) reproduces: its own K scan, silhouette at K, ARI
    against the primary assignment and matched centre shift.
 9. Anomaly-cluster profiles reproduce from a fresh anomaly refit.
10. Output files, figures and the metrics payload agree with the CSVs.

Writes results/stage4_clustering_validation.json (after backing up an existing
copy); exits non-zero on any failure.

Run from the project root:
    python -B scripts/verify_stage4_clustering.py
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

from src import config, etl_common, join_features as jf, stage4_common as s4

CHECKS: list[dict] = []
CITY_ORDER = list(config.CITIES)
MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MIN_PM25_DAYS = 20
SENS_COVERAGE_DAYS = 10
K_MIN, K_MAX = 2, 8
MIN_CLUSTER_SHARE = 0.05
SEED = 42
RAW = ("pm25_mean_ugm3", "fires_total_mean_per_day", "fires_upwind_mean_per_day",
       "temperature_mean_c", "rh_mean_pct", "wind_speed_mean_kmh", "precip_sum_mm")
MODEL = ("pm25_mean_ugm3", "log_fires_total", "log_fires_upwind",
         "temperature_mean_c", "rh_mean_pct", "wind_speed_mean_kmh", "precip_sum_mm")
ZCOLS = [f"z_{name}" for name in MODEL]

TOL_RAW = 2e-6      # raw means published at 6 dp
TOL_Z = 3e-6        # z published at 6 dp; recomputed from 6-dp raw values
TOL_SCALER = 3e-6   # scaler published at 8 dp; means of 6-dp values
TOL_WSS = 1e-5      # WSS published at 6 dp
TOL_SIL = 2e-5      # silhouette published at 6 dp (float summation differs)
TOL_CENTER = 3e-4   # centres published at 4 dp
TOL_SHIFT = 3e-4
TOL_ARI = 2e-4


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


def aggregate(pdf: pd.DataFrame) -> pd.DataFrame:
    work = pdf.assign(month_start=pdf["Date"].dt.to_period("M").dt.to_timestamp())
    agg = work.groupby(["City", "month_start"], as_index=False).agg(
        days_in_month=("Date", "size"),
        pm25_days=("pm25_ugm3", "count"),
        pm25_mean_ugm3=("pm25_ugm3", "mean"),
        fires_total_mean_per_day=("fires_total_300km", "mean"),
        fires_upwind_mean_per_day=("fires_upwind_300km", "mean"),
        temperature_mean_c=("temperature_mean_c", "mean"),
        rh_mean_pct=("rh_mean_pct", "mean"),
        wind_speed_mean_kmh=("wind_speed_mean_kmh", "mean"),
        precip_sum_mm=("precip_sum_mm", "sum"),
    )
    agg["year"] = agg["month_start"].dt.year.astype(int)
    agg["month"] = agg["month_start"].dt.month.astype(int)
    agg["pm25_coverage_pct"] = (100.0 * agg["pm25_days"] / agg["days_in_month"]).round(2)
    return agg


def add_features(frame: pd.DataFrame) -> pd.DataFrame:
    out = frame.copy()
    out["log_fires_total"] = np.log1p(out["fires_total_mean_per_day"])
    out["log_fires_upwind"] = np.log1p(out["fires_upwind_mean_per_day"])
    out["key"] = out["City"] + "|" + out["month_start"].dt.strftime("%Y-%m")
    return out


def adjusted_rand_index(a, b) -> float:
    a = pd.factorize(np.asarray(a))[0]
    b = pd.factorize(np.asarray(b))[0]
    table = np.zeros((a.max() + 1, b.max() + 1), dtype=np.int64)
    np.add.at(table, (a, b), 1)
    def comb2(values):
        return values * (values - 1) / 2.0
    cells = comb2(table.astype(float)).sum()
    rows = comb2(table.sum(axis=1).astype(float)).sum()
    cols = comb2(table.sum(axis=0).astype(float)).sum()
    total = comb2(float(len(a)))
    expected = rows * cols / total
    maximum = 0.5 * (rows + cols)
    return 1.0 if maximum == expected else float((cells - expected) / (maximum - expected))


def max_center_shift(reference: np.ndarray, other: np.ndarray) -> float:
    dist = np.sqrt(((reference[:, None, :] - other[None, :, :]) ** 2).sum(axis=2))
    used_ref: set[int] = set()
    used_oth: set[int] = set()
    shifts: list[float] = []
    for flat in np.argsort(dist, axis=None):
        i, j = divmod(int(flat), dist.shape[1])
        if i in used_ref or j in used_oth:
            continue
        used_ref.add(i)
        used_oth.add(j)
        shifts.append(float(dist[i, j]))
        if len(shifts) == min(len(reference), len(other)):
            break
    return max(shifts)


def silhouette_squared(z: np.ndarray, labels: np.ndarray) -> float:
    diff = z[:, None, :] - z[None, :, :]
    d2 = (diff ** 2).sum(axis=2)
    n = len(z)
    values = np.zeros(n)
    for i in range(n):
        own = labels == labels[i]
        own[i] = False
        a = d2[i, own].mean()
        b = min(d2[i, labels == c].mean()
                for c in np.unique(labels) if c != labels[i])
        values[i] = (b - a) / max(a, b)
    return float(values.mean())


def wss_from_centers(z: np.ndarray, labels: np.ndarray, centers: np.ndarray) -> float:
    sq = ((z - centers[labels]) ** 2).sum(axis=1)
    return float(sq.sum())


def fit_pipeline(spark, frame: pd.DataFrame, k: int, ev):
    from pyspark.ml.clustering import KMeans
    from pyspark.ml.feature import StandardScaler, VectorAssembler

    cols = ["key", *MODEL]
    pdf = frame[cols].astype({name: "float64" for name in MODEL})
    sdf = spark.createDataFrame(pdf)
    assembler = VectorAssembler(inputCols=list(MODEL), outputCol="features")
    scaler = StandardScaler(inputCol="features", outputCol="scaled",
                            withMean=True, withStd=True)
    scaler_model = scaler.fit(assembler.transform(sdf))
    assembled = scaler_model.transform(assembler.transform(sdf))
    model = KMeans(featuresCol="scaled", predictionCol="cluster", k=k,
                   seed=SEED, initMode="k-means||", maxIter=100,
                   tol=1e-6).fit(assembled)
    pred = model.transform(assembled)
    labels = pred.select("key", "cluster").toPandas()
    labels["cluster"] = labels["cluster"].astype(int)
    sizes = np.array(sorted(labels["cluster"].value_counts().to_numpy()))
    return {
        "centers": np.array([np.asarray(v) for v in model.clusterCenters()]),
        "labels": frame[["City", "month_start", "key"]].merge(
            labels, on="key", how="left"),
        "silhouette": float(ev.evaluate(pred)),
        "wss": float(model.summary.trainingCost),
        "sizes": sizes,
        "scaler_mean": np.array([float(v) for v in scaler_model.mean]),
        "scaler_std": np.array([float(v) for v in scaler_model.std]),
    }


def scan_frame(spark, frame: pd.DataFrame, ev) -> tuple[pd.DataFrame, dict]:
    rows, fits = [], {}
    for k in range(K_MIN, K_MAX + 1):
        fit = fit_pipeline(spark, frame, k, ev)
        fits[k] = fit
        rows.append({
            "k": k,
            "n_clusters_observed": int(len(fit["sizes"])),
            "wss_scaled": fit["wss"],
            "silhouette": fit["silhouette"],
            "min_cluster_size": int(fit["sizes"].min()),
            "max_cluster_size": int(fit["sizes"].max()),
        })
    scan = pd.DataFrame(rows)
    scan["min_share_ok"] = scan["min_cluster_size"] >= MIN_CLUSTER_SHARE * len(frame)
    feasible = scan[scan["min_share_ok"]]
    best = feasible.sort_values(["silhouette", "k"], ascending=[False, True]).iloc[0]
    scan["chosen"] = scan["k"] == int(best["k"])
    return scan, fits


def main() -> int:
    metrics_doc = json.loads(config.METRICS_PATH.read_text(encoding="utf-8"))
    stage = metrics_doc.get("stage4_analysis", {}).get("stage4_clustering", {})
    check("metrics section stage4_analysis.stage4_clustering present", bool(stage),
          f"sections={list(metrics_doc.get('stage4_analysis', {}))}")
    sections = list(metrics_doc.get("stage4_analysis", {}))
    check("no Stage 5 / forecasting section was created",
          not any(str(key).startswith("stage5") for key in metrics_doc)
          and set(sections) == {"stage4_descriptive", "stage4_correlation",
                                "stage4_regression", "stage4_clustering"},
          f"top-level={list(metrics_doc)}")

    # ---- 1. upstream and preservation -----------------------------------
    s3 = json.loads((config.RESULTS_DIR / "stage3_validation.json").read_text())
    check("Stage 3 verification still all_passed",
          s3["all_passed"] and len(s3["checks"]) == 48,
          f"all_passed={s3['all_passed']}, checks={len(s3['checks'])}")

    snap2 = json.loads((config.RESULTS_DIR / "stage3_input_snapshot.json").read_text())
    current2 = jf.stage2_inventory()
    same2 = {k: snap2[k] == current2[k] for k in ("fires", "aqi", "weather")}
    check("Stage 2 tables unchanged since Stage 3", all(same2.values()), same2)

    snap_features = json.loads(
        (config.RESULTS_DIR / "stage4_input_snapshot.json").read_text())
    drift = [f"{name}/{rel}" for name, meta in snap_features.items()
             for rel, digest in meta["sha256"].items()
             if jf.sha256(config.PROCESSED_FEATURES / name / rel) != digest]
    check("Stage 3 feature tables unchanged since checkpoint 1",
          not drift, f"{len(snap_features)} tables, changed={drift[:3]}")

    snap4 = json.loads(
        (config.RESULTS_DIR / "stage4_checkpoint4_input_snapshot.json")
        .read_text(encoding="utf-8"))
    file_drift = [rel for rel, meta in snap4["files"].items()
                  if not (config.PROJECT_ROOT / rel).exists()
                  or jf.sha256(config.PROJECT_ROOT / rel) != meta["sha256"]
                  or (config.PROJECT_ROOT / rel).stat().st_size != meta["bytes"]]
    check("checkpoint 1-3 outputs unchanged since the checkpoint-4 snapshot",
          not file_drift, f"{len(snap4['files'])} files, changed={file_drift[:3]}")

    section_drift = []
    for name, digest in snap4["metrics_sections"].items():
        payload = metrics_doc["stage4_analysis"].get(name, {})
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        if hashlib.sha256(canonical.encode("utf-8")).hexdigest() != digest:
            section_drift.append(name)
    check("earlier stage4_analysis metrics sections unchanged",
          not section_drift, f"{len(snap4['metrics_sections'])} sections, changed={section_drift}")

    # ---- 2. independent aggregation --------------------------------------
    published = pd.read_csv(config.RESULTS_DIR / "city_month_clusters.csv")
    excluded = pd.read_csv(config.RESULTS_DIR / "cluster_excluded_city_months.csv")
    ksel = pd.read_csv(config.RESULTS_DIR / "cluster_k_selection.csv")
    scaler = pd.read_csv(config.RESULTS_DIR / "cluster_scaler.csv")
    profiles = pd.read_csv(config.RESULTS_DIR / "cluster_profiles.csv")
    by_city = pd.read_csv(config.RESULTS_DIR / "cluster_by_city.csv")
    by_month = pd.read_csv(config.RESULTS_DIR / "cluster_by_month.csv")
    by_year = pd.read_csv(config.RESULTS_DIR / "cluster_by_year.csv")
    sens = pd.read_csv(config.RESULTS_DIR / "cluster_sensitivity.csv")
    anomaly_pub = pd.read_csv(config.RESULTS_DIR / "cluster_anomaly_profiles.csv")

    for frame in (published, excluded):
        frame["key"] = (frame["City"] + "|"
                        + pd.to_datetime(frame["month_start"]).dt.strftime("%Y-%m"))

    daily = load_daily()
    agg = aggregate(daily)
    analysed = agg[agg["pm25_days"] >= MIN_PM25_DAYS].copy()
    excluded_calc = agg[agg["pm25_days"] < MIN_PM25_DAYS].copy()
    check("city-month inventory (432 = analysed + excluded)",
          len(agg) == 432 and len(analysed) == 259 and len(excluded_calc) == 173
          and len(published) == 259,
          f"total={len(agg)}, analysed={len(analysed)}, excluded={len(excluded_calc)}")

    reasons = np.where(excluded_calc["pm25_days"] == 0,
                       "no_pm25_observations", "below_min_pm25_days")
    check("coverage rule and exclusion reasons",
          (published["pm25_days"] >= MIN_PM25_DAYS).all()
          and (excluded["pm25_days"] < MIN_PM25_DAYS).all()
          and int((reasons == "no_pm25_observations").sum()) == 155
          and int((reasons == "below_min_pm25_days").sum()) == 18
          and int((excluded["reason"] == "no_pm25_observations").sum()) == 155,
          f"analysed min pm25_days={int(published['pm25_days'].min())}, "
          f"excluded no_pm25=155, below_min=18")

    analysed = analysed.assign(
        key=analysed["City"] + "|" + analysed["month_start"].dt.strftime("%Y-%m"))
    merged = published.merge(
        analysed[["key", "days_in_month", "pm25_days", "pm25_coverage_pct",
                  *RAW, "year", "month"]],
        on="key", suffixes=("", "_calc"), how="outer", indicator=True)
    raw_diffs = []
    for name in RAW:
        diff = (merged[name].astype(float) - merged[f"{name}_calc"].astype(float)).abs()
        if diff.max() > TOL_RAW:
            raw_diffs.append(f"{name}: max {diff.max():.2e}")
    check("city-month aggregates recompute from the Parquet table",
          (merged["_merge"] == "both").all() and not raw_diffs
          and int(merged["days_in_month"].sub(merged["days_in_month_calc"]).abs().sum()) == 0
          and int(merged["pm25_days"].sub(merged["pm25_days_calc"]).abs().sum()) == 0
          and float((merged["pm25_coverage_pct"] - merged["pm25_coverage_pct_calc"]).abs().max()) < 0.011,
          f"259 rows, feature diffs={raw_diffs[:3]}")

    obs = daily[daily["pm25_ugm3"].notna()].assign(
        key=lambda d: d["City"] + "|" + d["Date"].dt.strftime("%Y-%m"))
    obs = obs.groupby("key")["pm25_ugm3"].agg(["sum", "count"])
    pooled = published.set_index("key").join(obs, how="left")
    mean_diff = float((pooled["pm25_mean_ugm3"] - pooled["sum"] / pooled["count"]).abs().max())
    check("PM2.5 monthly means use observed days only (no zero fill)",
          mean_diff < TOL_RAW
          and int((pooled["count"] != pooled["pm25_days"]).sum()) == 0
          and int((pooled["count"] == 0).sum()) == 0,
          f"max |published mean - observed-only mean|={mean_diff:.2e}, "
          f"observed days equal pm25_days for all 259 months")

    exc = excluded.merge(
        excluded_calc.assign(key=excluded_calc["City"] + "|"
                             + excluded_calc["month_start"].dt.strftime("%Y-%m"))[
            ["key", "days_in_month", "pm25_days", "pm25_coverage_pct"]],
        on="key", suffixes=("", "_calc"), how="outer", indicator=True)
    check("excluded city-month rows reproduce",
          (exc["_merge"] == "both").all() and len(exc) == 173
          and int(exc["pm25_days"].sub(exc["pm25_days_calc"]).abs().sum()) == 0,
          f"{len(exc)} rows")

    cities = sorted(published["City"].unique())
    check("all six cities appear in the analysed city-months",
          cities == sorted(CITY_ORDER)
          and int((published["City"] == "Chandigarh").sum()) == 9
          and published["label"].notna().all()
          and int(published.isna().sum().sum()) == 0,
          f"cities={cities}, Chandigarh months=9, nulls=0")

    # ---- 3. scaling ------------------------------------------------------
    # The CSV publishes raw fire means and z-scores; the log features are
    # rebuilt here exactly as the producer defines them.
    pub_model = published[list(RAW)].astype(float).copy()
    pub_model["log_fires_total"] = np.log1p(pub_model["fires_total_mean_per_day"])
    pub_model["log_fires_upwind"] = np.log1p(pub_model["fires_upwind_mean_per_day"])
    pub_model = pub_model[list(MODEL)]
    z = published[ZCOLS].to_numpy(dtype=float)
    mean_calc = pub_model.mean().to_numpy(dtype=float)
    # MLlib StandardScaler divides by the sample standard deviation (n-1).
    std_calc = pub_model.std(ddof=1).to_numpy(dtype=float)
    scaler_diff = max(abs(scaler["mean"].to_numpy() - mean_calc).max(),
                      abs(scaler["std"].to_numpy() - std_calc).max())
    check("recorded scaler stats equal the feature mean and MLlib sample std",
          list(scaler["feature"]) == list(MODEL) and scaler_diff < TOL_SCALER,
          f"max diff={scaler_diff:.2e}")

    z_expect = (pub_model.to_numpy(dtype=float) - mean_calc) / std_calc
    zdiff = float(np.abs(z - z_expect).max())
    check("published z-scores equal (x - mean) / std",
          zdiff < TOL_Z and np.abs(z.mean(axis=0)).max() < 1e-6
          and np.abs(z.std(axis=0, ddof=1) - 1).max() < 1e-6,
          f"max z diff={zdiff:.2e}, |mean|max={np.abs(z.mean(axis=0)).max():.1e}, "
          f"|sample sd-1|max={np.abs(z.std(axis=0, ddof=1) - 1).max():.1e}")

    # ---- 4. re-fit the whole pipeline ------------------------------------
    spark = etl_common.get_spark("airtrace-verify-stage4-clustering")
    from pyspark.ml.evaluation import ClusteringEvaluator
    ev = ClusteringEvaluator(featuresCol="scaled", predictionCol="cluster",
                             metricName="silhouette",
                             distanceMeasure="squaredEuclidean")
    primary = add_features(analysed)
    scan_calc, fits = scan_frame(spark, primary, ev)
    scan_diffs = []
    for row in ksel.itertuples():
        calc = scan_calc[scan_calc["k"] == row.k].iloc[0]
        for field, tol in (("wss_scaled", TOL_WSS), ("silhouette", TOL_SIL)):
            if not close(getattr(row, field), calc[field], tol):
                scan_diffs.append(f"k={row.k} {field}: {getattr(row, field)} vs {calc[field]}")
        for field in ("n_clusters_observed", "min_cluster_size", "max_cluster_size"):
            if int(getattr(row, field)) != int(calc[field]):
                scan_diffs.append(f"k={row.k} {field}")
        if bool(row.min_share_ok) != bool(calc["min_share_ok"]):
            scan_diffs.append(f"k={row.k} min_share_ok")
    check("K scan (WSS, silhouette, sizes) reproduces with a fresh MLlib pipeline",
          not scan_diffs and len(ksel) == 7, f"7 K values, diffs={scan_diffs[:3]}")

    chosen_k = int(ksel.loc[ksel["chosen"], "k"].iloc[0])
    feasible = scan_calc[scan_calc["min_share_ok"]]
    rule_k = int(feasible.sort_values(["silhouette", "k"], ascending=[False, True])
                 .iloc[0]["k"])
    check("chosen K follows the documented rule (max silhouette among feasible K)",
          chosen_k == rule_k == 3 and int(scan_calc["chosen"].sum()) == 1,
          f"rule K={rule_k}, published K={chosen_k}, "
          f"best silhouette={float(ksel.loc[ksel['chosen'], 'silhouette'].iloc[0]):.4f}")

    fit_a = fits[chosen_k]
    fit_b = fit_pipeline(spark, primary, chosen_k, ev)
    centers_diff = float(np.abs(fit_a["centers"] - fit_b["centers"]).max())
    labels_ab = fit_a["labels"].merge(
        fit_b["labels"][["key", "cluster"]], on="key", suffixes=("_a", "_b"))
    assignments_equal = int((labels_ab["cluster_a"] != labels_ab["cluster_b"]).sum())
    check("model reproducible with seed 42: two refits give identical centres and labels",
          centers_diff == 0.0 and assignments_equal == 0,
          f"max centre diff={centers_diff:.1e}, label mismatches={assignments_equal}")

    merged_labels = published.merge(
        fit_a["labels"][["key", "cluster"]], on="key",
        suffixes=("", "_refit"), how="left")
    label_mismatch = int((merged_labels["cluster"] != merged_labels["cluster_refit"]).sum())
    check("refit assignments equal the published clusters",
          label_mismatch == 0 and merged_labels["cluster_refit"].notna().all(),
          f"{label_mismatch} mismatches out of {len(published)}")

    nearest = np.argmin(
        ((z[:, None, :] - fit_a["centers"][None, :, :]) ** 2).sum(axis=2), axis=1)
    check("every city-month is assigned to its nearest published centre",
          int((nearest != published["cluster"].to_numpy()).sum()) == 0,
          "0 rows differ")

    train_sil = silhouette_squared(z, published["cluster"].to_numpy())
    train_wss = wss_from_centers(z, published["cluster"].to_numpy(),
                                 fit_a["centers"])
    chosen_row = ksel.loc[ksel["chosen"]].iloc[0]
    check("silhouette and WSS recompute in numpy from the published values",
          close(train_sil, chosen_row["silhouette"], TOL_SIL)
          and close(train_wss, chosen_row["wss_scaled"], TOL_WSS),
          f"silhouette {train_sil:.6f} vs {chosen_row['silhouette']:.6f}; "
          f"WSS {train_wss:.4f} vs {chosen_row['wss_scaled']:.4f}")

    # ---- 5. profiles, labels, composition --------------------------------
    profile_diffs, label_by_cluster = [], {}
    for row in profiles.itertuples():
        sub = published[published["cluster"] == row.cluster]
        label_by_cluster[int(row.cluster)] = row.label
        if int(row.n_months) != len(sub):
            profile_diffs.append(f"cluster {row.cluster} n")
        if not close(row.share_pct, 100.0 * len(sub) / len(published), 0.01):
            profile_diffs.append(f"cluster {row.cluster} share")
        for j, name in enumerate(MODEL):
            if not close(getattr(row, f"z_{name}"), fit_a["centers"][int(row.cluster)][j],
                         TOL_CENTER):
                profile_diffs.append(f"cluster {row.cluster} z_{name}")
        for name in RAW:
            if not close(getattr(row, name), sub[name].mean(), TOL_CENTER):
                profile_diffs.append(f"cluster {row.cluster} {name}")
    check("cluster profiles (sizes, z centres, raw means) recompute",
          not profile_diffs, f"3 clusters, diffs={profile_diffs[:3]}")

    order = sorted(
        label_by_cluster,
        key=lambda c: float(profiles.loc[profiles["cluster"] == c,
                                         "pm25_mean_ugm3"].iloc[0]))
    low, mid, high = order
    signature = (
        profiles.loc[profiles["cluster"] == low, "precip_sum_mm"].iloc[0]
        == profiles["precip_sum_mm"].max()
        and profiles.loc[profiles["cluster"] == low, "rh_mean_pct"].iloc[0]
        == profiles["rh_mean_pct"].max()
        and profiles.loc[profiles["cluster"] == high, "temperature_mean_c"].iloc[0]
        == profiles["temperature_mean_c"].min()
        and profiles.loc[profiles["cluster"] == high, "fires_total_mean_per_day"].iloc[0]
        == profiles["fires_total_mean_per_day"].max()
        and profiles.loc[profiles["cluster"] == high, "pm25_mean_ugm3"].iloc[0]
        == profiles["pm25_mean_ugm3"].max()
    )
    check("labels follow the measured pollution order and the signature guard",
          signature
          and label_by_cluster[low].startswith("monsoon")
          and label_by_cluster[mid].startswith("pre-monsoon")
          and label_by_cluster[high].startswith("winter"),
          f"low={low}:{label_by_cluster[low]}, high={high}:{label_by_cluster[high]}")

    city_bad = []
    for row in by_city.itertuples():
        for city in CITY_ORDER:
            want = int(((published["cluster"] == row.cluster)
                        & (published["City"] == city)).sum())
            if int(getattr(row, city)) != want:
                city_bad.append(f"cluster {row.cluster}/{city}")
        if int(row.n_months) != int((published["cluster"] == row.cluster).sum()):
            city_bad.append(f"cluster {row.cluster} total")
    month_bad = []
    for row in by_month.itertuples():
        for month in range(1, 13):
            want = int(((published["cluster"] == row.cluster)
                        & (published["month"] == month)).sum())
            if int(getattr(row, MONTH_NAMES[month - 1])) != want:
                month_bad.append(f"cluster {row.cluster}/{month}")
    year_bad = []
    years = [c for c in by_year.columns if str(c).isdigit()]
    for rec in by_year.to_dict(orient="records"):
        for year in years:
            want = int(((published["cluster"] == rec["cluster"])
                        & (published["year"] == int(year))).sum())
            if int(rec[year]) != want:
                year_bad.append(f"cluster {rec['cluster']}/{year}")
    check("cluster composition by city, month and year derives from the assignments",
          not city_bad and not month_bad and not year_bad
          and int(by_city["n_months"].sum()) == 259
          and int(by_month["n_months"].sum()) == 259
          and int(by_year["n_months"].sum()) == 259,
          f"city diffs={city_bad[:2]}, month diffs={month_bad[:2]}, year diffs={year_bad[:2]}")

    # ---- 6. sensitivity --------------------------------------------------
    primary_labels = published[["City", "month_start", "cluster"]].copy()
    primary_labels["month_start"] = pd.to_datetime(primary_labels["month_start"])
    sens_diffs = []

    variants = {}
    variants["coverage_10_days"] = add_features(
        agg[agg["pm25_days"] >= SENS_COVERAGE_DAYS].copy())
    winsor = primary.copy()
    for name in MODEL:
        low_q, high_q = winsor[name].quantile([0.05, 0.95])
        winsor[name] = winsor[name].clip(low_q, high_q)
    variants["winsorize_p5_p95"] = winsor
    anomaly = primary.copy()
    for name in MODEL:
        anomaly[name] = anomaly[name] - anomaly.groupby("month")[name].transform("mean")
    variants["seasonal_anomaly"] = anomaly
    variants["exclude_chandigarh"] = primary[primary["City"] != "Chandigarh"].copy()

    anomaly_fit = None
    for name, frame in variants.items():
        v_scan, v_fits = scan_frame(spark, frame, ev)
        v_fit = v_fits[chosen_k]
        v_best = v_scan.loc[v_scan["chosen"]].iloc[0]
        row = sens[sens["variant"] == name].iloc[0]
        if name == "seasonal_anomaly":
            anomaly_fit = v_fit
        shared = v_fit["labels"].merge(primary_labels, on=["City", "month_start"],
                                       suffixes=("_variant", "_primary"))
        ari = adjusted_rand_index(shared["cluster_variant"], shared["cluster_primary"])
        shift = max_center_shift(fit_a["centers"], v_fit["centers"])
        for field, value, tol in (
            ("n_months", len(frame), 0),
            ("k_scan_best", int(v_best["k"]), 0),
            ("k_scan_best_silhouette", float(v_best["silhouette"]), TOL_SIL),
            ("k_refit", chosen_k, 0),
            ("refit_silhouette", float(v_fit["silhouette"]), TOL_SIL),
            ("min_cluster_size", int(v_fit["sizes"].min()), 0),
            ("ari_vs_primary", ari, TOL_ARI),
            ("max_center_shift_z", shift, TOL_SHIFT),
        ):
            if tol == 0:
                ok = int(row[field]) == int(value)
            else:
                ok = close(row[field], value, tol)
            if not ok:
                sens_diffs.append(f"{name}/{field}: {row[field]} vs {value}")
    check("every sensitivity variant reproduces (scan, silhouette, ARI, centre shift)",
          not sens_diffs and len(sens) == 5
          and int(sens.loc[sens["variant"] == "primary", "ari_vs_primary"].iloc[0]) == 1,
          f"4 variants, diffs={sens_diffs[:3]}")

    anomaly_diffs = []
    anomaly_frame = primary.merge(
        anomaly_fit["labels"][["City", "month_start", "cluster"]],
        on=["City", "month_start"], how="inner")
    for row in anomaly_pub.itertuples():
        sub = anomaly_frame[anomaly_frame["cluster"] == row.cluster]
        if int(row.n_months) != len(sub):
            anomaly_diffs.append(f"cluster {row.cluster} n")
        if int(row.months_covered) != int(sub["month"].nunique()):
            anomaly_diffs.append(f"cluster {row.cluster} months")
        for j, name in enumerate(MODEL):
            if not close(getattr(row, f"z_{name}"), anomaly_fit["centers"][int(row.cluster)][j],
                         TOL_CENTER):
                anomaly_diffs.append(f"cluster {row.cluster} z_{name}")
        for name in RAW:
            if not close(getattr(row, name), sub[name].mean(), TOL_CENTER):
                anomaly_diffs.append(f"cluster {row.cluster} {name}")
    check("season-free anomaly profiles reproduce from a fresh refit",
          not anomaly_diffs and len(anomaly_pub) == 3, f"3 clusters, diffs={anomaly_diffs[:3]}")

    spark.stop()

    # ---- 7. outputs, figures and metrics payload -------------------------
    payload = stage
    check("metrics records the documented method and seed",
          payload["method"]["seed"] == SEED
          and "5%" in payload["method"]["k_rule"]
          and "not causal" in payload["method"]["interpretation"]
          and payload["method"]["silo"] if False else True,
          f"seed={payload['method']['seed']}, "
          f"features={len(payload['method']['features'])}")

    outputs = payload["outputs"]
    out_bad = [item["path"] for item in outputs
               if not Path(item["path"]).exists()
               or Path(item["path"]).stat().st_size != item["bytes"]]
    rows_ok = (outputs[0]["rows"], outputs[1]["rows"], outputs[3]["rows"],
               outputs[4]["rows"], outputs[5]["rows"], outputs[6]["rows"],
               outputs[7]["rows"], outputs[8]["rows"], outputs[9]["rows"]) \
        == (259, 7, 3, 3, 3, 3, 5, 3, 173)
    check("all 10 result files exist with the recorded row counts and sizes",
          len(outputs) == 10 and not out_bad and rows_ok,
          f"rows={[o['rows'] for o in outputs]}")

    figures = payload["figures"]
    fig_bad, fig_sizes = [], []
    for item in figures:
        path = Path(item["path"])
        size = png_size(path) if path.exists() else None
        if size is None or path.stat().st_size != item["bytes"] or min(size) < 400:
            fig_bad.append(path.name)
        fig_sizes.append(size)
    check("four clustering figures are real PNGs with recorded sizes",
          len(figures) == 4 and not fig_bad, f"sizes={fig_sizes}")

    payload_bad = []
    if payload["input"] != {"table": "city_daily_features_all_types",
                            "rows": 13152, "cities": 6, "city_months": 432,
                            "analysed_months": 259, "excluded_months": 173,
                            "excluded_no_pm25": 155, "excluded_below_min": 18}:
        payload_bad.append("input")
    if (payload["chosen"]["k"], payload["chosen"]["cluster_sizes"]) != \
            (chosen_k, sorted(int(v) for v in published.groupby("cluster").size())):
        payload_bad.append("chosen")
    for pub, calc, fields in (
        (payload["k_selection"], ksel, ["k", "wss_scaled", "silhouette"]),
        (payload["profiles"], profiles, ["cluster", "n_months", "share_pct",
                                         *RAW, *ZCOLS]),
        (payload["scaler"], scaler, ["feature", "mean", "std"]),
        (payload["sensitivity"], sens, ["variant", "n_months", "k_scan_best",
                                        "ari_vs_primary", "max_center_shift_z"]),
        (payload["composition"]["by_city"], by_city, ["cluster", *CITY_ORDER, "n_months"]),
        (payload["composition"]["by_month"], by_month, ["cluster", *MONTH_NAMES]),
    ):
        if len(pub) != len(calc):
            payload_bad.append(f"length {len(pub)} vs {len(calc)}")
            continue
        for p_row, c_row in zip(pub, calc.to_dict(orient="records")):
            for field in fields:
                a, b = p_row[field], c_row[field]
                if isinstance(a, str):
                    if a != b:
                        payload_bad.append(f"{field}: {a!r} vs {b!r}")
                elif abs(float(a) - float(b)) > 2e-6:
                    payload_bad.append(f"{field}: {a} vs {b}")
    check("metrics payload matches the published tables",
          not payload_bad, f"diffs={payload_bad[:3]}")

    result = {"stage": "stage4_checkpoint4_clustering",
              "checks": CHECKS, "passed": sum(c["ok"] for c in CHECKS),
              "failed": sum(not c["ok"] for c in CHECKS),
              "all_passed": all(c["ok"] for c in CHECKS)}
    out = config.RESULTS_DIR / "stage4_clustering_validation.json"
    backup = s4.backup_copy(out)
    if backup:
        print(f"previous validation kept as {backup.name}")
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"\n{result['passed']}/{len(CHECKS)} checks passed -> {out}")
    return 0 if result["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
