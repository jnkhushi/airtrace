"""Variant A (all N/H detections) vs Variant B (type == 0) - measured only.

The two written fire tables differ by exactly one predicate, so every number
here is read back from data/processed/features. Detection counts are
city-detection pairs: a detection within 300 km of two cities contributes to
both, and both variants are counted the same way.

Writes results/type_filter_sensitivity.csv.

Run from the project root:
    python -B scripts/type_filter_sensitivity.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
from pyspark.sql import functions as F

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import config, etl_common

METRICS = [
    ("detections_total", "fires_total_300km"),
    ("detections_upwind", "fires_upwind_300km"),
    ("frp_total_mw", "frp_total_300km_sum"),
    ("frp_upwind_mw", "frp_upwind_300km_sum"),
]


def variant_totals(df) -> dict:
    """Sum the four metrics over a slice of a fire table."""
    row = df.agg(
        *[F.sum(c).alias(k) for k, c in METRICS]
    ).first()
    return {k: float(row[k]) for k, _ in METRICS}


def add_rows(rows: list[dict], scope: str, key, a: dict, b: dict) -> None:
    for metric, _ in METRICS:
        av, bv = a[metric], b[metric]
        diff = av - bv
        pct = "" if av == 0 else round(100.0 * diff / av, 4)
        note = "n/a: variant A is zero" if av == 0 else ""
        rows.append({
            "scope": scope,
            "key": key,
            "metric": metric,
            "variant_a_all_types": round(av, 4),
            "variant_b_type0": round(bv, 4),
            "difference_a_minus_b": round(diff, 4),
            "percent_difference_vs_a": pct,
            "note": note,
        })


def main() -> int:
    spark = etl_common.get_spark("airtrace-type-sensitivity")
    fa = spark.read.parquet((config.PROCESSED_FEATURES / "fire_city_daily_all_types").as_posix())
    fb = spark.read.parquet((config.PROCESSED_FEATURES / "fire_city_daily_type0").as_posix())

    rows: list[dict] = []
    add_rows(rows, "overall", "all_six_cities", variant_totals(fa), variant_totals(fb))

    for city in config.CITIES:
        add_rows(rows, "city", city,
                 variant_totals(fa.filter(fa.City == city)),
                 variant_totals(fb.filter(fb.City == city)))

    for month in range(1, 13):
        add_rows(rows, "month", month,
                 variant_totals(fa.filter(fa.month == month)),
                 variant_totals(fb.filter(fb.month == month)))

    out = config.RESULTS_DIR / "type_filter_sensitivity.csv"
    pd.DataFrame(rows).to_csv(out, index=False)

    overall = rows[0]
    print(f"{'metric':<20}{'A all types':>16}{'B type0':>16}{'A-B':>14}{'% of A':>10}")
    for r in rows[:4]:
        print(f"{r['metric']:<20}{r['variant_a_all_types']:>16,.2f}"
              f"{r['variant_b_type0']:>16,.2f}{r['difference_a_minus_b']:>14,.2f}"
              f"{r['percent_difference_vs_a']:>10}")

    days_a = fa.filter(fa.fires_total_300km > 0).count()
    days_b = fb.filter(fb.fires_total_300km > 0).count()
    print(f"\ncity-days with >= 1 detection: A={days_a:,} B={days_b:,} "
          f"(of {fa.count():,} city-days each)")
    print(f"wrote {out} ({len(rows)} rows)")

    spark.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
