"""Stage 4 Checkpoint 4 - city-month K-Means profiles (descriptive).

Unit of analysis: one row per city x calendar month, built from the Stage 3
city-day feature table. A month enters the analysis only when PM2.5 was
observed on at least 20 of its days; the monthly PM2.5 mean is computed over
the observed days only, so a missing reading is never treated as zero and no
value is interpolated. Fire and weather aggregates use every day of the month,
because those archives are complete: fires come from the full FIRMS inventory
(a zero count is a measured zero) and the Open-Meteo grid supplies a value for
every day.

Features (seven, all measured):
    pm25_mean_ugm3          mean of the observed daily PM2.5 values
    log_fires_total         log1p(mean daily detections within 300 km)
    log_fires_upwind        log1p(mean daily upwind detections, +/-45 deg)
    temperature_mean_c      monthly mean of daily means
    rh_mean_pct             monthly mean of daily means
    wind_speed_mean_kmh     monthly mean of daily means
    precip_sum_mm           monthly total (mm)

The two fire means are log1p-transformed because daily fire counts are
zero-inflated and heavy-tailed: November city-months reach more than 1,600
detections per day, two orders of magnitude above monsoon months, and an
untransformed z-score would let a few months dictate the partition. Features
are then standardised (MLlib StandardScaler, withMean/withStd) and K-Means is
fitted with Spark MLlib and seed 42.

K is chosen, not assumed: K=2..8 are fitted, and the largest mean silhouette
(ClusteringEvaluator, squared Euclidean) is selected among K whose smallest
cluster holds at least 5% of the city-months. The elbow (within-cluster sum of
squares) is reported alongside.

Cluster labels describe the measured centres; they are not mechanisms. They
are attached after inspecting the fitted centres, by ordering clusters on
measured mean PM2.5, and a signature guard aborts the run if the measured
centres no longer satisfy the described pattern (for example the lowest-PM
cluster not having the highest precipitation), so a changed input cannot keep
a stale label.

Sensitivity runs, all in cluster_sensitivity.csv: a 10-day coverage threshold;
winsorising every feature at its 5th/95th percentile; seasonally adjusted
anomalies (each feature minus the all-city mean for that calendar month) to
test whether the clusters are more than the seasonal cycle; and dropping
Chandigarh, whose record covers only nine analysable months. Agreement with
the primary assignment is measured by the adjusted Rand index (ARI).

Clustering finds months with similar measured profiles; it does not identify
causes. Nothing here is used for forecasting.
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
from pyspark.ml.clustering import KMeans
from pyspark.ml.evaluation import ClusteringEvaluator
from pyspark.ml.feature import StandardScaler, VectorAssembler

from src import config, etl_common, stage4_common as s4

CITY_ORDER = list(config.CITIES)
MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

MIN_PM25_DAYS = 20          # a monthly mean needs most of its days
SENS_COVERAGE_DAYS = 10     # coverage sensitivity
K_MIN, K_MAX = 2, 8
MIN_CLUSTER_SHARE = 0.05    # feasibility rule for the K choice
SEED = config.RANDOM_SEED   # 42
KM_MAX_ITER = 100
KM_TOL = 1e-6

RAW_FEATURES = (
    "pm25_mean_ugm3",
    "fires_total_mean_per_day",
    "fires_upwind_mean_per_day",
    "temperature_mean_c",
    "rh_mean_pct",
    "wind_speed_mean_kmh",
    "precip_sum_mm",
)
MODEL_FEATURES = (
    "pm25_mean_ugm3",
    "log_fires_total",
    "log_fires_upwind",
    "temperature_mean_c",
    "rh_mean_pct",
    "wind_speed_mean_kmh",
    "precip_sum_mm",
)
FEATURE_LABELS = (
    "PM2.5 mean",
    "log fires total",
    "log upwind fires",
    "temperature",
    "RH",
    "wind speed",
    "precipitation",
)

LABEL_LOW = "monsoon: low pollution"
LABEL_MID = "pre-monsoon: warm, dry, high fire"
LABEL_HIGH = "winter: severe pollution, high fire"
CLUSTER_COLORS = {
    LABEL_LOW: "#2166ac",
    LABEL_MID: "#e08214",
    LABEL_HIGH: "#b2182b",
}
CITY_MARKERS = {
    "Delhi": "o",
    "Gurugram": "s",
    "Amritsar": "^",
    "Chandigarh": "D",
    "Jaipur": "v",
    "Lucknow": "P",
}


def city_month_table(pdf: pd.DataFrame) -> pd.DataFrame:
    """One row per city-month; PM2.5 only from observed days."""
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
    agg["pm25_coverage_pct"] = (
        100.0 * agg["pm25_days"] / agg["days_in_month"]).round(2)
    return agg.sort_values(["City", "month_start"], ignore_index=True)


def split_coverage(agg: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    analysed = agg[agg["pm25_days"] >= MIN_PM25_DAYS].copy()
    excluded = agg[agg["pm25_days"] < MIN_PM25_DAYS].copy()
    excluded["reason"] = np.where(
        excluded["pm25_days"] == 0, "no_pm25_observations", "below_min_pm25_days")
    if analysed[list(RAW_FEATURES)].isna().any().any():
        raise SystemExit("analysed city-months have missing clustering features")
    return (analysed.sort_values(["City", "month_start"], ignore_index=True),
            excluded.sort_values(["City", "month_start"], ignore_index=True))


def add_model_features(frame: pd.DataFrame) -> pd.DataFrame:
    out = frame.copy()
    out["log_fires_total"] = np.log1p(out["fires_total_mean_per_day"])
    out["log_fires_upwind"] = np.log1p(out["fires_upwind_mean_per_day"])
    out["key"] = out["City"] + "|" + out["month_start"].dt.strftime("%Y-%m")
    if out["key"].duplicated().any():
        raise SystemExit("duplicate city-month keys")
    for name in MODEL_FEATURES:
        if not np.isfinite(out[name].to_numpy(dtype=float)).all():
            raise SystemExit(f"non-finite model feature {name}")
    return out


def to_spark(spark, frame: pd.DataFrame):
    cols = ["key", *MODEL_FEATURES]
    pdf = frame[cols].astype({name: "float64" for name in MODEL_FEATURES})
    return spark.createDataFrame(pdf)


def fit_scaler(spark, frame: pd.DataFrame):
    assembler = VectorAssembler(inputCols=list(MODEL_FEATURES),
                                outputCol="features")
    scaler = StandardScaler(inputCol="features", outputCol="scaled",
                            withMean=True, withStd=True)
    model = scaler.fit(assembler.transform(to_spark(spark, frame)))
    return assembler, model


def assemble(sdf, assembler, scaler_model):
    return scaler_model.transform(assembler.transform(sdf))


def fit_kmeans(assembled, k: int):
    return KMeans(featuresCol="scaled", predictionCol="cluster", k=k,
                  seed=SEED, initMode="k-means||",
                  maxIter=KM_MAX_ITER, tol=KM_TOL).fit(assembled)


def make_evaluator() -> ClusteringEvaluator:
    return ClusteringEvaluator(featuresCol="scaled", predictionCol="cluster",
                               metricName="silhouette",
                               distanceMeasure="squaredEuclidean")


def k_scan(assembled, n_rows: int, ev: ClusteringEvaluator) -> pd.DataFrame:
    rows = []
    for k in range(K_MIN, K_MAX + 1):
        model = fit_kmeans(assembled, k)
        pred = model.transform(assembled)
        sizes = np.array(sorted(
            pred.groupBy("cluster").count().toPandas()["count"].astype(int)))
        rows.append({
            "k": k,
            "n_clusters_observed": int(len(sizes)),
            "wss_scaled": float(model.summary.trainingCost),
            "silhouette": float(ev.evaluate(pred)),
            "min_cluster_size": int(sizes.min()),
            "max_cluster_size": int(sizes.max()),
        })
    scan = pd.DataFrame(rows)
    scan["min_share_ok"] = scan["min_cluster_size"] >= MIN_CLUSTER_SHARE * n_rows
    feasible = scan[scan["min_share_ok"]]
    if feasible.empty:
        raise SystemExit("no K satisfies the minimum cluster-share rule")
    best = feasible.sort_values(["silhouette", "k"], ascending=[False, True]).iloc[0]
    scan["chosen"] = scan["k"] == int(best["k"])
    return scan


def assign_labels(profiles: pd.DataFrame) -> dict[int, str]:
    """Label the three measured groups; abort if the signature has changed."""
    by = {int(row.cluster): row for _, row in profiles.iterrows()}
    if len(by) != 3:
        raise SystemExit(f"labels describe the inspected 3-cluster structure, got {len(by)}")
    order = sorted(by, key=lambda c: by[c]["pm25_mean_ugm3"])
    low, mid, high = order
    fires = [by[c]["fires_total_mean_per_day"] for c in by]
    precip = [by[c]["precip_sum_mm"] for c in by]
    rh = [by[c]["rh_mean_pct"] for c in by]
    temp = [by[c]["temperature_mean_c"] for c in by]
    ok = (
        by[low]["precip_sum_mm"] == max(precip)
        and by[low]["rh_mean_pct"] == max(rh)
        and by[low]["fires_total_mean_per_day"] == min(fires)
        and by[high]["temperature_mean_c"] == min(temp)
        and by[high]["fires_total_mean_per_day"] == max(fires)
    )
    if not ok:
        raise SystemExit("cluster centres no longer match the inspected labels; "
                         "re-inspect the centres before labelling")
    return {low: LABEL_LOW, mid: LABEL_MID, high: LABEL_HIGH}


def build_profiles(frame: pd.DataFrame, centers: np.ndarray) -> pd.DataFrame:
    rows = []
    for cluster, sub in frame.groupby("cluster"):
        row = {
            "cluster": int(cluster),
            "n_months": int(len(sub)),
            "share_pct": round(100.0 * len(sub) / len(frame), 2),
        }
        for j, name in enumerate(MODEL_FEATURES):
            row[f"z_{name}"] = round(float(centers[int(cluster)][j]), 4)
        for name in RAW_FEATURES:
            row[name] = round(float(sub[name].mean()), 4)
        rows.append(row)
    profiles = pd.DataFrame(rows).sort_values("pm25_mean_ugm3").reset_index(drop=True)
    labels = assign_labels(profiles)
    profiles.insert(1, "label", profiles["cluster"].map(labels))
    return profiles


def composition(frame: pd.DataFrame, profiles: pd.DataFrame) -> dict[str, pd.DataFrame]:
    order = [int(c) for c in profiles["cluster"]]
    labels = {int(c): l for c, l in zip(profiles["cluster"], profiles["label"])}
    by_city = pd.DataFrame([{
        "cluster": c,
        "label": labels[c],
        **{city: int(((frame["cluster"] == c) & (frame["City"] == city)).sum())
           for city in CITY_ORDER},
        "n_months": int((frame["cluster"] == c).sum()),
    } for c in order])
    by_month = pd.DataFrame([{
        "cluster": c,
        "label": labels[c],
        **{MONTH_NAMES[m - 1]: int(((frame["cluster"] == c) & (frame["month"] == m)).sum())
           for m in range(1, 13)},
        "n_months": int((frame["cluster"] == c).sum()),
    } for c in order])
    years = sorted(int(y) for y in frame["year"].unique())
    by_year = pd.DataFrame([{
        "cluster": c,
        "label": labels[c],
        **{str(y): int(((frame["cluster"] == c) & (frame["year"] == y)).sum())
           for y in years},
        "n_months": int((frame["cluster"] == c).sum()),
    } for c in order])
    return {"by_city": by_city, "by_month": by_month, "by_year": by_year}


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
    """Largest nearest-matching centre distance in z units (permutation-free)."""
    reference = np.asarray(reference, dtype=float)
    other = np.asarray(other, dtype=float)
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
    return max(shifts) if shifts else float("nan")


def fit_variant(spark, frame: pd.DataFrame, k: int, ev: ClusteringEvaluator) -> dict:
    assembler, scaler_model = fit_scaler(spark, frame)
    assembled = assemble(to_spark(spark, frame), assembler, scaler_model)
    model = fit_kmeans(assembled, k)
    pred = model.transform(assembled)
    assignment = pred.select("key", "cluster").toPandas()
    assignment["cluster"] = assignment["cluster"].astype(int)
    labels = frame[["City", "month_start", "key"]].merge(
        assignment, on="key", how="left")
    if labels["cluster"].isna().any():
        raise SystemExit("a city-month did not receive a cluster label")
    centers = np.array([np.asarray(vector) for vector in model.clusterCenters()])
    return {
        "labels": labels[["City", "month_start", "cluster"]],
        "centers": centers,
        "silhouette": float(ev.evaluate(pred)),
        "min_size": int(pred.groupBy("cluster").count().toPandas()["count"].min()),
    }


def records(df: pd.DataFrame) -> list[dict]:
    return json.loads(df.to_json(orient="records"))


def figure_k_selection(scan: pd.DataFrame, chosen_k: int):
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))
    bad = scan[~scan["min_share_ok"]]
    axes[0].plot(scan["k"], scan["wss_scaled"], marker="o", ms=4,
                 color="#2166ac", lw=1.4)
    axes[0].plot(bad["k"], bad["wss_scaled"], ls="none", marker="o", ms=6,
                 mfc="none", mec="#2166ac", label="smallest cluster < 5%")
    axes[0].axvline(chosen_k, color="#b2182b", ls="--", lw=1)
    axes[0].set_title("Elbow: within-cluster sum of squares")
    axes[0].set_xlabel("K")
    axes[0].set_ylabel("WSS on standardised features")
    axes[0].set_xticks(range(K_MIN, K_MAX + 1))
    axes[0].grid(alpha=0.3)
    axes[0].legend(fontsize=8, frameon=False)

    axes[1].plot(scan["k"], scan["silhouette"], marker="o", ms=4,
                 color="#b2182b", lw=1.4)
    best = scan.loc[scan["chosen"]].iloc[0]
    axes[1].plot(best["k"], best["silhouette"], marker="*", ms=14,
                 color="#b2182b")
    axes[1].annotate(f"K={int(best['k'])}, silhouette={best['silhouette']:.3f}",
                     xy=(best["k"], best["silhouette"]),
                     xytext=(12, -22), textcoords="offset points", fontsize=8,
                     arrowprops={"arrowstyle": "-", "lw": 0.6, "color": "0.3"})
    axes[1].set_title("Mean silhouette (squared Euclidean)")
    axes[1].set_xlabel("K")
    axes[1].set_ylabel("silhouette")
    axes[1].set_xticks(range(K_MIN, K_MAX + 1))
    axes[1].grid(alpha=0.3)
    fig.suptitle("K choice: silhouette among K with every cluster >= 5% of months")
    fig.tight_layout()
    return fig


def figure_profiles(profiles: pd.DataFrame):
    matrix = profiles[[f"z_{name}" for name in MODEL_FEATURES]].to_numpy(dtype=float)
    limit = max(1.5, float(np.abs(matrix).max()))
    fig, ax = plt.subplots(figsize=(10, 3.6))
    im = ax.imshow(matrix, aspect="auto", cmap="RdBu_r", vmin=-limit, vmax=limit)
    ax.set_xticks(range(len(FEATURE_LABELS)))
    ax.set_xticklabels(FEATURE_LABELS, rotation=25, ha="right", fontsize=8)
    ax.set_yticks(range(len(profiles)))
    ax.set_yticklabels(
        [f"{row.label}\n(n={row.n_months})" for row in profiles.itertuples()],
        fontsize=8)
    for i in range(matrix.shape[0]):
        for j in range(matrix.shape[1]):
            ax.text(j, i, f"{matrix[i, j]:+.2f}", ha="center", va="center",
                    fontsize=8,
                    color="white" if abs(matrix[i, j]) > 0.6 * limit else "black")
    fig.colorbar(im, ax=ax, label="cluster centre (z units)")
    ax.set_title("Cluster profiles: standardised centres (positive = above the six-city mean)")
    fig.tight_layout()
    return fig


def figure_scatter(frame: pd.DataFrame, profiles: pd.DataFrame):
    colors = {int(c): CLUSTER_COLORS[l]
              for c, l in zip(profiles["cluster"], profiles["label"])}
    fig, ax = plt.subplots(figsize=(9, 5))
    for cluster, color in colors.items():
        for city, marker in CITY_MARKERS.items():
            sub = frame[(frame["cluster"] == cluster) & (frame["City"] == city)]
            if sub.empty:
                continue
            ax.scatter(sub["fires_total_mean_per_day"], sub["pm25_mean_ugm3"],
                       s=42, marker=marker, color=color, edgecolor="white",
                       linewidth=0.6, zorder=3)
    ax.set_xscale("log")
    ax.axhline(config.PM25_STANDARD_24H_UGM3, color="black", lw=1, ls="--",
               label=f"CPCB 24-h standard ({config.PM25_STANDARD_24H_UGM3:g} ug/m3)")
    ax.set_xlabel("monthly mean fire detections per day within 300 km (log scale)")
    ax.set_ylabel("monthly mean PM2.5 (ug/m3)")
    ax.set_title("City-month clusters: pollution vs fire activity")
    ax.grid(alpha=0.3)
    cluster_handles = [Patch(color=CLUSTER_COLORS[l], label=l)
                       for l in profiles["label"]]
    city_handles = [Line2D([], [], ls="none", marker=m, color="0.3",
                           markersize=6, label=city)
                    for city, m in CITY_MARKERS.items()]
    first = ax.legend(handles=cluster_handles, fontsize=7, frameon=False,
                      loc="upper left", title="cluster", title_fontsize=7)
    ax.add_artist(first)
    ax.legend(handles=city_handles, fontsize=7, frameon=False,
              loc="lower right", title="city", title_fontsize=7, ncol=2)
    fig.tight_layout()
    return fig


def figure_composition(by_month: pd.DataFrame, by_city: pd.DataFrame,
                       profiles: pd.DataFrame):
    colors = {l: CLUSTER_COLORS[l] for l in profiles["label"]}
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.4))
    bottom = np.zeros(12)
    for row in by_month.itertuples():
        values = np.array([getattr(row, name) for name in MONTH_NAMES])
        axes[0].bar(range(1, 13), values, bottom=bottom,
                    color=colors[row.label], label=row.label, width=0.82)
        bottom += values
    axes[0].set_xticks(range(1, 13))
    axes[0].set_xticklabels(MONTH_NAMES, fontsize=8)
    axes[0].set_ylim(0, bottom.max() * 1.08)
    axes[0].set_xlabel("calendar month")
    axes[0].set_ylabel("city-months")
    axes[0].set_title("Cluster membership by calendar month")
    axes[0].legend(fontsize=7, frameon=False)
    axes[0].grid(alpha=0.25, axis="y")

    bottom = np.zeros(len(CITY_ORDER))
    for row in by_city.itertuples():
        values = np.array([getattr(row, city) for city in CITY_ORDER])
        axes[1].bar(range(len(CITY_ORDER)), values, bottom=bottom,
                    color=colors[row.label], width=0.7)
        bottom += values
    axes[1].set_xticks(range(len(CITY_ORDER)))
    axes[1].set_xticklabels(CITY_ORDER, rotation=20, ha="right", fontsize=8)
    axes[1].set_ylim(0, bottom.max() * 1.08)
    axes[1].set_ylabel("city-months")
    axes[1].set_title("Cluster membership by city")
    axes[1].grid(alpha=0.25, axis="y")
    fig.suptitle(f"Cluster composition, {len(by_city)} clusters, "
                 f"{int(by_city['n_months'].sum())} city-months")
    fig.tight_layout()
    return fig


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    started = time.time()

    spark = etl_common.get_spark("airtrace-stage4-clustering")
    pdf = s4.daily_pandas(spark)
    total_days = len(pdf)
    total_cities = int(pdf["City"].nunique())
    agg = city_month_table(pdf)
    analysed, excluded = split_coverage(agg)
    primary = add_model_features(analysed)
    print(f"input: {total_days:,} city-days, {total_cities} cities, "
          f"{pdf['Date'].min().date()}..{pdf['Date'].max().date()}")
    print(f"city-months: {len(agg)} total -> {len(analysed)} analysed "
          f"(>= {MIN_PM25_DAYS} PM2.5 days), {len(excluded)} excluded")

    assembler, scaler_model = fit_scaler(spark, primary)
    assembled = assemble(to_spark(spark, primary), assembler, scaler_model)
    ev = make_evaluator()
    scan = k_scan(assembled, len(primary), ev)
    chosen = scan.loc[scan["chosen"]].iloc[0]
    chosen_k = int(chosen["k"])
    print("\nK selection (silhouette among K with every cluster >= "
          f"{MIN_CLUSTER_SHARE:.0%} of months):")
    print(scan.to_string(index=False, float_format=lambda v: f"{v:.4f}"))
    print(f"chosen K={chosen_k} (silhouette {chosen['silhouette']:.4f}, "
          f"WSS {chosen['wss_scaled']:.1f})")

    model = fit_kmeans(assembled, chosen_k)
    pred = model.transform(assembled)
    silhouette = float(ev.evaluate(pred))
    final_wss = float(model.summary.trainingCost)
    centers = np.array([np.asarray(v) for v in model.clusterCenters()])

    assignment = pred.select("key", "cluster").toPandas()
    assignment["cluster"] = assignment["cluster"].astype(int)
    labelled = primary.merge(assignment, on="key", how="left")
    if labelled["cluster"].isna().any():
        raise SystemExit("a city-month did not receive a cluster label")

    # Publish z from the scaler's own mean/std, and prove they equal the
    # vectors K-Means actually saw (catches any accidental mis-ordering).
    scaler_mean = np.array([float(v) for v in scaler_model.mean])
    scaler_std = np.array([float(v) for v in scaler_model.std])
    for j, name in enumerate(MODEL_FEATURES):
        labelled[f"z_{name}"] = (labelled[name] - scaler_mean[j]) / scaler_std[j]
    spark_scaled = pred.select("key", "scaled").toPandas()
    spark_scaled["vector"] = [np.asarray(v) for v in spark_scaled["scaled"]]
    check = labelled[["key", *[f"z_{n}" for n in MODEL_FEATURES]]].merge(
        spark_scaled[["key", "vector"]], on="key", how="inner")
    diff = float(np.abs(check[[f"z_{n}" for n in MODEL_FEATURES]].to_numpy(float)
                          - np.vstack(check["vector"].to_list())).max())
    if diff > 1e-9:
        raise SystemExit(f"published z differs from the K-Means vectors ({diff:.2e})")

    profiles = build_profiles(labelled, centers)
    labels = {int(c): l for c, l in zip(profiles["cluster"], profiles["label"])}
    labelled["label"] = labelled["cluster"].map(labels)
    print("\ncluster profiles (raw means of the city-months in each cluster):")
    show = profiles[["cluster", "label", "n_months", "share_pct",
                     *RAW_FEATURES]]
    print(show.to_string(index=False, float_format=lambda v: f"{v:.3f}"))

    comp = composition(labelled, profiles)
    print("\ncluster x city:")
    print(comp["by_city"].to_string(index=False))
    print("\ncluster x calendar month:")
    print(comp["by_month"][["cluster", "label", *MONTH_NAMES]].to_string(index=False))

    # ---- sensitivity -----------------------------------------------------
    sens_rows = [{
        "variant": "primary",
        "detail": f">= {MIN_PM25_DAYS} PM2.5 days; K chosen by the silhouette rule",
        "n_months": int(len(primary)),
        "k_scan_best": chosen_k,
        "k_scan_best_silhouette": round(float(chosen["silhouette"]), 6),
        "k_refit": chosen_k,
        "refit_silhouette": round(silhouette, 6),
        "min_cluster_size": int(chosen["min_cluster_size"]),
        "ari_vs_primary": 1.0,
        "max_center_shift_z": 0.0,
        "note": "reference partition",
    }]

    def run_variant(name: str, detail: str, frame: pd.DataFrame) -> dict:
        v_assembler, v_scaler = fit_scaler(spark, frame)
        v_assembled = assemble(to_spark(spark, frame), v_assembler, v_scaler)
        v_scan = k_scan(v_assembled, len(frame), ev)
        v_best = v_scan.loc[v_scan["chosen"]].iloc[0]
        fit = fit_variant(spark, frame, chosen_k, ev)
        shared = fit["labels"].merge(
            labelled[["City", "month_start", "cluster"]],
            on=["City", "month_start"], suffixes=("_variant", "_primary"))
        sens_rows.append({
            "variant": name,
            "detail": detail,
            "n_months": int(len(frame)),
            "k_scan_best": int(v_best["k"]),
            "k_scan_best_silhouette": round(float(v_best["silhouette"]), 6),
            "k_refit": chosen_k,
            "refit_silhouette": round(float(fit["silhouette"]), 6),
            "min_cluster_size": int(fit["min_size"]),
            "ari_vs_primary": round(adjusted_rand_index(
                shared["cluster_variant"], shared["cluster_primary"]), 4),
            "max_center_shift_z": round(
                max_center_shift(centers, fit["centers"]), 4),
            "note": f"ARI on {len(shared)} shared city-months at K={chosen_k}",
        })
        return fit

    raw_cols = ["City", "month_start", "year", "month", "days_in_month",
                "pm25_days", "pm25_coverage_pct", *RAW_FEATURES]
    looser = add_model_features(agg[agg["pm25_days"] >= SENS_COVERAGE_DAYS][raw_cols])
    run_variant("coverage_10_days",
                f">= {SENS_COVERAGE_DAYS} PM2.5 days (sparse months included)",
                looser)

    winsor = primary.copy()
    for name in MODEL_FEATURES:
        low, high = winsor[name].quantile([0.05, 0.95])
        winsor[name] = winsor[name].clip(low, high)
    run_variant("winsorize_p5_p95",
                "every feature clipped at its 5th/95th percentile",
                winsor)

    anomaly = primary.copy()
    for name in MODEL_FEATURES:
        anomaly[name] = anomaly[name] - anomaly.groupby("month")[name].transform("mean")
    anomaly_fit = run_variant(
        "seasonal_anomaly",
        "each feature minus the all-city mean for that calendar month",
        anomaly)

    no_chandigarh = add_model_features(
        primary[primary["City"] != "Chandigarh"][raw_cols])
    run_variant("exclude_chandigarh",
                "Chandigarh dropped (nine analysable months)",
                no_chandigarh)

    sensitivity_df = pd.DataFrame(sens_rows)
    print("\nsensitivity (ARI vs the primary assignment):")
    print(sensitivity_df[["variant", "n_months", "k_scan_best",
                          "refit_silhouette", "ari_vs_primary",
                          "max_center_shift_z"]].to_string(
                              index=False, float_format=lambda v: f"{v:.4f}"))

    anomaly_frame = primary.merge(anomaly_fit["labels"], on=["City", "month_start"],
                                  how="inner")
    anomaly_profiles = []
    for cluster, sub in anomaly_frame.groupby("cluster"):
        row = {"cluster": int(cluster), "n_months": int(len(sub)),
               "months_covered": int(sub["month"].nunique())}
        for j, name in enumerate(MODEL_FEATURES):
            row[f"z_{name}"] = round(float(anomaly_fit["centers"][int(cluster)][j]), 4)
        for name in RAW_FEATURES:
            row[name] = round(float(sub[name].mean()), 4)
        anomaly_profiles.append(row)
    anomaly_profiles_df = pd.DataFrame(anomaly_profiles)
    print("\nseason-free anomaly clusters (K=3): centres and raw means")
    print(anomaly_profiles_df.to_string(index=False, float_format=lambda v: f"{v:.2f}"))
    spark.stop()

    # ---- publish ---------------------------------------------------------
    scaler_df = pd.DataFrame({
        "feature": list(MODEL_FEATURES),
        "mean": [round(float(v), 8) for v in scaler_mean],
        "std": [round(float(v), 8) for v in scaler_std],
    })

    published = labelled[[
        "City", "month_start", "year", "month", "days_in_month", "pm25_days",
        "pm25_coverage_pct", *RAW_FEATURES,
        *[f"z_{n}" for n in MODEL_FEATURES], "cluster", "label"]].copy()
    published["month_start"] = published["month_start"].dt.strftime("%Y-%m-%d")
    published[list(RAW_FEATURES)] = published[list(RAW_FEATURES)].astype(float).round(6)
    published[[f"z_{n}" for n in MODEL_FEATURES]] = (
        published[[f"z_{n}" for n in MODEL_FEATURES]].astype(float).round(6))
    published = published.sort_values(["City", "month_start"], ignore_index=True)

    excluded_out = excluded[[
        "City", "month_start", "year", "month", "days_in_month", "pm25_days",
        "pm25_coverage_pct", "reason"]].copy()
    excluded_out["month_start"] = excluded_out["month_start"].dt.strftime("%Y-%m-%d")

    scan_out = scan.copy()
    scan_out[["wss_scaled", "silhouette"]] = scan_out[["wss_scaled", "silhouette"]].round(6)

    coverage_rows = []
    for city in CITY_ORDER:
        sub = analysed[analysed["City"] == city]
        coverage_rows.append({
            "City": city,
            "months": int(len(sub)),
            "first_month": sub["month_start"].min().strftime("%Y-%m"),
            "last_month": sub["month_start"].max().strftime("%Y-%m"),
            "mean_pm25_ugm3": round(float(sub["pm25_mean_ugm3"].mean()), 3),
            "excluded_months": int((excluded["City"] == city).sum()),
            "excluded_no_pm25": int(((excluded["City"] == city)
                                     & (excluded["reason"] == "no_pm25_observations")).sum()),
        })
    coverage_df = pd.DataFrame(coverage_rows)

    outputs = [
        s4.write_csv(published, config.RESULTS_DIR / "city_month_clusters.csv"),
        s4.write_csv(scan_out, config.RESULTS_DIR / "cluster_k_selection.csv"),
        s4.write_csv(scaler_df, config.RESULTS_DIR / "cluster_scaler.csv"),
        s4.write_csv(profiles, config.RESULTS_DIR / "cluster_profiles.csv"),
        s4.write_csv(comp["by_city"], config.RESULTS_DIR / "cluster_by_city.csv"),
        s4.write_csv(comp["by_month"], config.RESULTS_DIR / "cluster_by_month.csv"),
        s4.write_csv(comp["by_year"], config.RESULTS_DIR / "cluster_by_year.csv"),
        s4.write_csv(sensitivity_df, config.RESULTS_DIR / "cluster_sensitivity.csv"),
        s4.write_csv(anomaly_profiles_df, config.RESULTS_DIR / "cluster_anomaly_profiles.csv"),
        s4.write_csv(excluded_out, config.RESULTS_DIR / "cluster_excluded_city_months.csv"),
    ]
    figures = [
        s4.save_figure(figure_k_selection(scan, chosen_k),
                       config.FIGURES_DIR / "stage4_cluster_k_selection.png"),
        s4.save_figure(figure_profiles(profiles),
                       config.FIGURES_DIR / "stage4_cluster_profiles.png"),
        s4.save_figure(figure_scatter(labelled, profiles),
                       config.FIGURES_DIR / "stage4_cluster_scatter.png"),
        s4.save_figure(figure_composition(comp["by_month"], comp["by_city"], profiles),
                       config.FIGURES_DIR / "stage4_cluster_composition.png"),
    ]
    plt.close("all")
    for item in outputs + figures:
        if item["previous_backup"]:
            print(f"previous file kept as {Path(item['previous_backup']).name}")

    payload = {
        "method": {
            "unit": "city x calendar month",
            "aggregation": {
                "pm25_mean_ugm3": "mean of the observed daily values only; "
                                  "a missing reading is never zero",
                "fires_total_mean_per_day": "mean of daily detections within 300 km "
                                            "over every day of the month",
                "fires_upwind_mean_per_day": "mean of daily upwind detections "
                                             "(+/-45 deg) over every day of the month",
                "temperature_mean_c": "mean of daily means",
                "rh_mean_pct": "mean of daily means",
                "wind_speed_mean_kmh": "mean of daily means",
                "precip_sum_mm": "monthly total",
            },
            "coverage_rule": f"city-month analysed when PM2.5 observed on >= "
                             f"{MIN_PM25_DAYS} days; fire and weather aggregates "
                             f"use the full month",
            "features": list(MODEL_FEATURES),
            "log_transforms": {name: "log1p of the monthly mean"
                               for name in ("log_fires_total", "log_fires_upwind")},
            "scaling": "Spark MLlib StandardScaler, withMean and withStd, "
                       "fitted on the analysed city-months",
            "algorithm": "Spark MLlib KMeans, k-means|| init, maxIter 100, tol 1e-6",
            "seed": SEED,
            "k_rule": f"K={K_MIN}..{K_MAX}; highest mean silhouette among K whose "
                      f"smallest cluster holds >= {MIN_CLUSTER_SHARE:.0%} of months",
            "silhouette_metric": "ClusteringEvaluator, squaredEuclidean",
            "labels": "assigned after inspecting the centres, ordered by measured "
                      "mean PM2.5; a signature guard aborts if the centres change",
            "sensitivity": ["coverage_10_days", "winsorize_p5_p95",
                            "seasonal_anomaly", "exclude_chandigarh"],
            "interpretation": "similarity of measured city-month profiles; not causal",
        },
        "input": {
            "table": "city_daily_features_all_types",
            "rows": int(total_days),
            "cities": int(total_cities),
            "city_months": int(len(agg)),
            "analysed_months": int(len(analysed)),
            "excluded_months": int(len(excluded)),
            "excluded_no_pm25": int((excluded["reason"] == "no_pm25_observations").sum()),
            "excluded_below_min": int((excluded["reason"] == "below_min_pm25_days").sum()),
        },
        "coverage": records(coverage_df),
        "k_selection": records(scan_out),
        "chosen": {
            "k": chosen_k,
            "silhouette": round(silhouette, 6),
            "wss_scaled": round(final_wss, 6),
            "cluster_sizes": sorted(int(v) for v in labelled.groupby("cluster").size()),
        },
        "scaler": records(scaler_df),
        "profiles": records(profiles),
        "composition": {
            "by_city": records(comp["by_city"]),
            "by_month": records(comp["by_month"]),
            "by_year": records(comp["by_year"]),
        },
        "sensitivity": records(sensitivity_df),
        "anomaly_profiles": records(anomaly_profiles_df),
        "outputs": outputs,
        "figures": figures,
        "command": "python -B src/clustering.py",
        "runtime_seconds": round(time.time() - started, 1),
    }
    etl_common.update_metrics("stage4_clustering", payload, stage="stage4_analysis")
    print(f"\nmetrics: stage4_analysis.stage4_clustering | "
          f"{payload['runtime_seconds']}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
