"""Paths, page names and presentation constants for the dashboard.

Nothing here writes to the project. Every path points at an existing Stage
1-6 deliverable; the dashboard is a read-only presentation layer.
"""

from __future__ import annotations

from pathlib import Path

from src import config

PROJECT_ROOT = Path(__file__).resolve().parents[2]

APP_TITLE = "Airtrace"
APP_SUBTITLE = "Punjab stubble burning and air quality, 2015-2020"

PAGE_NAMES = [
    "1. Project Overview",
    "2. Fire Activity Explorer",
    "3. Air Quality Analysis",
    "4. Upwind Fire Explorer",
    "5. Clustering and Seasonal Patterns",
    "6. Prescriptive Insights",
    "7. Next-Day PM2.5 Prediction",
    "8. Spark vs Pandas Benchmark",
]

CITIES = list(config.CITIES)
CITY_COORDS = {city: tuple(latlon) for city, latlon in config.CITIES.items()}

RADIUS_KM = float(config.RADIUS_KM)
UPWIND_HALF_ANGLE_DEG = float(config.UPWIND_HALF_ANGLE_DEG)
PM25_STANDARD = float(config.PM25_STANDARD_24H_UGM3)
EARTH_RADIUS_KM = float(config.EARTH_RADIUS_KM)

FEATURE_START = config.FEATURE_START
FEATURE_END = config.FEATURE_END
AQI_START = config.AQI_START
AQI_END = config.AQI_END

# Files consumed by the dashboard. They are Stage 2-6 outputs, not new data.
FIRES_PARQUET = config.PROCESSED_FIRES
AQI_PARQUET = config.PROCESSED_AQI
WEATHER_PARQUET = config.PROCESSED_WEATHER
FEATURES_PARQUET = config.PROCESSED_FEATURES / "city_daily_features_all_types"

METRICS_JSON = config.RESULTS_DIR / "metrics.json"
PRESCRIPTIVE_JSON = config.RESULTS_DIR / "prescriptive_summary.json"
BENCHMARK_SUMMARY_JSON = config.RESULTS_DIR / "benchmark" / "summary.json"
BENCHMARK_ENV_JSON = config.RESULTS_DIR / "benchmark" / "environment.json"

STAGE41 = {
    "city_pm25": "results/city_pm25_summary.csv",
    "monthly_fires": "results/monthly_fires.csv",
    "monthly_pm25": "results/monthly_pm25.csv",
    "yearly": "results/yearly_fires_pm25.csv",
    "corr_by_city": "results/correlation_by_city.csv",
    "corr_summary": "results/correlation_summary.csv",
    "corr_pooled": "results/correlation_pooled.csv",
    "regression_comparison": "results/regression_comparison.csv",
    "cluster_profiles": "results/cluster_profiles.csv",
    "cluster_by_city": "results/cluster_by_city.csv",
    "cluster_by_month": "results/cluster_by_month.csv",
    "cluster_k_selection": "results/cluster_k_selection.csv",
    "cluster_sensitivity": "results/cluster_sensitivity.csv",
    "city_month_clusters": "results/city_month_clusters.csv",
    "prescriptive_city": "results/prescriptive_city_priority.csv",
    "prescriptive_month": "results/prescriptive_month_priority.csv",
    "prescriptive_periods": "results/prescriptive_high_risk_periods.csv",
    "prescriptive_recommendations": "results/prescriptive_recommendations.csv",
}

STAGE5 = {
    "model_comparison": "results/forecasting/model_comparison.csv",
    "per_city_metrics": "results/forecasting/per_city_metrics.csv",
    "feature_importance": "results/forecasting/feature_importance.csv",
    "linear_coefficients": "results/forecasting/linear_coefficients.csv",
    "fire_scenario_by_city": "results/forecasting/fire_scenario_by_city.csv",
    "issue_time_by_city": "results/forecasting/issue_time_by_city.csv",
    "predictions_a_operational": "results/forecasting/predictions_scenario_a_operational.csv",
    "predictions_a_after": "results/forecasting/predictions_scenario_a_after_publication.csv",
    "predictions_b_operational": "results/forecasting/predictions_scenario_b_operational.csv",
    "predictions_b_after": "results/forecasting/predictions_scenario_b_after_publication.csv",
    "predictions_b_operational_type0": "results/forecasting/predictions_scenario_b_operational_type0.csv",
    "predictions_b_after_type0": "results/forecasting/predictions_scenario_b_after_publication_type0.csv",
}

STAGE6 = {
    "scaling": "results/benchmark/benchmark_scaling.csv",
    "csv_vs_parquet": "results/benchmark/csv_vs_parquet.csv",
    "memory": "results/benchmark/memory.csv",
    "aggregated": "results/benchmark/aggregated.csv",
}

# Prediction table label -> (scenario, issue variant, fire variant, CSV key)
PREDICTION_TABLES = {
    "A / operational (no day-t PM2.5)": ("A", "operational", "none", "predictions_a_operational"),
    "A / after publication (not operational)": ("A", "after_publication", "none", "predictions_a_after"),
    "B / operational (no day-t PM2.5)": ("B", "operational", "all_types", "predictions_b_operational"),
    "B / after publication (not operational)": ("B", "after_publication", "all_types", "predictions_b_after"),
    "B vegetation-only / operational": (
        "B",
        "operational",
        "type0",
        "predictions_b_operational_type0",
    ),
    "B vegetation-only / after publication": (
        "B",
        "after_publication",
        "type0",
        "predictions_b_after_type0",
    ),
}

PREDICTION_TABLE_IDS = {
    "scenario_a_operational": ("A", "operational", "none", "predictions_a_operational"),
    "scenario_a_after_publication": ("A", "after_publication", "none", "predictions_a_after"),
    "scenario_b_operational": ("B", "operational", "all_types", "predictions_b_operational"),
    "scenario_b_after_publication": (
        "B",
        "after_publication",
        "all_types",
        "predictions_b_after",
    ),
    "scenario_b_operational_type0": (
        "B",
        "operational",
        "type0",
        "predictions_b_operational_type0",
    ),
    "scenario_b_after_publication_type0": (
        "B",
        "after_publication",
        "type0",
        "predictions_b_after_type0",
    ),
}

MODEL_LABELS = {
    "linear_regression": "Linear Regression",
    "random_forest": "Random Forest",
    "gradient_boosting": "Gradient-Boosted Trees",
    "persistence": "Persistence baseline",
}
MODEL_ORDER = ["linear_regression", "random_forest", "gradient_boosting"]
PREDICTION_COLUMNS = {
    "linear_regression": "lr_prediction",
    "random_forest": "rf_prediction",
    "gradient_boosting": "gb_prediction",
}

NA = "n/a"

# Palette: warm paper, deep ink, teal for measured air/fire signal, amber for
# caution, clay for pollution extremes. Deliberately low-saturation so long
# charts remain readable.
INK = "#16242E"
MUTED = "#5F6D75"
FAINT = "#8A969C"
PAPER = "#F7F4EC"
CARD = "#FFFFFF"
BORDER = "#E4DDD0"
GRID = "#EAE4D8"
TEAL = "#0E7C86"
TEAL_DARK = "#0A5B63"
TEAL_LIGHT = "#DCEEEF"
AMBER = "#D89A2B"
AMBER_LIGHT = "#F7ECD5"
CLAY = "#B8533B"
CLAY_LIGHT = "#F5E2DC"
GREEN = "#4F7A5A"
SLATE = "#6A7A84"

CITY_COLORS = {
    "Delhi": "#1B365D",
    "Gurugram": "#0E7C86",
    "Amritsar": "#D89A2B",
    "Chandigarh": "#8B5E83",
    "Jaipur": "#B8533B",
    "Lucknow": "#4F7A5A",
}

CLUSTER_COLORS = {
    0: "#3A7D8C",
    1: "#D89A2B",
    2: "#8C3B2E",
}

CONFIDENCE_COLORS = {"H": "#B8533B", "N": "#0E7C86"}
DAYNIGHT_COLORS = {"D": "#D89A2B", "N": "#1B365D"}

FONT_STACK = 'Inter, "Segoe UI", system-ui, -apple-system, sans-serif'
PLOTLY_CONFIG = {
    "displayModeBar": False,
    "responsive": True,
    "scrollZoom": False,
}