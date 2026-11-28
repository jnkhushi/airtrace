"""Single source of truth for paths, cities and pipeline constants.

All paths are derived from this file's location, so the project can be
cloned or moved without editing any absolute path.
"""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
RESULTS_DIR = PROJECT_ROOT / "results"
FIGURES_DIR = RESULTS_DIR / "figures"
DOCS_DIR = PROJECT_ROOT / "docs"

RAW_AQI_DIR = RAW_DIR / "aqi"
RAW_WEATHER_DIR = RAW_DIR / "weather"
RAW_FIRES_DIR = RAW_DIR / "fires"

PROCESSED_AQI = PROCESSED_DIR / "aqi"
PROCESSED_WEATHER = PROCESSED_DIR / "weather"
PROCESSED_FIRES = PROCESSED_DIR / "fires"
PROCESSED_FEATURES = PROCESSED_DIR / "features"

METRICS_PATH = RESULTS_DIR / "metrics.json"
BENCHMARK_PATH = RESULTS_DIR / "benchmark.csv"

# City name as written in the Kaggle AQI dataset -> (latitude, longitude).
# Selected in Stage 1 from the real coverage table in docs/data_audit.md:
# Delhi/Gurugram/Amritsar are in or beside the burning belt, Chandigarh is the
# regional capital (data only from 2019-09), Jaipur and Lucknow are nearby
# comparison cities that still have usable PM2.5 coverage.
CITIES = {
    "Delhi": (28.6139, 77.2090),
    "Gurugram": (28.4595, 77.0266),
    "Amritsar": (31.6340, 74.8723),
    "Chandigarh": (30.7333, 76.7794),
    "Jaipur": (26.9124, 75.7873),
    "Lucknow": (26.8467, 80.9462),
}

# AQI coverage in the Kaggle dataset (verified in Stage 1 profiling).
AQI_START = "2015-01-01"
AQI_END = "2020-07-01"

# Weather is downloaded by scripts/download_weather.py (Open-Meteo, no key).
WEATHER_START = "2015-01-01"
WEATHER_END = "2020-12-31"

# FIRMS archive request window. 2020 H2 has no AQI data but keeps whole-year
# fire trends complete.
FIRES_START = "2015-01-01"
FIRES_END = "2020-12-31"
# Bounding box that contains the 300 km disk around every selected city:
# west, south, east, north (degrees).
FIRES_BBOX = (70.0, 24.0, 84.0, 34.5)
# Standard-processing VIIRS 375 m archive from Suomi-NPP (FIRMS ML product).
# Confidence for VIIRS is categorical L/N/H (FIRMS FAQ + VIIRS C2 375 m User
# Guide 1.2, verified 2026-11-26); MODIS is the numeric 0-100 one.
FIRMS_SOURCE = "VIIRS_SNPP_SP"
FIRMS_DAYS_PER_REQUEST = 5  # hard limit of the FIRMS area API

# Upwind definition (Stage 3).
RADIUS_KM = 300.0
UPWIND_HALF_ANGLE_DEG = 45.0
FIRE_LAGS = (1, 2, 3)
PM25_LAGS = (1, 7)
# Great-circle geometry uses the IUGG mean Earth radius.
EARTH_RADIUS_KM = 6371.0088

# Stage 3 daily feature window: the span fully covered by fire and weather.
# IST 2021-01-01 (142 detections) has no weather row and is outside this window.
FEATURE_START = "2015-01-01"
FEATURE_END = "2020-12-31"

# Fire quality filter (Stage 2): keep nominal + high VIIRS confidence. Low
# confidence is associated with sun glint/water and a brightness-temperature
# anomaly below 15 K (VIIRS C2 User Guide 1.2; FIRMS FAQ). The downloaded CSV
# carries lowercase `type` (0 vegetation, 2 static source, 3 offshore), but the
# `type == 0` filter is provisional because the within-collection product
# version is unverified; Stage 2 keeps every type value and reports a
# sensitivity comparison instead (D5, D24).
FIRE_CONFIDENCE_CLASSES = ("N", "H")
FIRE_TYPE_VEGETATION = 0

# AQI > 500 is outside the CPCB index scale; 543 such rows exist, of which 93
# exceed 1000 (verified in docs/data_audit.md). Null them, keep the row.
AQI_INVALID_ABOVE = 500

# Time-based split: train on 2015-2018, test on 2019-2020. Never random.
TRAIN_YEARS = (2015, 2018)
TEST_YEARS = (2019, 2020)

SPARK_MASTER = "local[4]"
SPARK_SHUFFLE_PARTITIONS = 8
RANDOM_SEED = 42

# Stage 4 descriptive threshold: CPCB National Ambient Air Quality Standard
# (NAAQS) for PM2.5, 24-hour average. This is an external standard, not a
# property of the dataset; it is used only to count exceedance days.
PM25_STANDARD_24H_UGM3 = 60.0

# For the scalability benchmark (Stage 6).
BENCHMARK_YEAR_SLICES = (1, 3, 5, 6)
