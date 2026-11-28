"""Read-only, cached access to the real Airtrace Stage 2-6 artifacts.

The dashboard never writes a project file and never starts Spark. Large fire
queries use Arrow partition pruning and column projection; the small feature
grid, result CSVs and prediction tables are loaded once and cached because
they are immutable deliverables.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pyarrow.dataset as ds
import streamlit as st

from app.airtrace import geometry, settings as S

PROJECT_ROOT = S.PROJECT_ROOT


def _path(rel: str) -> Path:
    return PROJECT_ROOT / rel


def _as_date(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return pd.Timestamp(value).date()


# ------------------------------------------------------------------ small files


@st.cache_data(show_spinner=False, max_entries=32)
def load_json(rel: str) -> dict:
    return json.loads(_path(rel).read_text(encoding="utf-8"))


@st.cache_data(show_spinner=False, max_entries=64)
def load_csv(rel: str) -> pd.DataFrame:
    return pd.read_csv(_path(rel))


@st.cache_data(show_spinner=False)
def load_metrics() -> dict:
    return load_json("results/metrics.json")


@st.cache_data(show_spinner=False)
def load_prescriptive_summary() -> dict:
    return load_json("results/prescriptive_summary.json")


@st.cache_data(show_spinner=False, max_entries=4)
def load_features() -> pd.DataFrame:
    frame = pd.read_parquet(S.FEATURES_PARQUET)
    frame["Date"] = pd.to_datetime(frame["Date"])
    return frame.sort_values(["City", "Date"]).reset_index(drop=True)


@st.cache_data(show_spinner=False, max_entries=8)
def load_fires(start: date, end: date, city: str | None = None) -> pd.DataFrame:
    """Projected fire rows in an IST date window, optionally inside a city disk."""
    start, end = _as_date(start), _as_date(end)
    dataset = ds.dataset(S.FIRES_PARQUET, format="parquet")
    columns = [
        "latitude",
        "longitude",
        "frp",
        "confidence",
        "daynight",
        "type",
        "date_ist",
        "acq_ts_ist",
    ]
    filt = (ds.field("date_ist") >= start) & (ds.field("date_ist") <= end)
    table = dataset.to_table(columns=columns, filter=filt)
    frame = table.to_pandas()
    frame["date_ist"] = pd.to_datetime(frame["date_ist"])
    frame["acq_ts_ist"] = pd.to_datetime(frame["acq_ts_ist"])
    if city is not None:
        lat, lon = S.CITY_COORDS[city]
        frame["distance_km"] = geometry.haversine_km(
            lat, lon, frame["latitude"].to_numpy(), frame["longitude"].to_numpy()
        )
        frame = frame[frame["distance_km"] <= S.RADIUS_KM].copy()
    return frame.sort_values(["date_ist", "latitude", "longitude"]).reset_index(drop=True)


@st.cache_data(show_spinner=False, max_entries=8)
def load_weather_day(city: str, day: date) -> pd.DataFrame:
    day = _as_date(day)
    dataset = ds.dataset(S.WEATHER_PARQUET, format="parquet")
    filt = (ds.field("City") == city) & (ds.field("date_local") == day)
    table = dataset.to_table(
        columns=[
            "City",
            "time_local",
            "date_local",
            "wind_speed_10m",
            "wind_direction_10m",
            "temperature_2m",
            "relative_humidity_2m",
            "precipitation",
        ],
        filter=filt,
    )
    frame = table.to_pandas()
    frame["time_local"] = pd.to_datetime(frame["time_local"])
    frame["hour"] = frame["time_local"].dt.hour
    return frame.sort_values("time_local").reset_index(drop=True)


@st.cache_data(show_spinner=False)
def feature_row(city: str, day: date) -> pd.Series | None:
    day = pd.Timestamp(_as_date(day))
    rows = load_features()
    match = rows[(rows["City"] == city) & (rows["Date"] == day)]
    if match.empty:
        return None
    return match.iloc[0]


def default_upwind_date(city: str) -> date:
    rows = load_features()
    today = pd.Timestamp("2020-07-01")
    sub = rows[
        (rows["City"] == city)
        & rows["pm25_ugm3"].notna()
        & (rows["Date"] <= today)
    ]
    if sub.empty:
        sub = rows[(rows["City"] == city) & rows["fires_upwind_300km"].notna()]
    if sub.empty:
        return date(2019, 11, 3)
    pick = sub.sort_values(
        ["fires_upwind_300km", "pm25_ugm3"], ascending=False
    ).iloc[0]
    return pick["Date"].date()


def annotate_day_fires(city: str, day: date) -> tuple[pd.DataFrame, dict]:
    """Attach the hour-matched wind and upwind flag to one city-day's disk."""
    fires = load_fires(day, day, city).copy()
    weather = load_weather_day(city, day)
    by_hour = (
        weather.dropna(subset=["wind_direction_10m"])
        .set_index("hour")["wind_direction_10m"]
        .to_dict()
    )
    lat, lon = S.CITY_COORDS[city]
    if fires.empty:
        fires["bearing_deg"] = pd.Series(dtype="float64")
        fires["wind_from_deg"] = pd.Series(dtype="float64")
        fires["angular_diff_deg"] = pd.Series(dtype="float64")
        fires["upwind"] = pd.Series(dtype="bool")
        fires["wind_known"] = pd.Series(dtype="bool")
        fires["category"] = pd.Series(dtype="string")
        category = {
            "upwind": 0,
            "non_upwind": 0,
            "unknown_wind": 0,
            "total": 0,
            "frp_upwind": 0.0,
        }
        return fires, category

    fires["bearing_deg"] = geometry.initial_bearing_deg(
        lat, lon, fires["latitude"].to_numpy(), fires["longitude"].to_numpy()
    )
    fires["wind_from_deg"] = fires["acq_ts_ist"].dt.hour.map(by_hour)
    fires["wind_known"] = fires["wind_from_deg"].notna()
    fires["angular_diff_deg"] = geometry.circular_diff_deg(
        fires["bearing_deg"].to_numpy(),
        fires["wind_from_deg"].fillna(-9999).to_numpy(),
    )
    fires.loc[~fires["wind_known"], "angular_diff_deg"] = float("nan")
    fires["upwind"] = (
        fires["wind_known"]
        & (fires["angular_diff_deg"] <= S.UPWIND_HALF_ANGLE_DEG)
    )
    fires["category"] = "non-upwind"
    fires.loc[fires["upwind"], "category"] = "upwind"
    fires.loc[~fires["wind_known"], "category"] = "wind unknown"

    category = {
        "upwind": int(fires["upwind"].sum()),
        "non_upwind": int((fires["wind_known"] & ~fires["upwind"]).sum()),
        "unknown_wind": int((~fires["wind_known"]).sum()),
        "total": int(len(fires)),
        "frp_upwind": float(fires.loc[fires["upwind"], "frp"].sum()),
    }
    return fires, category


def reconcile_upwind(city: str, day: date) -> dict:
    """Compare a dashboard classification with the stored Stage 3 counts."""
    row = feature_row(city, day)
    fires, measured = annotate_day_fires(city, day)
    if row is None:
        return {
            "row": None,
            "measured": measured,
            "stored": None,
            "match": False,
            "reason": "No feature row for this city-day.",
        }
    stored = {
        "total": int(row["fires_total_300km"]),
        "upwind": int(row["fires_upwind_300km"]),
        "unknown_wind": int(row["fires_wind_unknown_300km"]),
        "frp_upwind": round(float(row["frp_upwind_300km_sum"]), 2),
    }
    match = (
        measured["total"] == stored["total"]
        and measured["upwind"] == stored["upwind"]
        and measured["unknown_wind"] == stored["unknown_wind"]
        and abs(measured["frp_upwind"] - stored["frp_upwind"]) <= 0.02
    )
    return {
        "row": row,
        "measured": measured,
        "stored": stored,
        "match": match,
        "reason": "" if match else "Dashboard classification differs from Stage 3.",
    }


# ---------------------------------------------------------------- forecasts


@st.cache_data(show_spinner=False, max_entries=8)
def load_predictions(table_id: str) -> pd.DataFrame:
    if table_id not in S.PREDICTION_TABLE_IDS:
        raise KeyError(f"Unknown prediction table: {table_id}")
    rel = S.STAGE5[S.PREDICTION_TABLE_IDS[table_id][3]]
    frame = pd.read_csv(_path(rel))
    for col in ("prediction_date", "target_date"):
        frame[col] = pd.to_datetime(frame[col])
    return frame


def prediction_ids(table_id: str) -> tuple[str, str, str]:
    scenario, issue, fire, _ = S.PREDICTION_TABLE_IDS[table_id]
    return scenario, issue, fire


@st.cache_data(show_spinner=False)
def per_city_metrics(table_id: str) -> pd.DataFrame:
    frame = load_csv(S.STAGE5["per_city_metrics"])
    return frame[frame["table"] == table_id].copy()


@st.cache_data(show_spinner=False)
def pooled_metrics(table_id: str) -> pd.DataFrame:
    frame = load_csv(S.STAGE5["model_comparison"])
    return frame[(frame["table"] == table_id) & (frame["split"] == "test")].copy()


@st.cache_data(show_spinner=False)
def feature_importance(table_id: str, model: str) -> pd.DataFrame:
    frame = load_csv(S.STAGE5["feature_importance"])
    out = frame[(frame["table"] == table_id) & (frame["model"] == model)].copy()
    return out.sort_values("rank")


@st.cache_data(show_spinner=False)
def linear_coefficients(table_id: str) -> pd.DataFrame:
    frame = load_csv(S.STAGE5["linear_coefficients"])
    return frame[frame["table"] == table_id].copy()


@st.cache_data(show_spinner=False)
def fire_scenario_by_city() -> pd.DataFrame:
    return load_csv(S.STAGE5["fire_scenario_by_city"])


@st.cache_data(show_spinner=False)
def issue_time_by_city() -> pd.DataFrame:
    return load_csv(S.STAGE5["issue_time_by_city"])


# ---------------------------------------------------------------- benchmarks


@st.cache_data(show_spinner=False)
def benchmark_scaling() -> pd.DataFrame:
    return load_csv(S.STAGE6["scaling"])


@st.cache_data(show_spinner=False)
def benchmark_formats() -> pd.DataFrame:
    return load_csv(S.STAGE6["csv_vs_parquet"])


@st.cache_data(show_spinner=False)
def benchmark_memory() -> pd.DataFrame:
    return load_csv(S.STAGE6["memory"])


@st.cache_data(show_spinner=False)
def benchmark_aggregated() -> pd.DataFrame:
    return load_csv(S.STAGE6["aggregated"])


@st.cache_data(show_spinner=False)
def benchmark_environment() -> dict:
    return load_json("results/benchmark/environment.json")


@st.cache_data(show_spinner=False)
def benchmark_summary() -> dict:
    return load_json("results/benchmark/summary.json")


# ------------------------------------------------------------------ analysis


@st.cache_data(show_spinner=False)
def cluster_profiles() -> pd.DataFrame:
    return load_csv(S.STAGE41["cluster_profiles"])


@st.cache_data(show_spinner=False)
def cluster_by_city() -> pd.DataFrame:
    return load_csv(S.STAGE41["cluster_by_city"])


@st.cache_data(show_spinner=False)
def cluster_by_month() -> pd.DataFrame:
    return load_csv(S.STAGE41["cluster_by_month"])


@st.cache_data(show_spinner=False)
def cluster_k_selection() -> pd.DataFrame:
    return load_csv(S.STAGE41["cluster_k_selection"])


@st.cache_data(show_spinner=False)
def cluster_sensitivity() -> pd.DataFrame:
    return load_csv(S.STAGE41["cluster_sensitivity"])


@st.cache_data(show_spinner=False)
def city_month_clusters() -> pd.DataFrame:
    frame = load_csv(S.STAGE41["city_month_clusters"])
    frame["month_start"] = pd.to_datetime(frame["month_start"])
    return frame


@st.cache_data(show_spinner=False)
def prescriptive_city() -> pd.DataFrame:
    return load_csv(S.STAGE41["prescriptive_city"])


@st.cache_data(show_spinner=False)
def prescriptive_month() -> pd.DataFrame:
    frame = load_csv(S.STAGE41["prescriptive_month"])
    frame["month_start"] = pd.to_datetime(frame["month_start"])
    return frame


@st.cache_data(show_spinner=False)
def prescriptive_periods() -> pd.DataFrame:
    return load_csv(S.STAGE41["prescriptive_periods"])


@st.cache_data(show_spinner=False)
def prescriptive_recommendations() -> pd.DataFrame:
    return load_csv(S.STAGE41["prescriptive_recommendations"])


@st.cache_data(show_spinner=False)
def correlation_summary() -> pd.DataFrame:
    return load_csv(S.STAGE41["corr_summary"])


@st.cache_data(show_spinner=False)
def correlation_by_city() -> pd.DataFrame:
    return load_csv(S.STAGE41["corr_by_city"])


@st.cache_data(show_spinner=False)
def city_pm25_summary() -> pd.DataFrame:
    return load_csv(S.STAGE41["city_pm25"])


@st.cache_data(show_spinner=False)
def monthly_fires() -> pd.DataFrame:
    return load_csv(S.STAGE41["monthly_fires"])


@st.cache_data(show_spinner=False)
def monthly_pm25() -> pd.DataFrame:
    return load_csv(S.STAGE41["monthly_pm25"])


@st.cache_data(show_spinner=False)
def yearly_overview() -> pd.DataFrame:
    return load_csv(S.STAGE41["yearly"])


# --------------------------------------------------------------------- misc


def fire_sample(frame: pd.DataFrame, limit: int = 24_000) -> tuple[pd.DataFrame, int]:
    """Deterministic 1-in-k thinning for map rendering; counts stay complete."""
    total = len(frame)
    if total <= limit:
        return frame, 1
    step = int((total + limit - 1) // limit)
    return frame.iloc[::step].copy(), step


def date_range(start, end) -> list[date]:
    start, end = _as_date(start), _as_date(end)
    return [start + timedelta(days=n) for n in range((end - start).days + 1)]