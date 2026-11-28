"""Read-only verification of Stage 4, checkpoint 2 (correlations).

The producer builds fire lags with a row shift on a complete daily grid. This
script does NOT reuse that code path: it forms every pair by joining on
explicit calendar dates (fire date + k days = PM2.5 date), then computes r with
numpy.corrcoef. Checks:

 1. Stage 3 still passes 48/48; Stage 2 tables and the five Stage 3 feature
    tables still match their snapshots.
 2. The grid is one row per city-day (so row shifts equal date shifts).
 3. All 72 per-city cells (city x metric x lag 0-5) match the CSV: r, n,
    CI ordering and p range.
 4. Lag direction: for selected cells the published r equals the fire-leads
    correlation and differs from the future-fire (fire at t+k) correlation.
 5. Stored Stage 3 `_lag1..3` columns equal the date-shifted fire counts.
 6. The 12 pooled within-city demeaned values match an independent loop.
 7. correlation_summary.csv matches a recomputation from the independent r.
 8. Figures are real PNGs with recorded byte sizes; metrics records the
    method, the 72/12/6 row counts and the same numbers.

Writes results/stage4_correlation_validation.json (after backing up an
existing copy); exits non-zero on any failure.

Run from the project root:
    python -B scripts/verify_stage4_correlation.py
"""

from __future__ import annotations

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

from src import config, join_features as jf, stage4_common as s4

CHECKS: list[dict] = []
TOL = 2e-6  # published r is rounded to 6 decimals
METRICS = (("total", "fires_total_300km"), ("upwind", "fires_upwind_300km"))
MAX_LAG = 5


def check(name: str, ok: bool, detail) -> None:
    CHECKS.append({"check": name, "ok": bool(ok), "detail": detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")


def load_features() -> pd.DataFrame:
    cols = [
        "City", "Date", "pm25_ugm3",
        "fires_total_300km", "fires_upwind_300km",
        "fires_total_300km_lag1", "fires_total_300km_lag2", "fires_total_300km_lag3",
        "fires_upwind_300km_lag1", "fires_upwind_300km_lag2", "fires_upwind_300km_lag3",
    ]
    t = ds.dataset(
        (config.PROCESSED_FEATURES / "city_daily_features_all_types").as_posix(),
        partitioning="hive",
    ).to_table(columns=cols)
    df = t.to_pandas()
    df["Date"] = pd.to_datetime(df["Date"])
    return df.sort_values(["City", "Date"], ignore_index=True)


def date_pairs(df: pd.DataFrame, col: str, k: int, direction: int = +1):
    """Pairs (PM2.5 on t, fire on t-k), made by date arithmetic.

    direction=+1 shifts fire dates forward by k days, so a fire observed on
    day t-k lands on day t. direction=-1 shifts them back (fire on t+k) and is
    used only for the negative control.
    """
    pm = df.loc[df["pm25_ugm3"].notna(), ["City", "Date", "pm25_ugm3"]]
    fires = df[["City", "Date", col]].dropna(subset=[col]).copy()
    fires["Date"] = fires["Date"] + pd.Timedelta(days=direction * k)
    return pm.merge(fires, on=["City", "Date"], how="inner")


def r_of(pair: pd.DataFrame, col: str) -> float:
    x = pair["pm25_ugm3"].to_numpy()
    y = pair[col].to_numpy()
    return float(np.corrcoef(x, y)[0, 1])


def png_size(path: Path) -> tuple[int, int] | None:
    with open(path, "rb") as fh:
        head = fh.read(24)
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return struct.unpack(">II", head[16:24])


def main() -> int:
    metrics = json.loads(config.METRICS_PATH.read_text(encoding="utf-8"))
    corr = metrics.get("stage4_analysis", {}).get("stage4_correlation", {})
    check("metrics section stage4_analysis.stage4_correlation present", bool(corr),
          f"sections={list(metrics.get('stage4_analysis', {}))}")

    s3 = json.loads((config.RESULTS_DIR / "stage3_validation.json").read_text(encoding="utf-8"))
    check("Stage 3 verification still all_passed",
          s3["all_passed"] and len(s3["checks"]) == 48,
          f"all_passed={s3['all_passed']}, checks={len(s3['checks'])}")

    snap3 = json.loads((config.RESULTS_DIR / "stage3_input_snapshot.json").read_text())
    stage2_now = jf.stage2_inventory()
    check("Stage 2 tables unchanged since Stage 3",
          all(snap3[k] == stage2_now[k] for k in ("fires", "aqi", "weather")),
          {k: snap3[k] == stage2_now[k] for k in ("fires", "aqi", "weather")})

    snap4 = json.loads((config.RESULTS_DIR / "stage4_input_snapshot.json").read_text())
    changed = []
    for name, meta in snap4.items():
        table = config.PROCESSED_FEATURES / name
        current = {
            p.relative_to(table).as_posix(): jf.sha256(p)
            for p in sorted(table.rglob("*")) if p.is_file()
        }
        if current != meta["sha256"]:
            changed.append(name)
    check("Stage 3 feature tables unchanged since checkpoint 1",
          not changed, f"{len(snap4)} tables, changed={changed}")

    df = load_features()
    check("feature rows / cities", len(df) == 13_152 and df["City"].nunique() == 6,
          f"{len(df):,} rows, {df['City'].nunique()} cities")

    bad_grid = []
    for city, sub in df.groupby("City"):
        steps = sub["Date"].diff().dropna()
        if len(sub) != 2_192 or not (steps == pd.Timedelta(days=1)).all():
            bad_grid.append(city)
    check("daily grid is contiguous per city (row shift == date shift)",
          not bad_grid, f"bad cities={bad_grid}")

    # ---- 3. per-city cells ------------------------------------------------
    published = pd.read_csv(config.RESULTS_DIR / "correlation_by_city.csv")
    published["key"] = (published["City"] + "|" + published["fire_metric"]
                        + "|" + published["lag_days"].astype(str))
    pub = published.set_index("key")

    worst_r, worst_where = 0.0, ""
    problems = []
    for city in config.CITIES:
        city_df = df[df["City"] == city]
        for label, col in METRICS:
            for k in range(MAX_LAG + 1):
                pair = date_pairs(city_df, col, k)
                r = r_of(pair, col)
                key = f"{city}|{label}|{k}"
                row = pub.loc[key]
                diff = abs(r - float(row["r"]))
                if diff > worst_r:
                    worst_r, worst_where = diff, key
                if diff > TOL or int(row["n"]) != len(pair):
                    problems.append((key, diff, len(pair), int(row["n"])))
                if not (float(row["r_ci_low"]) < float(row["r"])
                        < float(row["r_ci_high"])):
                    problems.append((key, "ci ordering"))
                if not (0.0 <= float(row["p_approx_fisher_z"]) <= 1.0):
                    problems.append((key, "p range"))
    check("72 per-city cells match a date-join recomputation (r, n, CI, p)",
          not problems,
          f"worst |dr|={worst_r:.2e} at {worst_where}; problems={problems[:3]}")

    # ---- 4. lag direction -------------------------------------------------
    direction_problems = []
    for city, col, k in [("Delhi", "fires_total_300km", 1),
                         ("Delhi", "fires_upwind_300km", 2),
                         ("Amritsar", "fires_total_300km", 5)]:
        city_df = df[df["City"] == city]
        past = r_of(date_pairs(city_df, col, k, +1), col)
        future = r_of(date_pairs(city_df, col, k, -1), col)
        label = "total" if "total" in col else "upwind"
        key = f"{city}|{label}|{k}"
        published_r = float(pub.loc[key, "r"])
        if abs(published_r - past) > TOL or abs(past - future) < 1e-3:
            direction_problems.append((key, published_r, past, future))
    check("lag k is fires(t-k), not future fires(t+k)",
          not direction_problems,
          f"3 cells; mismatches={direction_problems}")

    # ---- 5. stored Stage 3 lag columns ------------------------------------
    replay = {}
    for _, col in METRICS:
        for k in (1, 2, 3):
            stored = df[["City", "Date", f"{col}_lag{k}"]]
            shifted = df[["City", "Date", col]].dropna(subset=[col]).copy()
            shifted["Date"] = shifted["Date"] + pd.Timedelta(days=k)
            merged = stored.merge(shifted, on=["City", "Date"], how="inner")
            both = merged.dropna(subset=[f"{col}_lag{k}", col])
            replay[f"{col}_lag{k}"] = int((both[f"{col}_lag{k}"] != both[col]).sum())
    check("stored `_lag1..3` columns equal the date-shifted counts",
          not any(replay.values()), replay)

    # ---- 6. pooled within-city demeaned ----------------------------------
    pooled = pd.read_csv(config.RESULTS_DIR / "correlation_pooled.csv")
    problems = []
    worst_p = 0.0
    for label, col in METRICS:
        for k in range(MAX_LAG + 1):
            pair = date_pairs(df, col, k)
            xs, ys = [], []
            for city, sub in pair.groupby("City"):
                xs.append(sub["pm25_ugm3"].to_numpy() - sub["pm25_ugm3"].mean())
                ys.append(sub[col].to_numpy() - sub[col].mean())
            r = float(np.corrcoef(np.concatenate(xs), np.concatenate(ys))[0, 1])
            row = pooled[(pooled["fire_metric"] == label)
                         & (pooled["lag_days"] == k)].iloc[0]
            worst_p = max(worst_p, abs(r - float(row["r_pooled_demeaned"])))
            if (abs(r - float(row["r_pooled_demeaned"])) > TOL
                    or int(row["n"]) != len(pair)):
                problems.append((label, k))
    check("12 pooled demeaned values match an independent loop",
          not problems, f"worst |dr|={worst_p:.2e}; problems={problems}")

    # ---- 7. summary -------------------------------------------------------
    summary = pd.read_csv(config.RESULTS_DIR / "correlation_summary.csv")
    problems = []
    for k in range(MAX_LAG + 1):
        cell = published[published["lag_days"] == k]
        total = cell[cell["fire_metric"] == "total"].set_index("City")["r"]
        up = cell[cell["fire_metric"] == "upwind"].set_index("City")["r"]
        row = summary[summary["lag_days"] == k].iloc[0]
        if (abs(total.mean() - row["mean_r_total"]) > TOL
                or abs(up.mean() - row["mean_r_upwind"]) > TOL
                or int(row["cities_upwind_stronger"]) != int((up > total).sum())
                or int(row["cities_total_stronger"]) != int((total > up).sum())):
            problems.append(k)
    check("correlation_summary.csv matches the per-city table",
          not problems, f"problems at lags {problems}")

    # ---- 8. figures and metrics ------------------------------------------
    figures = corr.get("figures", [])
    bad = []
    for item in figures:
        p = Path(item["path"])
        size = png_size(p) if p.exists() else None
        if size is None or p.stat().st_size != item["bytes"] or min(size) < 300:
            bad.append(p.name)
    check("lag-curve figures are real PNGs recorded in metrics",
          len(figures) == 2 and not bad, f"{len(figures)} figures, bad={bad}")

    method = corr.get("method", {})
    check("metrics records lag direction, completeness and pooling method",
          "t-k" in method.get("lag_direction", "")
          and "never filled" in method.get("completeness", "")
          and "demean" in method.get("pooled", "")
          and corr.get("command", "").endswith("--checkpoint correlation"),
          {k: method.get(k, "")[:40] for k in ("lag_direction", "completeness")})

    rec = corr.get("per_city", [])
    check("metrics per-city / pooled / comparison row counts",
          len(rec) == 72 and len(corr.get("pooled", [])) == 12
          and len(corr.get("comparison", [])) == 6,
          f"{len(rec)} / {len(corr.get('pooled', []))} / "
          f"{len(corr.get('comparison', []))}")
    mismatch = [
        r for r in rec
        if abs(float(r["r"]) - float(pub.loc[
            f"{r['City']}|{r['fire_metric']}|{r['lag_days']}", "r"])) > TOL
    ]
    check("metrics per-city r equals the CSV", not mismatch,
          f"{len(mismatch)} differences")

    passed = sum(1 for c in CHECKS if c["ok"])
    result = {
        "stage": "stage4_checkpoint2_correlation",
        "checks": CHECKS,
        "passed": passed,
        "failed": len(CHECKS) - passed,
        "all_passed": passed == len(CHECKS),
    }
    out = config.RESULTS_DIR / "stage4_correlation_validation.json"
    backup = s4.backup_copy(out)
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    if backup:
        print(f"previous validation kept as {backup.name}")
    print(f"\n{passed}/{len(CHECKS)} checks passed -> {out}")
    return 0 if result["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
