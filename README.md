# Airtrace

Airtrace is a big-data pipeline and read-only Streamlit dashboard for studying
stubble-burning detections, meteorology and PM2.5 in **Delhi, Gurugram, Amritsar,
Chandigarh, Jaipur and Lucknow**. It processes real NASA FIRMS, CPCB/Kaggle and
Open-Meteo data, builds wind-aware daily fire features, and evaluates next-day
PM2.5 prediction without using synthetic data.

**Project status (2026-11-28): all eight original stages are complete.** Stages
1-7 preserve their approved analytical outputs. Stage 8 completed documentation,
viva preparation, independent re-verification and a SHA-256 integrity audit. The
audit found no protected data, model, result, dashboard or code changes. Three
fresh verifier runs still exit nonzero because of documented forward-incompatible
checks; their analytical checks pass and the failures are not hidden. See
[Stage 8 evidence](results/stage8_audit/post_documentation_integrity.json) and
[Limitations](docs/LIMITATIONS.md).

## Run the dashboard locally

From PowerShell, replace `<PROJECT_ROOT>` with the local project directory:

```powershell
Set-Location "<PROJECT_ROOT>"
python -m streamlit run app/dashboard.py --server.port 8501
```

Open <http://127.0.0.1:8501>. Stop the server with `Ctrl+C`.

The dashboard reads only saved Parquet, CSV and JSON artifacts. Ordinary use
needs no Spark session, Java process, API key, model loading or network download.
Do not rerun earlier producers just to open a page.

## Public release contents

The repository publishes source, documentation, verification scripts, canonical
CSV summaries, figures, screenshots and sanitized JSON result copies. Raw data,
processed Parquet, benchmark inputs, trained models, caches, logs and backups are
intentionally excluded. To run the full dashboard or reproduce the pipeline,
restore those excluded artifacts from their original authorized sources.

Canonical JSON files that contain machine-specific path metadata remain
unchanged locally and are excluded from Git. Their sanitized equivalents are
under [`results/public/`](results/public/); the
[sanitization manifest](results/public/sanitization_manifest.json) records the
source files, hashes and placeholder substitutions.

The verified environment is Python 3.14.6, PySpark 4.3.0, Java 25, Streamlit
1.67.0, Plotly 7.1.0, pandas 3.1.1, NumPy 2.5.4 and pyarrow 26.0.1 on Windows
11. To restore dependencies in a compatible environment:

```powershell
python -m pip install -r requirements.txt
```

PySpark reports that pandas >= 3.0 is not yet fully supported; the recorded
checks nevertheless passed. See [ENVIRONMENT_SETUP.md](docs/ENVIRONMENT_SETUP.md).

## Problem statement and why it matters

Crop-residue burning is seasonal, but a simple correlation between all fires and
city AQI cannot distinguish fires whose smoke is carried toward a city from fires
in unrelated directions. Airtrace therefore asks two linked questions:

1. How many fire detections occurred within 300 km of each city, and how many
   were geometrically upwind under the observed wind-from direction?
2. Can yesterday's pollution, weather and fire-related features predict next-day
   PM2.5 better than a persistence baseline?

This matters because North Indian winter pollution affects public health and
policy decisions. The project provides a traceable data pipeline for descriptive,
predictive and prescriptive learning. It does **not** estimate causal effects,
attribute a fraction of pollution to stubble burning, or replace source-
apportionment and atmospheric-transport models.

## Data sources

| Source | Publisher and distribution | Preserved coverage | Use in Airtrace |
|---|---|---|---|
| [NASA FIRMS active fires](https://firms.modaps.eosdis.nasa.gov/) | NASA FIRMS; `VIIRS_SNPP_SP` archive | UTC request 2015-01-01..2020-12-31; derived IST labels through 2021-01-01; bounding box 70.0E..84.0E, 24.0N..34.5N | Detection latitude, longitude, acquisition time, confidence, FRP and type |
| Air quality | Measurements originally from CPCB; [Vopani Kaggle compilation](https://www.kaggle.com/datasets/rohanrao/air-quality-data-in-india), dataset 630055 version 12 | `city_day.csv`; six-city subset 2015-01-01..2020-07-01 | PM2.5, PM10, NO2 and other pollutant columns |
| Historical weather | [Open-Meteo Best Match archive](https://archive-api.open-meteo.com/v1/archive) | Six hourly series, 2015-01-01 00:00..2020-12-31 23:00 IST | Temperature, humidity, wind speed/direction and precipitation |

The raw corpus contains **1,427,538** fire detections, **29,531** `city_day.csv`
rows, and **315,648** hourly weather rows. Stage 2 retains **1,246,402** fire
detections after excluding 181,136 low-confidence rows and **8,336** six-city AQI
rows. Source details, hashes and unresolved provenance questions are recorded in
[DATASET_CATALOG.md](docs/DATASET_CATALOG.md).

## Architecture

```mermaid
flowchart LR
    F[NASA FIRMS CSV] --> EF[Spark ETL: fires]
    A[CPCB/Kaggle city_day.csv] --> EA[Spark ETL: AQI]
    W[Open-Meteo JSON] --> EW[Spark ETL: weather]
    EF --> FP[(Partitioned Parquet)]
    EA --> AP[(Partitioned Parquet)]
    EW --> WP[(Partitioned Parquet)]
    FP --> J[City-day join and upwind features]
    AP --> J
    WP --> J
    J --> FT[(Partitioned feature Parquet)]
    FT --> AN[Descriptive, lag correlation, OLS, K-Means and prescriptive analysis]
    FT --> FC[Leakage-controlled forecasting tables]
    FC --> ML[Spark MLlib: LR, RF and GBT]
    AN --> R[(Saved CSV, JSON and figures)]
    ML --> R
    FP --> B[Spark vs pandas benchmark]
    AP --> B
    WP --> B
    FT --> B
    B --> BR[(benchmark.csv and benchmark records)]
    R --> D[Read-only Streamlit dashboard]
    BR --> D
    FT --> D
```

PySpark runs locally with `local[4]`. The transformations are partition-based and
can be mapped to a cluster, but this project did not run HDFS or a distributed
cluster. Processed tables are partitioned by `year` and `month`; a benchmark copy
also tests `City` partitioning.

## Core method

- **Fire ETL:** parse UTC acquisition timestamps, retain the true UTC instant,
  derive IST wall-clock time and `date_ist`, and keep confidence classes `N` and
  `H`. The `acq_ts_ist` value is a wall-clock label under a UTC Spark session;
  `acq_ts_utc` remains the true instant.
- **Missingness:** PM2.5 nulls remain null. No zero-fill, interpolation or gap
  bridging is used. A genuine zero-detection fire day is different from missing
  air-quality data.
- **Upwind features:** prefilter by bounding box, calculate haversine distance
  with mean Earth radius 6371.0088 km, retain detections within 300 km, calculate
  the initial city-to-fire bearing, and compare it circularly with the wind-from
  direction at the detection hour using a +/-45 degree tolerance.
- **Non-wind comparison:** retain `fires_total_300km` alongside upwind counts and
  FRP so the wind-aware rule is tested rather than assumed to be superior.
- **Features:** fire lags 1-3, PM2.5 lags 1 and 7, rolling means, weather summaries,
  circular wind terms and calendar features. Lags use only earlier dates.
- **Forecasting:** target PM2.5 on day t+1; train on target years 2015-2018 and
  test on 2019-2020. Scenario A excludes fire predictors; Scenario B includes
  them. Operational inputs exclude day-t pollutants; after-publication inputs
  use day-t PM2.5 and are explicitly non-operational.
- **Chandigarh:** has no training rows because its AQI record starts in
  September 2019. Its stored predictions come from the pooled model and are
  labelled accordingly.

Full definitions are in [DATASET_METHODOLOGY.md](docs/DATASET_METHODOLOGY.md) and
[DATA_DICTIONARY.md](docs/DATA_DICTIONARY.md).

## Verified results

All values below come from saved result files. Detailed viva-safe interpretation
is in [RESULTS_SUMMARY.md](docs/RESULTS_SUMMARY.md).

### Data and feature scale

| Output | Measured value |
|---|---:|
| Raw fire detections | 1,427,538 |
| Retained fire detections | 1,246,402 |
| Six-city AQI rows | 8,336 |
| Observed PM2.5 city-days | 7,923 |
| Hourly weather rows | 315,648 |
| Complete city-day feature grid | 13,152 |
| All-type pairs within 300 km in the study window | 2,570,821 |
| All-type upwind pairs | 930,089 |
| Type-0 within-radius pairs | 2,536,625 |
| Type-0 upwind pairs | 920,866 |

The type-0 variant is a sensitivity analysis, not proof that every retained
detection is crop-residue burning. Across all six cities it reduces total pairs
by 1.3302% and upwind pairs by 0.9916%; Jaipur changes more (9.1679% and 10.9279%,
respectively). See [type_filter_sensitivity.csv](results/type_filter_sensitivity.csv).

### Seasonal and city-level findings

- The all-type monthly fire series peaks in **November**; its measured mean is
  **889.8926 detections per city-day** within 300 km. PM2.5 climatology for full
  years 2015-2019 also peaks in November.
- Delhi and Gurugram each have about **72.5%** of observed days above the
  60 ug/m3 24-hour PM2.5 reference in their full available windows. Coverage is
  unequal: Delhi has 2,007 observed PM2.5 days, while Chandigarh has 289.

| City | Observed PM2.5 days | Missing feature-grid days | Mean PM2.5 (ug/m3) | Days above 60 (%) |
|---|---:|---:|---:|---:|
| Delhi | 2,007 | 185 | 117.196 | 72.546 |
| Gurugram | 1,525 | 667 | 117.104 | 72.590 |
| Amritsar | 1,093 | 1,099 | 55.468 | 28.820 |
| Chandigarh | 289 | 1,903 | 41.130 | 19.377 |
| Jaipur | 1,102 | 1,090 | 54.501 | 33.122 |
| Lucknow | 1,907 | 285 | 109.714 | 66.754 |

Source: [city_pm25_summary.csv](results/city_pm25_summary.csv). The 60 ug/m3
threshold is the CPCB 24-hour standard used only to count exceedances.

### Association and regression

Upwind fires are **not uniformly more strongly correlated** with PM2.5 than all
within-radius fires.

| Lag (days) | Mean per-city r: total | Mean per-city r: upwind | Pooled r: total | Pooled r: upwind |
|---:|---:|---:|---:|---:|
| 0 | 0.259623 | 0.263984 | 0.253868 | 0.267488 |
| 1 | 0.258523 | 0.249322 | 0.247769 | 0.254306 |
| 2 | 0.257396 | 0.242995 | 0.248907 | 0.239518 |
| 3 | 0.257373 | 0.240166 | 0.250927 | 0.227254 |
| 4 | 0.253493 | 0.241029 | 0.250006 | 0.237955 |
| 5 | 0.251150 | 0.233118 | 0.240659 | 0.226875 |

Source: [correlation_summary.csv](results/correlation_summary.csv). These are
pairwise-complete, descriptive associations; the approximate Fisher intervals do
not account fully for autocorrelation.

The pooled 2019-2020 OLS comparison gives test R2 **0.212908** for weather only,
**0.233960** for total-fire features and **0.232625** for upwind features. Delhi
is stronger (R2 0.502670, 0.544208 and 0.537070), while several city-level test
R2 values are negative. See
[regression_comparison.csv](results/regression_comparison.csv). These same-day
specification comparisons are not causal effects.

### Clustering and sensitivity

K-Means uses standardized city-month profiles and selects **K=3** by the stated
silhouette rule over 259 analysable city-months. Silhouette is **0.495761**, with
cluster sizes 64-108.

| Cluster | Interpretation | City-months | Mean PM2.5 | Total fires/day | Upwind fires/day |
|---|---|---:|---:|---:|---:|
| 0 | Monsoon / low pollution | 64 | 49.2357 | 6.2316 | 1.4459 |
| 1 | Pre-monsoon / warm, dry, high fire | 87 | 78.0869 | 198.0680 | 48.6522 |
| 2 | Winter / severe pollution, high fire | 108 | 135.3638 | 246.4914 | 107.2252 |

Coverage >=10 days, p5/p95 winsorization and excluding Chandigarh retain K=3
with ARI 0.9473, 0.9706 and 0.9396. The seasonal-anomaly variant selects K=2 in
the scan and is not stable at K=3 (ARI 0.0023), so the clusters should not be
presented as universal seasons. See [cluster_profiles.csv](results/cluster_profiles.csv)
and [cluster_sensitivity.csv](results/cluster_sensitivity.csv).

### Prescriptive priorities

Of 432 city-months, **259** meet the >=20 observed PM2.5-day rule; 173 are
excluded (155 with no PM2.5 and 18 below the coverage rule). The analysed P75
thresholds are 124.4173 ug/m3 for PM2.5, 126.9581 total detections/day and 33.8887
upwind detections/day. There are **24** months high on both PM2.5 and total fires,
and **23** high on both PM2.5 and upwind fires. Delhi ranks first on the combined
total-fire score (80.7828). The data-derived peak months are January, February,
October, November and December.

These are rule-based monitoring priorities, not estimated benefits of an
intervention. Source: [sanitized prescriptive summary](results/public/prescriptive_summary.json).

### Next-day PM2.5 forecasting

Scenario A operational test set, n=3,011:

| Model | MAE | RMSE | R2 |
|---|---:|---:|---:|
| Persistence | 23.640003 | 38.935586 | 0.528165 |
| Linear Regression | 21.552255 | 33.074474 | 0.659527 |
| Random Forest | 22.583602 | 33.181965 | 0.657310 |
| Gradient Boosting | 22.094175 | 33.165071 | 0.657659 |

Linear Regression is the best operational model by RMSE and MAE. Random Forest
and Gradient Boosting beat persistence on RMSE, but neither beats Linear
Regression. Adding the fire block (Scenario B) increases MAE on common test rows
for every model, so the saved results do not support a claim that fire features
improve next-day prediction here.

For the non-operational after-publication Scenario A (n=3,015), Linear Regression
has RMSE **26.936332** and R2 **0.774018**. Its better score uses day-t PM2.5 and
must not be compared as if it were available at operational issue time. Full
metrics: [model_comparison.csv](results/forecasting/model_comparison.csv).

### Spark vs pandas benchmark

On this Windows laptop with Spark `local[4]`, pandas is faster for every measured
operation. The real 300 km scaling job gives:

| Period | Fire rows | pandas median (s) | Spark median (s) | pandas/Spark |
|---|---:|---:|---:|---:|
| 2015 | 166,491 | 0.3346165 | 5.2733690 | 0.0634540 |
| 2015-2017 | 638,216 | 0.6489547 | 5.3187023 | 0.1220137 |
| 2015-2019 | 1,057,316 | 0.9187247 | 5.4621924 | 0.1681971 |
| 2015-2020 | 1,246,260 | 1.1406856 | 5.5523821 | 0.2054408 |

All **18/18** Spark-pandas output pairs match. CSV-to-Parquet size reductions are
76.8% for 2019 fires, 60.3% for AQI and 61.4% for features. At 13,152 rows, the
City-partitioned feature copy is larger and slower than the unpartitioned copy.
This is a small-data, single-machine result, not a cluster benchmark. Source:
[benchmark summary](results/public/benchmark_summary.json).

![Spark versus pandas scaling time](results/figures/stage6_benchmark_time_vs_size.png)

## Dashboard pages

| Page | What it presents |
|---|---|
| 1. Project Overview | Verified Stage 2-5 totals, six-city map, fire seasonality and method boundaries. |
| 2. Fire Activity Explorer | Area, city, IST date and confidence filters; detections, FRP, trends and downloads. |
| 3. Air Quality Analysis | Observed PM2.5 distributions, exceedances, monthly coverage and a non-causal fire overlay. |
| 4. Upwind Fire Explorer | Detection-hour wind matching, 300 km disk, stored-vs-reconstructed reconciliation and downloads. |
| 5. Clustering and Seasonal Patterns | Saved K-Means selection, profiles, city/month composition and sensitivity results. |
| 6. Prescriptive Insights | Saved priority scores, periods and recommendations, without estimated intervention effects. |
| 7. Next-Day PM2.5 Prediction | Stored predictions for all six tables, separate issue-time scenarios, metrics and feature summaries. |
| 8. Spark vs Pandas Benchmark | Saved timings, format sizes, memory indicators and machine-specific conclusions. |

The dashboard preserves missing PM2.5, distinguishes zero detections from missing
data, labels Chandigarh as pooled-model only, separates operational and
after-publication issue times, and makes no causal or distributed-performance
claim.

![Airtrace overview](results/stage7_screenshots/01_overview.png)

![Prediction page](results/stage7_screenshots/07_prediction.png)

![Benchmark page](results/stage7_screenshots/08_benchmark.png)

Stage 7 passed 12/12 independent checks. Real Chrome DevTools testing exercised
all eight pages and three filter interactions with no recorded Streamlit
exceptions, console errors or clipped Plotly SVG labels. Evidence is in
[stage7_validation.json](results/stage7_validation.json),
[stage7_browser_validation.json](results/stage7_browser_validation.json) and
[stage7_screenshots](results/stage7_screenshots/).

## Reproduce or verify a stage

Run commands from the project root. Producer commands write outputs and are for
a reconstruction environment, **not** for routine use of the preserved closeout.
The raw files must be present under `data/raw/`; do not replace them with
placeholders.

### Stage 1 - setup and audit

```powershell
python -m pip install -r requirements.txt
python -B scripts/verify_env.py
```

`verify_env.py` checks `spark.range(10).count()` and a Parquet round trip. Raw
acquisition instructions are in [FIRMS_DOWNLOAD.md](docs/FIRMS_DOWNLOAD.md) and
[DATASET_CATALOG.md](docs/DATASET_CATALOG.md). Weather can be downloaded only
when its raw JSON is genuinely missing:

```powershell
python scripts/download_weather.py
```

Never paste a NASA key into chat or source code. If a new FIRMS download is
explicitly required, set `FIRMS_MAP_KEY` only in the local process environment,
run `python scripts/download_fires.py`, and clear the variable afterwards.

### Stage 2 - ETL to Parquet

```powershell
python src/etl_fires.py
python src/etl_aqi.py
python src/etl_weather.py
python -B scripts/verify_stage2.py
```

### Stage 3 - feature join and upwind logic

```powershell
python src/join_features.py
python -B scripts/verify_stage3.py
```

### Stage 4 - analysis

```powershell
python -B src/analysis.py --checkpoint descriptive
python -B src/analysis.py --checkpoint correlation
python -B src/regression.py
python -B src/clustering.py
python -B src/prescriptive.py
python -B src/forecasting.py
```

### Stage 5 - prediction models

```powershell
python -B src/stage5_models.py
python -B scripts/verify_stage5_forecasting.py
```

### Stage 6 - scaling benchmark

```powershell
python -m src.benchmark
```

This takes several minutes and writes benchmark artifacts. It uses real slices
only; no synthetic scaling data is generated.

### Stage 7 - dashboard

```powershell
python -m streamlit run app/dashboard.py --server.port 8501
python -B scripts/verify_stage7_dashboard.py --require-screenshots
```

Run the verifier from a second terminal if the server is still active.

### Stage 8 - integrity and documentation checks

```powershell
python -B scripts/stage8_integrity.py compare
```

This utility compares the preserved closeout against its original Stage 8
baseline. Public-release preparation intentionally changes documentation,
`.gitignore`, environment handling and the set of published files, so the
Stage 8 comparison is historical evidence rather than the release-readiness
check. Release preparation is verified separately without rewriting canonical
analytical files.

The snapshot command creates the one-time baseline and must not overwrite it:

```powershell
python -B scripts/stage8_integrity.py snapshot
```

Fresh Stage 8 verifier evidence, logs, known failures and recovery records are
under [results/stage8_audit](results/stage8_audit/). Canonical validation records
were restored after verifier runs; fresh copies remain separately archived.

## Project structure

```text
big data/
├── app/
│   ├── dashboard.py
│   └── airtrace/
├── data/
│   ├── raw/
│   ├── processed/
│   └── benchmark/
├── docs/
├── models/
├── results/
│   ├── figures/
│   ├── forecasting/
│   ├── benchmark/
│   ├── stage7_screenshots/
│   ├── stage8_audit/
│   └── public/
├── scripts/
├── src/
├── .streamlit/config.toml
├── LICENSE
├── README.md
├── SPEC.md
└── requirements.txt
```

## Validation status

The Stage 8 rerun results are deliberately recorded with their real exit codes:

| Check | Fresh result | Exit |
|---|---|---:|
| Stage 2 | 10/10 | 0 |
| Stage 3 | 48/48 | 0 |
| Stage 4 descriptive | 23/23 | 0 |
| Stage 4 correlation | 15/15 | 0 |
| Stage 4 regression | 25/25 | 0 |
| Stage 4 clustering | 29/30; obsolete no-Stage-5 guard | 1 |
| Stage 4 prescriptive | 38/39; obsolete no-Stage-5 guard | 1 |
| Stage 4 forecasting tables | 213/213 | 0 |
| Stage 5 forecasting | 128/128 | 0 |
| Stage 6 benchmark | 188/189; later-evidence hash guard | 1 |
| Stage 7 dashboard | 12/12 | 0 |
| Environment | Spark count and Parquet round trip passed | 0 |

The Stage 4 failures are exact-section guards written before later Stage 4 and
Stage 5 sections existed. The Stage 6 failure compares against later Stage 7/8
evidence; an independent path-by-path diagnosis found no raw, processed, model
or Stage 2-5 analytical change. The original canonical closeout records remain
preserved. See [command_records.json](results/stage8_audit/command_records.json)
and [stage6_guard_diagnosis.json](results/stage8_audit/stage6_guard_diagnosis.json).

## Limitations and future work

Principal limitations are uneven AQI coverage, absent station QA/QC and
publication-latency metadata, satellite overpass and detection semantics, 10 m
Open-Meteo wind rather than plume-level transport, the fixed 300 km and +/-45
degree screening assumptions, no radius/angle sensitivity study, autocorrelated
time series, Chandigarh's missing training period, and single-machine benchmark
scope. Missing PM2.5 is never imputed. Correlation, clustering and prescriptive
scores are not causal evidence.

Future work could add station-level provenance and calibration metadata, newer
CPCB/OpenAQ observations, wind/plume sensitivity analysis, rolling-origin
forecast evaluation, operational latency measurement and a true cluster-scale
benchmark. These are not implemented in this closeout. See
[LIMITATIONS.md](docs/LIMITATIONS.md).

## Syllabus mapping

| Syllabus topic | Where it appears |
|---|---|
| Data types, visualization, correlation and regression | Stage 2 typing, Stage 4 figures, lag correlations and OLS |
| Classification and clustering to find patterns | Stage 4 city-month K-Means and sensitivity analysis |
| Big-data architecture and warehouses | Raw-to-processed Parquet layers, partitioning and dashboard |
| Functional vs procedural programming for big data | Declarative PySpark transformations vs pandas benchmark loops |
| ETL in big data | Stage 2 fire, AQI and weather ETL |
| Hadoop ecosystem, HDFS and Map-Reduce concepts | Architecture mapping and cluster-deployment discussion in docs |
| Predictive, descriptive and prescriptive analytics | Stages 4 and 5 |
| Resource management, computational cost and optimization | Stage 6 timing, memory indicators, formats and partitioning |
| Environmental and social impact | Stubble-burning, public-health and monitoring context |
| Latest trends | Parquet, Spark, columnar storage and interactive Streamlit/Plotly |

## Documentation map

- [SPEC.md](SPEC.md): original build requirements.
- [PROGRESS.md](docs/PROGRESS.md): stage-by-stage execution and evidence.
- [DECISIONS.md](docs/DECISIONS.md): design choices and rationale.
- [LIMITATIONS.md](docs/LIMITATIONS.md): data, method, model and audit limitations.
- [DATASET_CATALOG.md](docs/DATASET_CATALOG.md): sources, coverage and provenance.
- [DATASET_METHODOLOGY.md](docs/DATASET_METHODOLOGY.md): ETL, joins and analysis methods.
- [DATA_DICTIONARY.md](docs/DATA_DICTIONARY.md): fields and output records.
- [DATASET_VIVA_QA.md](docs/DATASET_VIVA_QA.md): viva questions and measured answers.
- [RESULTS_SUMMARY.md](docs/RESULTS_SUMMARY.md): one-page resume-safe results.
- [TYPE_FILTER_SENSITIVITY.md](docs/TYPE_FILTER_SENSITIVITY.md): all-types vs type-0 comparison.

## Security boundary

The dashboard never requires `FIRMS_MAP_KEY`. Do not share a NASA key in chat,
hardcode it, store it in project configuration, print it, or include it in logs
or manifests. Read it only from the local `FIRMS_MAP_KEY` environment variable
when an approved download is necessary, and clear the variable afterwards.

## License

Airtrace is released under the [MIT License](LICENSE). Dataset and third-party
source terms remain governed by their respective providers.
