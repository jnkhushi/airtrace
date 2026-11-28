"""Compare two full Stage 6 benchmark runs for reproducibility.

The benchmark timings themselves are expected to move with OS cache, JVM
warm-up and background load; this script therefore compares everything that
must be stable: input rows, checkpoint values, equivalence/quality results,
file sizes, row counts and the measured-faster direction. Timing medians are
reported side by side but are not required to be equal.

Usage:
    python scripts/compare_stage6_runs.py results/benchmark/determinism/run_<stamp>
"""

from __future__ import annotations

import json
import math
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "results" / "benchmark"
CHECK_NAMES = ("slice_years", "detail", "notes", "reader")


def read(path: Path) -> pd.DataFrame:
    frame = pd.read_csv(path, dtype={c: "string" for c in CHECK_NAMES if c in
                                     pd.read_csv(path, nrows=0).columns})
    for column in CHECK_NAMES:
        if column in frame.columns:
            frame[column] = frame[column].fillna("")
    return frame


def kind(series: pd.Series) -> str:
    if pd.api.types.is_datetime64_any_dtype(series):
        return "date"
    if pd.api.types.is_bool_dtype(series):
        return "bool"
    if pd.api.types.is_integer_dtype(series):
        return "int"
    if pd.api.types.is_float_dtype(series):
        return "float"
    sample = series.dropna()
    if len(sample) and isinstance(sample.iloc[0], (pd.Timestamp,)):
        return "date"
    return "str"


def frame_diff(left: pd.DataFrame, right: pd.DataFrame) -> tuple[bool, str]:
    if list(left.columns) != list(right.columns):
        if set(left.columns) == set(right.columns):
            right = right.reindex(columns=list(left.columns))
        else:
            return False, "columns differ"
    if len(left) != len(right):
        return False, f"rows {len(left)} != {len(right)}"
    keys = [c for c in left.columns if kind(left[c]) == "str"]
    if keys:
        left = left.sort_values(keys, kind="stable").reset_index(drop=True)
        right = right.sort_values(keys, kind="stable").reset_index(drop=True)
    for column in left.columns:
        a, b = left[column], right[column]
        k = kind(a)
        if k != kind(b):
            return False, f"{column}: type {k}/{kind(b)}"
        if k in ("int", "float"):
            af, bf = a.astype("float64"), b.astype("float64")
            if int((af.isna() != bf.isna()).sum()):
                return False, f"{column}: null positions"
            diff = (af - bf).abs().max()
            scale = max(1.0, float(af.abs().max() or 0.0))
            if not pd.isna(diff) and diff > 1e-6 + 1e-9 * scale:
                return False, f"{column}: diff {diff:.3e}"
        elif k == "date":
            da, db = pd.to_datetime(a, errors="coerce"), pd.to_datetime(b, errors="coerce")
            if not bool((da.eq(db) | (da.isna() & db.isna())).all()):
                return False, f"{column}: dates"
        else:
            if not bool(a.astype("string").fillna("<NA>").eq(
                    b.astype("string").fillna("<NA>")).all()):
                return False, f"{column}: strings"
    return True, ""


def main(snapshot_arg: str) -> int:
    snapshot = Path(snapshot_arg)
    checks: list[dict] = []
    failures: list[str] = []

    def record(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
        print(("PASS " if ok else "FAIL ") + name + (f" :: {detail}" if not ok else ""))
        if not ok:
            failures.append(name)

    old_eq = read(snapshot / "equivalence.csv")
    new_eq = read(BENCH / "equivalence.csv")
    record("equivalence_all_pass",
           bool(old_eq["ok"].all()) and bool(new_eq["ok"].all()),
           f"run A {int(old_eq['ok'].sum())}/{len(old_eq)}, run B {int(new_eq['ok'].sum())}/{len(new_eq)}")
    record("equivalence_same_tasks", set(old_eq["task"]) == set(new_eq["task"]),
           "task set differs")
    ok, detail = frame_diff(old_eq, new_eq)
    record("equivalence_same_counts", ok, detail)

    old_checkpoints = sorted(p.name for p in (snapshot / "checkpoints").glob("*.csv"))
    new_checkpoints = sorted(p.name for p in (ROOT / "data" / "benchmark" / "checkpoints").glob("*.csv")
                             if "__previous" not in p.name)
    record("checkpoint_files", old_checkpoints == new_checkpoints,
           f"{len(old_checkpoints)} vs {len(new_checkpoints)} files")
    bad = []
    for name in old_checkpoints:
        a = pd.read_csv(snapshot / "checkpoints" / name)
        b = pd.read_csv(ROOT / "data" / "benchmark" / "checkpoints" / name)
        ok, detail = frame_diff(a, b)
        if not ok:
            bad.append(f"{name}: {detail}")
    record("checkpoint_values_reproduced", not bad, "; ".join(bad[:5]))

    old_q = read(snapshot / "csv_vs_parquet_quality.csv")
    new_q = read(BENCH / "csv_vs_parquet_quality.csv")
    ok, detail = frame_diff(old_q, new_q)
    record("format_quality_reproduced", ok, detail)

    old_f = read(snapshot / "csv_vs_parquet.csv")
    new_f = read(BENCH / "csv_vs_parquet.csv")
    key = ["dataset", "layout", "format", "writer", "reader", "filter"]
    for frame in (old_f, new_f):
        for column in key:
            frame[column] = frame[column].fillna("")
    merged = old_f.merge(new_f, on=key, suffixes=("_a", "_b"))
    record("format_rows_matched", len(merged) == len(old_f) == len(new_f),
           f"{len(merged)} matched rows")
    size_bad = [
        f"{row.dataset}/{row.layout}/{row.format}/{row.writer}/{row.reader}/{row.filter}"
        for row in merged.itertuples()
        if int(row.bytes_a) != int(row.bytes_b) or int(row.rows_a) != int(row.rows_b)
    ]
    record("format_bytes_and_rows_reproduced", not size_bad, "; ".join(size_bad[:5]))

    old_b = read(snapshot / "benchmark_scaling.csv")
    new_b = read(BENCH / "benchmark_scaling.csv")
    stable = new_b[["slice_years", "fire_rows", "output_rows", "measured_faster"]].copy()
    old_stable = old_b[["slice_years", "fire_rows", "output_rows", "measured_faster"]].copy()
    ok, detail = frame_diff(old_stable, stable)
    record("benchmark_structure_reproduced", ok, detail)
    record("same_measured_faster_direction",
           old_b["measured_faster"].tolist() == new_b["measured_faster"].tolist(),
           f"A={old_b['measured_faster'].tolist()} B={new_b['measured_faster'].tolist()}")

    old_s = json.loads((snapshot / "summary.json").read_text(encoding="utf-8"))
    new_s = json.loads((BENCH / "summary.json").read_text(encoding="utf-8"))
    record("input_rows_reproduced", old_s["input_rows"] == new_s["input_rows"],
           f"{old_s['input_rows']} vs {new_s['input_rows']}")
    record("earlier_artifacts_unchanged_both",
           old_s["earlier_artifacts"]["unchanged"]
           and new_s["earlier_artifacts"]["unchanged"]
           and old_s["earlier_artifacts"]["files_hashed"]
           == new_s["earlier_artifacts"]["files_hashed"],
           f"A={old_s['earlier_artifacts']} B={new_s['earlier_artifacts']}")

    old_cfg = json.loads((snapshot / "config.json").read_text(encoding="utf-8"))
    new_cfg = json.loads((BENCH / "config.json").read_text(encoding="utf-8"))
    for key_name in ("protocol", "slices", "datasets", "format_datasets"):
        record(f"config_{key_name}_reproduced", old_cfg[key_name] == new_cfg[key_name],
               f"{key_name} differs")

    timing_rows = []
    old_agg = read(snapshot / "aggregated.csv")
    new_agg = read(BENCH / "aggregated.csv")
    for key_cols, left in old_agg.groupby(["experiment", "task", "framework"], dropna=False):
        right = new_agg[(new_agg["experiment"] == key_cols[0])
                        & (new_agg["task"] == key_cols[1])
                        & (new_agg["framework"] == key_cols[2])]
        if not len(right):
            continue
        a = float(left["median_s"].iloc[0])
        b = float(right["median_s"].iloc[0])
        timing_rows.append({"experiment": key_cols[0], "task": key_cols[1],
                            "framework": key_cols[2], "run_a_median_s": a,
                            "run_b_median_s": b,
                            "run_b_over_run_a": b / a if a else None})
    record("timing_table_present", len(timing_rows) > 30, f"{len(timing_rows)} groups")

    payload = {
        "snapshot": str(snapshot),
        "checked_at": pd.Timestamp.now().isoformat(timespec="seconds"),
        "checks": checks,
        "failures": failures,
        "timings_run_a_vs_b": timing_rows,
        "note": ("Timings vary with cache/JVM/background load; equality is required only "
                 "for data, outputs, sizes and conclusions."),
    }
    out = BENCH / "determinism.json"
    if out.exists():
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = out.with_name(f"{out.name}.__previous-{stamp}")
        suffix = 1
        while backup.exists():
            backup = out.with_name(f"{out.name}.__previous-{stamp}-{suffix}")
            suffix += 1
        out.rename(backup)
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    passed = sum(1 for row in checks if row["ok"])
    print(f"\nDETERMINISM: {passed}/{len(checks)} checks passed")
    return 0 if not failures else 1


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
