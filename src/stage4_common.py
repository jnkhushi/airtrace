"""Shared helpers for the Stage 4 analysis scripts.

Read-only access to the Stage 3 feature tables. Results are written through
`write_csv` / `save_figure`, which copy any existing file to a timestamped
`.__previous-*` sibling first, so a re-run can never silently destroy an
earlier result. Metrics go through `etl_common.update_metrics`, which merges
one section and leaves every other section untouched.
"""

from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path

import pandas as pd

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import config

# Fire metric label -> column in the Stage 3 feature table.
FIRE_METRICS = (("total", "fires_total_300km"), ("upwind", "fires_upwind_300km"))


def add_fire_lags(pdf: pd.DataFrame, max_lag: int) -> pd.DataFrame:
    """Add `<label>_lag0..max_lag` by row shift on a per-city daily grid.

    Every city has one row per calendar day (asserted here), so shifting k
    rows within a city is exactly the fire count k days earlier. Checkpoint 2
    cross-checks the result against the Stage 3 `_lag1..3` columns before use.
    """
    pdf = pdf.sort_values(["City", "Date"]).reset_index(drop=True)
    steps = pdf.groupby("City")["Date"].diff().dropna()
    if not (steps == pd.Timedelta(days=1)).all():
        raise SystemExit("feature grid is not one row per calendar day; "
                         "row shifts would not equal day shifts")
    for label, col in FIRE_METRICS:
        pdf[f"{label}_lag0"] = pdf[col]
        for k in range(1, max_lag + 1):
            pdf[f"{label}_lag{k}"] = pdf.groupby("City")[col].shift(k)
    return pdf


def daily_pandas(spark, variant: str = "all_types") -> pd.DataFrame:
    """The Stage 3 city-day feature table as pandas, typed and date-sorted.

    `variant` is constant within a table and is dropped; keeping the full
    column set means the later Stage 4 checkpoints reuse one loader instead of
    maintaining a column list that can drift from the schema.
    """
    path = config.PROCESSED_FEATURES / f"city_daily_features_{variant}"
    if not path.exists():
        raise SystemExit(f"missing Stage 3 table {path}; run src/join_features.py")
    pdf = spark.read.parquet(path.as_posix()).drop("variant").toPandas()
    pdf["Date"] = pd.to_datetime(pdf["Date"])
    return pdf.sort_values(["City", "Date"], ignore_index=True)


def backup_copy(path: Path) -> Path | None:
    """Copy an existing result aside; never move or delete it."""
    path = Path(path)
    if not path.exists():
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    candidate = path.with_name(f"{path.name}.__previous-{stamp}")
    n = 1
    while candidate.exists():
        candidate = path.with_name(f"{path.name}.__previous-{stamp}-{n}")
        n += 1
    if path.is_dir():
        shutil.copytree(path, candidate)
    else:
        shutil.copy2(path, candidate)
    return candidate


def write_csv(df: pd.DataFrame, path: Path) -> dict:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    backup = backup_copy(path)
    df.to_csv(path, index=False)
    return {
        "path": str(path),
        "previous_backup": None if backup is None else str(backup),
        "rows": int(len(df)),
        "bytes": path.stat().st_size,
    }


def save_figure(fig, path: Path, dpi: int = 150) -> dict:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    backup = backup_copy(path)
    fig.savefig(path, dpi=dpi, bbox_inches="tight")
    return {
        "path": str(path),
        "previous_backup": None if backup is None else str(backup),
        "bytes": path.stat().st_size,
    }
