# Dataset methodology

How each dataset was obtained, what was done to it, how the datasets were
aligned and how the claims are verified. Tags: **VERIFIED**, **INTERPRETED**,
**UNKNOWN** (same meaning as in `DATASET_CATALOG.md`).

**Closeout status (2026-11-28).** All stages described below have now executed.
Checkpoint "Boundary" paragraphs are retained as historical approval gates, not
as statements that later work is still pending. Current results and limitations
are summarised in `README.md` and `docs/RESULTS_SUMMARY.md`.

## 0. Rules applied to every dataset

1. Raw files are stored under `data/raw/` and are **never edited**. Cleaning
   happens only into `data/processed/` in Stage 2.
2. Nothing is synthesised, imputed or back-filled at the raw layer. Missing
   values stay missing.
3. Every number used in documentation is produced by a script and saved:
   `scripts/audit_data.py` writes `docs/data_audit.md` and
   `results/data_audit_summary.json`; hashes are in the JSON.
4. Time-based split only (train 2015-2018, test 2019-2020), never random.
5. All six cities are kept for descriptive analysis; predictive eligibility is
   decided by actual PM2.5 coverage and documented per city.

## 1. Air quality (Kaggle / CPCB)

### 1.1 Acquisition

* Public Kaggle endpoint used:
  `https://www.kaggle.com/api/v1/datasets/download/rohanrao/air-quality-data-in-india`
  (no credentials for this public dataset). The file was saved unchanged as
  `data/raw/aqi/kaggle_air_quality_india.zip` (76,469,579 bytes).
* Downloaded **2026-11-26 12:29 IST** (VERIFIED from the zip's preserved
  mtime; Kaggle does not embed a download timestamp).
* Extracted with Python's `zipfile` into `data/raw/aqi/`; the zip was kept.
* The five extracted CSVs were checked against the zip members:
  sizes and CRC-32 match for all five, `EXTRACTED_MATCHES_ZIP=True`
  (VERIFIED, run 2026-11-26).
* The zip itself passes `testzip()` (all CRCs valid) and contains exactly five
  members.

### 1.2 What the compiler published

The four data tables are not four independent measurements; they are the same
station measurements viewed at two spatial levels and two time steps:

| table | grain | rows | what it is for |
|---|---|---:|---|
| `station_hour.csv` | station x hour | 2,589,083 | most granular, 110 stations, 16 columns |
| `station_day.csv` | station x day | 108,035 | daily station means, 110 stations |
| `city_hour.csv` | city x hour | 707,875 | city-level hourly series, 26 cities |
| `city_day.csv` | city x day | 29,531 | city-level daily series, 26 cities |

`stations.csv` is a separate registry of 230 CPCB stations across 127 cities
and 21 states; it is not a time series.

The daily tables are derived from the hourly ones by the compiler; the exact
aggregation rule (mean? valid-hour threshold? station weighting?) is
**UNKNOWN** - it is not documented in the dataset. The station mix behind a
city can change over time, so a city series is not a single fixed instrument.

### 1.3 Collection method (as published)

CPCB operates continuous ambient air quality monitoring stations (CAAQMS)
across India, publishes station data and AQI, and provides the CPCB CCR
portal/app. The Kaggle description explicitly credits CPCB and links
https://cpcb.nic.in/ and https://app.cpcbccr.com/AQI_India/ (**VERIFIED**).
Instrument-level QA/QC flags are not included in the CSV (**UNKNOWN**).

### 1.4 Audit findings that shape the pipeline

* 543 rows have AQI > 500 (93 > 1000), 412 of them in Ahmedabad; the six study
  cities contribute 89. AQI is therefore **not** the target; PM2.5 is (D13).
* No negative concentrations; zeros only in NOx/CO/Benzene/Toluene/Xylene and
  kept as plausible sub-detection values.
* `city_day` PM2.5 is 15.57% missing overall; the six-city PM2.5 coverage is
  0.1% (Delhi), 9.2% (Gurugram), 10.5% (Amritsar), 4.9% (Chandigarh),
  1.1% (Jaipur), 5.1% (Lucknow).
* Chandigarh has no rows before 2019-09-02, so it has **0** training rows and
  289 test-day PM2.5 values; it stays in the descriptive analysis and is
  excluded only from training, not silently.
* Six-city totals: 8,336 daily rows, 7,923 with PM2.5.

### 1.5 Cleaning plan for Stage 2/3

Stage 2 operations (items 1-3, 5-6) were executed on 2026-11-26; the
measured results are in section 7. Lag features (item 4) were subsequently built
in Stage 3 and are documented in section 8.

1. Read `city_day.csv`, keep the six cities, parse `Date`.
2. Set `AQI` to null where `AQI > 500` (`config.AQI_INVALID_ABOVE`); keep the
   row because PM2.5 on it can be valid.
3. Keep zeros; do not clip concentrations; do not impute PM2.5.
4. Build lag features from actual observations only; a lag that crosses a
   missing day is null, not filled.
5. Parse `station_day.csv` for station-level robustness checks; join
   `stations.csv` with `encoding="utf-8-sig"`.
6. Recompute and record row counts and null percentages before/after every
   operation in `results/metrics.json`.

The hourly tables are audited but **not used** in the daily pipeline.

## 2. Weather (Open-Meteo)

### 2.1 Acquisition

`scripts/download_weather.py` was run on 2026-11-26:

```
GET https://archive-api.open-meteo.com/v1/archive
    ?latitude=<city lat>&longitude=<city lon>
    &start_date=2015-01-01&end_date=2020-12-31
    &hourly=temperature_2m,relative_humidity_2m,wind_speed_10m,
            wind_direction_10m,precipitation
    &wind_speed_unit=kmh&timezone=Asia/Kolkata
```

* Three attempts per city with 5/10/15 s backoff; a failure exits non-zero,
  never writes placeholder data.
* The raw JSON is written unchanged; a `_request` object is added recording the
  requested coordinates, dates, variables and timezone (the API response does
  not include the request).
* Current state verified by re-running the script: all six files exist and are
  skipped with printed sizes, exit 0 (2026-11-26).
* Downloaded **2026-11-26 12:35-12:36 IST** (file mtimes).

### 2.2 What the numbers are

Open-Meteo serves reanalysis/model data on a regular grid. The default
**Best Match** "combines IFS HRES, ERA5 and ERA5-Land seamlessly"
(**VERIFIED** from the docs). ERA5 is 0.25 deg, ERA5-Land 0.1 deg, IFS HRES
about 9 km. The response returns the nearest grid cell, so the returned
latitude/longitude are close to, but not equal to, the city coordinates
(largest offset in the set is about 0.05 deg). Elevation is returned per cell.

The JSON does not say which model produced each hour; the per-hour model is
**UNKNOWN**, and the series is not guaranteed to be model-homogeneous across
2017.

### 2.3 Hourly to daily (plan, D9)

For each city and local day (IST):

* temperature, RH, wind speed: arithmetic mean of the 24 hourly values;
* precipitation: sum of the 24 hourly values;
* wind direction: **circular vector mean** - convert each hourly direction
  `d` to (east, north) = (sin d, cos d), average the components, then
  `atan2(mean_east, mean_north)` back to compass degrees. A plain arithmetic
  mean would be wrong (350 deg and 10 deg are 20 deg apart, not 340).

Resulting daily fields: `temp_mean_c`, `rh_mean_pct`, `wind_speed_mean_kmh`,
`wind_dir_from_deg`, `precip_sum_mm`. All six cities have 2,192 complete days
and 0 nulls, so no interpolation is needed.

### 2.4 Interpretation limits

* 10 m wind is a proxy for the smoke transport layer, not a measurement of it.
* The vector mean can be ill-defined on days with rapidly rotating winds; Stage 3
  records the magnitude of the mean vector as `wind_resultant` / vector strength
  and retains the limitation.
* Reanalysis smooths local circulations (valley/urban effects); this is a
  documented limitation, not something corrected by post-processing.

## 3. Fire detections (NASA FIRMS) - acquisition record

**Status: downloaded and audited 2026-11-26.** The user supplied the MAP_KEY
locally through a hidden prompt; it was held only in `FIRMS_MAP_KEY` for that
terminal session and was never stored, printed or written to the manifest. The
audit below is computed from the 439 files on disk.

### 3.1 Request shape (as executed)

* Source: `VIIRS_SNPP_SP` (VIIRS S-NPP 375 m, standard processing; FIRMS ML
  product VNP14IMGML, Collection 2).
* Bounding box (west, south, east, north): `70.0, 24.0, 84.0, 34.5`.
* Period: 2015-01-01 .. 2020-12-31 = **2,192 days**.
* Chunk: at most **5 days** per request (hard API limit) -> **439 requests**
  (438 five-day chunks and one two-day chunk, 2020-12-30..2020-12-31).
* Delay 1.5 s between requests; timeout 180 s; the API allows 5,000
  transactions per 10 min.
* One CSV per chunk: `firms_VIIRS_SNPP_SP_<start>_<days>d.csv`; a manifest
  `_download_manifest.csv` records chunk start/end, row count, file bytes,
  status and a redacted detail string for every attempt.
* The chunk plan is asserted in code before the first request: 439 chunks,
  2,192 unique days, contiguous, no overlaps, no chunk longer than 5 days.
* Resumable: an existing chunk is skipped only after it passes the same
  validation as a fresh response. A partial or invalid file is re-downloaded,
  and new files are written to `.part` then atomically renamed, so an
  interrupted process cannot leave a file that looks complete.
* Every response is validated before saving: one of the documented FIRMS
  schemas, constant field count per row, confidence in {L,N,H}, and for the web
  schema satellite `N` / instrument `VIIRS`. HTML/error bodies are rejected. A
  format failure stops the run with exit 4 instead of saving bad data;
  HTTP/request failures are recorded and the run continues (exit 1).
* The MAP_KEY is read from `FIRMS_MAP_KEY` (a `--key` argument is an
  alternative), never printed, never written to the manifest, and redacted
  from exception text in case a requests error embeds the URL.

### 3.2 Why standard processing

The ML archive uses final satellite position and calibration, includes
granules missing from NRT, removes data degraded by spacecraft manoeuvres and
has an extra P.I. quality-control layer. It lags by 2-3 months, which is
irrelevant for a 2015-2020 historical study. (**VERIFIED**, FIRMS FAQ.)

### 3.3 What the download actually produced (measured)

* **439/439 chunks** present, one shared 15-column header, **1,427,538**
  detections, **110,596,331 bytes** (110.60 MB). Manifest: 439 attempts, all
  `ok`, 0 failures. Corpus SHA-256
  `4a501c24f7ee1e974b3ebf84fb3bf46be6eda035520d6c54bd1d39960863a851`.
* Acquisition dates 2015-01-01 .. 2020-12-31; **2,190** distinct dates and two
  dates with zero detections (2019-07-27, 2019-08-01). Per-year counts:
  2015 189,732; 2016 312,051; 2017 223,191; 2018 246,966; 2019 237,512;
  2020 218,086.
* The response is the **14 documented web columns plus a trailing `type`**
  (15 total), not the 29-field ML form. `confidence` is stored lowercase
  (`l`/`n`/`h`); `version` is `2` in every row; `satellite` is `N` and
  `instrument` is `VIIRS` in every row.
* Quality: 0 nulls in every column, 0 exact duplicates, 0 key duplicates, 0
  invalid dates, 0 invalid HHMM times, 0 rows outside their own chunk range,
  0 points outside the bbox.
* Detail and the full distributions are in `docs/DATASET_CATALOG.md` 3 and
  `docs/data_audit.md` 1.

### 3.4 Quality and duplicate handling

Executed in Stage 2 (2026-11-26): 0 exact and 0 key duplicates were removed,
261,498 detections changed calendar day under the IST shift, 181,136
low-confidence detections were excluded, and **item 2 (the `type == 0`
filter) was deliberately not applied** - all type values are kept. Stage 3 later
built both all-types and type-0-only variants and measured their sensitivity
(D31). Item 5 (upwind aggregation) was also executed in Stage 3; section 8
records the result rather than a plan.

1. Keep detections with `confidence` in {N, H} (`config.FIRE_CONFIDENCE_CLASSES`),
   after uppercasing the stored lowercase letters. VIIRS confidence is
   categorical; the numeric 0-100 field belongs to MODIS. Low-confidence
   daytime pixels are associated with sun glint/water and a brightness-
   temperature anomaly below 15 K (User Guide 1.2; FIRMS FAQ). Any hot-soil or
   industrial-heat explanation is an inference, not a source statement.
2. **Not applied to the canonical Stage 2 fire table; executed as a Stage 3
   sensitivity variant (D31).** The type-0 rollup keeps `type == 0` (presumed
   vegetation fire) and drops volcano/static-source/offshore rows. The downloaded
   web schema contains lowercase `type`, so the filter is available, but it is
   **provisional**: every row reports `version=2`, which does not establish the
   within-collection product version. v3 is expected
   from the November-2026 download date but is **NOT VERIFIED** from the CSV,
   and User Guide 1.2 section 6.1 records a v1/v2 type-2 to type-0
   mislabelling bug fixed in v3. On the raw corpus the filter would remove
   38,643 type-2 and 279 type-3 rows (38,028 and 257 after keeping N/H); this
   is a product class, not a land-use label. All types remain in the canonical
   Parquet; Stage 3 built and compared the all-types and type-0-only variants
   (D31) and must not claim that all type classifications are correct.
3. Deduplicate exact rows, then on
   `(latitude, longitude, acquisition timestamp, satellite)`; write the number
   removed to `results/metrics.json`. Measured on the raw corpus: 0 exact and
   0 key duplicates, so this step removes nothing here but stays in the
   pipeline for future refreshed downloads. Overlapping orbits can repeat a
   detection; collapsing on the key is the documented policy.
4. Convert `acq_date`/`acq_time` from UTC to IST before assigning a local day
   (see 4.2), so an evening burn is not shifted to the previous date.
5. Aggregate to city-day: counts and FRP sums within 300 km, upwind subset
   with the wind-from direction within +/-45 deg of the bearing to the fire
   (D8). Keep the wind-blind count as the control variable.

## 4. Cross-dataset alignment

### 4.1 Keys and resolutions

| dataset | key | time | timezone | period |
|---|---|---|---|---|
| AQI city_day | `City` + `Date` | daily | IST assumed (no field) | 2015-01-01 .. 2020-07-01 |
| AQI station_day | `StationId` + `Date` | daily | IST assumed | 2015-01-01 .. 2020-07-01 |
| Weather | `City` + derived day | hourly -> daily | IST (explicit in request/response) | 2015-01-01 .. 2020-12-31 |
| FIRMS | lat/lon + acquisition time | per detection | UTC (`acq_time`) | 2015-01-01 .. 2020-12-31 (1,427,538 detections; 2,190 dates) |

City names join directly between the AQI CSVs and `src/config.py` (the six
names are identical in both). The weather file stem is the same city name.
Fires join spatially, not by name.

### 4.2 Timezone and date policy

* AQI daily dates are treated as IST calendar days (**INTERPRETED**; CPCB
  reporting convention).
* Weather is explicitly IST.
* FIRMS acquisition timestamps are UTC. Each detection is shifted +05:30 and
  assigned to the local IST day (D19), so a 23:00 UTC detection becomes 04:30
  IST the next day. This keeps all three datasets on the same local day; the
  alternative (raw UTC date) would systematically shift late-evening fires by
  one day. Measured in Stage 2: 261,498 retained detections change day (all
  night-time rows; 0 of 984,904 daytime rows). `acq_ts_utc` remains the true
  instant, `acq_ts_ist` is the wall-clock label and `date_ist` is the Stage 3
  join key (D30, section 7.5).

### 4.3 Window mismatch is intentional

* AQI ends **2020-07-01**; fires and weather end **2020-12-31**.
* The modelling table can only exist where PM2.5 exists (2015-01-01 ..
  2020-07-01).
* Fire data for 2020 H2 is kept for descriptive seasonal trends, not for
  supervised training/testing. This is why the fire download does not stop at
  2020-07-01 (D2).

### 4.4 Missing data policy across joins

* No interpolation of PM2.5; a city-day without PM2.5 has a null target and is
  excluded from supervised fitting, not filled.
* Weather is complete, so it never forces a drop on its own.
* Fire features are counts/sums and are defined as 0 when no detection is
  present inside the radius. A missing fire *file* (download failure) is
  different from zero detections and will fail the pipeline rather than be
  treated as zero.
* Lags use the actual previous calendar days; if the target or a lag is
  missing, the lag is null, never imputed.

## 5. Usage inside Airtrace

| stage | dataset use |
|---|---|
| 2 | ETL: AQI city_day/station_day, weather daily, fire QC -> partitioned Parquet |
| 3 | Upwind fire features per city-day; lag features |
| 4 | Descriptive analysis: seasonal cycles, six-city coverage, fire trends |
| 5 | Models: persistence baseline, linear regression, tree ensemble; time split |
| 6 | Pandas vs Spark benchmark on the same wind-aware aggregation |
| 7 | Dashboard: city selection, date range, fire map, PM2.5 series |
| 8 | Report and viva: all numbers traced to `results/` |

## 6. Verification evidence (this checkpoint)

| check | result |
|---|---|
| `python scripts/audit_data.py` | exit 0; wrote `docs/data_audit.md` and `results/data_audit_summary.json` |
| zip CRC test | `None` (valid) |
| extracted vs zip | 5/5 files size and CRC-32 match, `EXTRACTED_MATCHES_ZIP=True` |
| weather re-run (no `--force`) | 6 files skipped with printed sizes, exit 0 |
| fire download | 439/439 chunks on disk, manifest 439 attempts all `ok`, 0 failures |
| fire corpus | 1,427,538 detections in 110,596,331 bytes; SHA-256 `4a501c24...63a851` |
| fire coverage | 2015-01-01 .. 2020-12-31; 2,192 days, 0 missing chunks, 0 overlaps, 2 zero-detection dates |
| fire schema | one 15-column header in all 439 files (14 documented web columns + `type`); confidence stored lowercase |
| fire quality | 0 nulls, 0 exact/key duplicates, 0 invalid dates/times, 0 points outside bbox |
| fire key handling | env-only, never printed or written; manifest details redacted (`leaked: False` in tests) |
| duplicate keys | 0 in all four AQI tables |
| station join | 0 station-day rows unmatched to `stations.csv` |
| null weather | 0 in all five variables, all six cities |

Commands (from the project root):

```bash
python scripts/audit_data.py
python scripts/download_weather.py          # no-op if files exist
python scripts/download_fires.py            # resumes; skips already-valid chunks
```

## 7. Stage 2 ETL - executed 2026-11-26

All numbers below were printed by the scripts in this run and stored in
`results/metrics.json` (`stage2_etl`) and `results/stage2_validation.json`.
Raw files were opened read-only.

Environment: Spark 4.3.0 local[4], Hadoop client 3.5.0, Java 25, Spark
session timezone UTC, Snappy Parquet.

Commands (from the project root):

```bash
python src/etl_fires.py
python src/etl_aqi.py
python src/etl_weather.py            # re-run with --replace after a display fix
python scripts/verify_stage2.py
```

Console logs: `results/etl_fires.log`, `results/etl_aqi.log`,
`results/etl_weather.log`, `results/stage2_validation.log`.

### 7.1 Fires -> `data/processed/fires/`

| step | rows |
|---|---:|
| chunk files read | 439 |
| input detections | 1,427,538 |
| exact duplicates removed | 0 |
| key duplicates removed | 0 |
| confidence N / H / L | 1,203,708 / 42,694 / 181,136 |
| low-confidence excluded (L) | 181,136 |
| **output (N + H)** | **1,246,402** |

* Timestamp: `acq_date` + zero-padded `acq_time` parsed as **UTC** gives
  `acq_ts_utc`, the true instant. `acq_ts_ist` is the IST wall-clock label
  (`acq_ts_utc + 05:30` stored in a timestamp; correct only under the UTC
  session), not a second instant; `date_ist` is the local calendar day and the
  Stage 3 join key (D30, 7.5). 261,498 detections change calendar day under
  the shift: all 261,498 night-time rows and 0 of the 984,904 daytime rows
  (verified from the written table).
* `confidence` is trimmed and uppercased; only N and H are kept.
* **Every `type` value is kept** (0: 1,208,117; 2: 38,028; 3: 257). Type 1
  does not occur anywhere in the raw corpus, so its absence is not caused by
  the confidence filter. The `type == 0` filter is not applied to the canonical
  Stage 2 table; Stage 3 completed the with/without comparison (D31).
* `year`/`month` come from `date_ist`; output date range
  **2015-01-01 .. 2021-01-01** (the final 142 detections are 2020-12-31 UTC
  evening burns that fall on 2021-01-01 IST). Because the request window is
  UTC, the first local day is incomplete: IST 2015-01-01 contains daytime
  detections only, because its night overpass fell on 2014-12-31 UTC and was
  never requested.
* 0 nulls in all 20 columns.
* Partitions: 7 year folders, 73 year-month folders, 511 Parquet files
  (7 per month partition), 43,702,398 bytes logical.
* Columns: latitude, longitude, bright_ti4, bright_ti5, scan, track, frp,
  satellite, instrument, version, confidence, daynight, type, acq_time_utc,
  acq_ts_utc, acq_ts_ist, date_utc, date_ist, year, month.

### 7.2 Air quality -> `data/processed/aqi/`

| step | rows |
|---|---:|
| `city_day.csv` input | 29,531 |
| six study cities kept | 8,336 |
| other 20 cities not carried into this table | 21,195 |
| negative concentrations nulled | 0 (none exist) |
| AQI > 500 nulled (AQI and bucket; row kept) | 89 |
| **output** | **8,336** |

* Per-city output rows: Delhi 2,009; Gurugram 1,679; Amritsar 1,221;
  Chandigarh 304; Jaipur 1,114; Lucknow 2,009. No city was dropped.
* PM2.5 nulls 413 (4.95%); PM10 3,102 (37.21%); AQI 561 (6.73%, the 472
  originally missing plus the 89 invalid); Xylene 5,677 (68.10%). Full table
  in `results/metrics.json`.
* After cleaning `max(AQI) = 498`; the index ceiling is enforced, while no
  pollutant concentration was clipped.
* `city_lat`/`city_lon` are joined from `src/config.py` (lookup, not a
  measurement).
* Date range 2015-01-01 .. 2020-07-01; 6 year folders, 67 year-month
  folders, 67 Parquet files, **836,762 bytes logical** (~0.80 MiB). The larger
  `1.1 MB` figure is the allocated on-disk size (`du -sh`), which includes
  filesystem block rounding; the other tables here are quoted in logical
  bytes.

### 7.3 Weather -> `data/processed/weather/`

| step | rows |
|---|---:|
| JSON documents | 6 |
| hourly rows after flattening | 315,648 |
| per city | 52,608 each |
| duplicate (City, timestamp) | 0 |
| nulls in the five variables | 0 |

* `time_local` is the response's IST wall clock (2015-01-01 00:00 ..
  2020-12-31 23:00) stored as a timestamp; it is a wall-clock label, not the
  instant. `ts_utc` is the true instant derived with an explicit Asia/Kolkata
  conversion (2014-12-31 18:30 .. 2020-12-31 17:30 UTC). `date_local` is the
  Stage 3 join key (D30, 7.5).
* Model grid coordinates/elevation are stored separately from the requested
  city coordinates; largest offset is 0.045 deg (Chandigarh longitude,
  Jaipur longitude).
* Partitions by local `year`/`month`: 6 year folders, 72 year-month folders,
  216 Parquet files, 4,877,299 bytes.
* Units: degC, %, km/h, degrees-from, mm.

### 7.4 Verification and output safety

`scripts/verify_stage2.py` re-hashed all 12 AQI/weather files and re-built
the 439-file fire corpus fingerprint; both match the Stage 1 values
(corpus `4a501c24...63a851`). It re-opened all three tables: 1,246,402 /
8,336 / 315,648 rows, per-city AQI counts, AQI ceiling, and weather nulls all
match. `results/stage2_validation.json` records `all_passed: true`.
Each ETL refuses to overwrite an existing output unless `--replace` is given;
with `--replace`, the previous directory is renamed to
`<name>.__previous-<timestamp>` rather than deleted. That is why
`data/processed/weather.__previous-20261126-213523/` exists: the first weather
write used Python-side timestamp rendering for its coverage line; the fix
formats inside Spark, and the table was rewritten. The current output is the
verified one.

### 7.5 Timestamp semantics in the processed tables

Spark's `TimestampType` stores an instant and carries no timezone. The tables
therefore contain two kinds of time column, and they must not be treated as
interchangeable:

| table | true UTC instant | local wall-clock label | local date (join key) |
|---|---|---|---|
| fires | `acq_ts_utc` | `acq_ts_ist` | `date_ist` |
| weather | `ts_utc` | `time_local` | `date_local` |
| AQI | - | - | `Date` (IST by CPCB convention) |

* The wall-clock labels store `instant + 05:30` in a timestamp, so they show
  the intended IST clock only when formatted under a session whose
  `spark.sql.session.timeZone` is `UTC`. Measured: `acq_ts_ist - acq_ts_utc` =
  +19,800 s on every fire row and `ts_utc - time_local` = -19,800 s on every
  weather row.
* The session timezone is set to UTC in `src/etl_common.py`, and `get_spark()`
  asserts it after session creation; the ETLs refuse to run otherwise.
* Stage 3 joins use `date_ist` (fires), `Date` (AQI) and `date_local`
  (weather); never the timestamp columns and never the partition folder alone.
* Local hours must not be derived by collecting timestamps into Python or
  pandas: PySpark `collect()` converts through the OS timezone (IST on this
  machine), so an 08:00 wall-clock label was returned as 13:30. Format or
  extract hours inside Spark (`date_format`, `hour`) instead.

See D30 for the decision.

## 8. Stage 3 - upwind fire features and weather alignment (executed 2026-11-26)

Scope: build daily city-level fire, weather and lag features from the Stage 2
Parquet. No raw file, Stage 2 table or previously approved decision was
changed; no model was trained and no dashboard was built.

### 8.1 Inputs, window and integrity baseline

Before the first write, `src/join_features.py` records a file-level
fingerprint of the three Stage 2 tables (files, bytes, per-file SHA-256) in
`results/stage3_input_snapshot.json`: fires 1,024 files, AQI 136, weather 434.
It then re-reads:

| input | rows | check |
|---|---:|---|
| fires (`data/processed/fires`) | 1,246,402 | equals Stage 2 metrics |
| AQI (`data/processed/aqi`) | 8,336 | equals Stage 2 metrics |
| weather (`data/processed/weather`) | 315,648 | equals Stage 2 metrics |

The feature window is **2015-01-01 .. 2020-12-31** (D33). The fire table holds
142 detections on IST 2021-01-01 (a UTC 2020-12-31 evening effect); at 300 km
they form 92 city-pairs (80 in Variant B), all without a weather row, so they
are counted as excluded and left out of the daily tables. In-window
detections: 1,246,260.

### 8.2 Geometry (D8)

Coordinates come from `src/config.py` (a lookup, not a measurement). For each
detection and each city:

* a conservative lat/lon bounding box is applied first (pad_lat = R/110 deg,
  pad_lon = R/(111.320 cos(lat_max)), which is never narrower than a 300 km
  disk);
* great-circle distance uses the haversine formula with the IUGG mean radius
  R = 6,371.0088 km; pairs are kept when distance <= 300 km (inclusive);
* the initial bearing city -> detection is `atan2(y, x)` normalised with
  `pmod(..., 360)` into [0, 360);
* upwind means the circular difference between that bearing and the wind-from
  direction (short arc, `pmod`) is <= 45 deg, inclusive. Absolute subtraction
  is never used.

Measured: 2,570,913 pairs (Variant A) and 2,536,705 (Variant B), 0 invalid
geometries. Pairs per city (A): Amritsar 705,162, Chandigarh 678,826, Delhi
442,892, Gurugram 420,589, Lucknow 228,563, Jaipur 94,881.

`scripts/test_geometry.py` checks 11 hand-computable cases (equator degree
length, Delhi-Amritsar symmetry, Spark-vs-Python, cardinal bearings, the
45 deg boundary at 45.0000/45.0001, null wind, the 300 km boundary, circular
mean at the 0/360 wrap, R = 0 for four cardinals). All pass.

### 8.3 Hourly wind matching (D32)

Each detection is matched to the weather row with
`date_ist = date_local` and `hour(acq_ts_ist) = hour(time_local)`; hours are
extracted inside Spark from the wall-clock labels (D30). This is the
top-of-hour record covering the acquisition minute, i.e. under 60 minutes
before the detection. Wind direction is **from**. Measured: every one of the
2,570,821 in-window pairs matched (0 unknown); no (city, hour) weather row is
duplicated.

### 8.4 Daily aggregation

A complete 6-city x 2,192-day grid is built first (13,152 rows). Fire counts
are aggregated onto it:

* `fires_total_300km`, matched/unknown split, upwind/non-upwind split and FRP
  sums; `frp_upwind_weighted_300km` sums FRP / max(distance_km, 1).
* A city-day with no detection is a **true zero**: the counts are 0 and the
  FRP sums 0, while `frp_mean_300km`/`frp_max_300km` are null (no value to
  average). No missing weather is turned into 0; had a pair lacked wind,
  upwind would be null and the pair counted as unknown (0 such rows).
* Weather is aggregated per city-day: 24 records, means, precipitation sum,
  and a circular mean direction from the mean sine/cosine, with vector
  strength R (D9). All 13,152 city-days are complete.
* AQI is left-joined on (City, Date); absent rows leave PM2.5 and lags null.
  Measured: 8,336 city-days present; 413 PM2.5 nulls among them (the Stage 2
  count); 0 non-null PM2.5 where no AQI row exists.
* `fire_coverage_complete` is false only for 2015-01-01.

Lags are `lag()` over `Date` within `City` on this complete grid: fire/FRP
lags 1-3, PM2.5 lags 1 and 7, and a strict 7-day trailing PM2.5 mean that is
null unless all seven previous days have a value (D33).

Measured seasonal shape (mean fires per city-day, Variant A): November 889.89,
October 543.24, May 420.41, July 5.41, August 2.38. The
October-November peak matches the known stubble-burning calendar; this is a
description of the data, not a causal result.

### 8.5 Two fire variants (D31)

Both variants are written from one run, with the same geometry, matching,
aggregation and lags:

| variant | pairs in window | upwind | total FRP (MW) | upwind FRP (MW) |
|---|---:|---:|---:|---:|
| A all types | 2,570,821 | 930,089 | 15,371,320.80 | 5,821,338.74 |
| B type 0 | 2,536,625 | 920,866 | 15,315,430.61 | 5,804,924.67 |

Upwind share is 36.18% (A) and 36.30% (B). The full city/month comparison,
including the 1.33% overall loss and the uneven seasonal effect (August
40.5%), is in `results/type_filter_sensitivity.csv` and
`docs/TYPE_FILTER_SENSITIVITY.md`. Both variants are kept side by side; no
claim is made that type 0 is the correct filter.

### 8.6 Outputs

`data/processed/features/`, partitioned by local `year`/`month`, Snappy
Parquet, one data file per partition (72 partitions per table):

| table | rows | columns | files on disk | bytes |
|---|---:|---:|---:|---:|
| city_weather_daily | 13,152 | 11 + year/month | 146 | 721,260 |
| fire_city_daily_all_types | 13,152 | 15 + year/month | 146 | 975,298 |
| fire_city_daily_type0 | 13,152 | 15 + year/month | 146 | 951,795 |
| city_daily_features_all_types | 13,152 | 45 + year/month | 146 | 3,017,850 |
| city_daily_features_type0 | 13,152 | 45 + year/month | 146 | 2,972,803 |

Column definitions are in `docs/DATA_DICTIONARY.md` section 10. The writer
keeps any previous output as `.__previous-<timestamp>`; the tables above are
from the final verified run.

### 8.7 Verification

`scripts/verify_stage3.py` re-runs the 11 geometry tests, re-hashes the 12
raw AQI/weather files and the 439-file fire corpus, compares the Stage 2
inventory with the snapshot, re-reads the Stage 2 row counts, rebuilds all
2.57M pairs and reconciles every count and FRP sum with both written variants,
recomputes three city-days from their 24 hourly values in Python, and
recomputes every lag column. 48 checks, all passing;
`results/stage3_validation.json` -> `all_passed: true`. Log:
`results/stage3_validation.log`.

Concretely it confirms, among others: variant counts 2,570,821 / 2,536,625 and
upwind counts 930,089 / 920,866 match a fresh pair build; total and upwind FRP
match to the cent; B <= A on every city-day; upwind + non-upwind + unknown =
total and upwind + non-upwind FRP = total FRP on every row; the UTC/IST
offsets are exactly +19,800 s / -19,800 s on every row; no lag value differs
from the earlier calendar day; 0 non-null PM2.5 outside AQI coverage; 2015-01-01
is the only incomplete fire day; and every city has 2,192 days.

### 8.8 Boundary

No model training, benchmarking, dashboard, deployment or raw-data change was
performed. The next stage is Stage 4 and requires explicit approval.

## 9. Stage 4 - descriptive analysis (executed 2026-11-26, Checkpoint 1)

Stage 4 runs as approved checkpoints; this section covers Checkpoint 1 only.
Nothing here retrains, rewrites or filters the Stage 3 tables: `src/analysis.py`
reads `data/processed/features/city_daily_features_all_types` and writes new
result files.

### 9.1 Definitions

* **Fire monthly mean**: for each city and calendar month 1-12, the mean of
  `fires_total_300km` (and `fires_upwind_300km`, `frp_upwind_300km_sum`) over
  every city-day in that month across 2015-2020. Because the FIRMS request
  covers all 2,192 days, a zero is a measured zero. The six-city average is an
  activity index over overlapping disks, not a count of distinct fires.
* **PM2.5 monthly mean**: same grouping but restricted to full years
  2015-2019 and to rows with a PM2.5 value. 2020 stops on 2020-07-01, so
  including it would mix a truncated summer-only year into the calendar months.
* **Exceedance**: `pm25_ugm3 > 60.0` (strict), where 60.0 is the CPCB NAAQS
  24-hour standard (`PM25_STANDARD_24H_UGM3`). Exactly two readings equal 60.0,
  so the strictness changes the total (4,572 vs 4,574).
* **Full window**: 2015-01-01..2020-12-31 (all feature rows; PM2.5 exists only
  until 2020-07-01).
* **Common window**: 2019-09-02..2020-07-01, the span in which all six cities
  have PM2.5 (Chandigarh starts 2019-09-02).
* **Pooled mean**: unweighted mean of the six per-city means (not row-weighted,
  not population-weighted).

### 9.2 Outputs

| file | rows | content |
|---|---:|---|
| `results/monthly_fires.csv` | 72 | city x month: city-days, mean total/upwind fires, mean upwind FRP |
| `results/yearly_fires_pm25.csv` | 36 | city x year: days, PM2.5 days, mean PM2.5, mean fires |
| `results/monthly_pm25.csv` | 64 | city x month (2015-2019): days, years, mean/median/max, days and % > 60 |
| `results/city_pm25_summary.csv` | 12 | per city for the full window and the common window |

`monthly_pm25.csv` has 64 rather than 72 rows because Chandigarh has no PM2.5
before 2019-09-02, so its Jan-Aug cells do not exist; no cell is filled.

Figures in `results/figures/` (matplotlib, Agg): monthly fires (total and
upwind), monthly PM2.5 by city, monthly PM2.5 time series 2015-2020 (months
with >= 20 PM2.5 days), and a city x month PM2.5 heatmap for 2015-2019.

### 9.3 Verification

`scripts/verify_stage4.py` recomputes all four tables from the Parquet with
pyarrow + pandas, independent of `src/analysis.py`, and compares every cell
(tolerance 5e-4 for rounding). It also confirms Stage 3 still passes 48/48,
Stage 2 and Stage 3 tables are unchanged since their snapshots, PM2.5 non-null
rows equal 8,336 AQI rows minus 413 nulls, the Delhi November mean times its
day count equals the raw 172,669 detections, the 60 ug/m3 comparison is strict,
the 439 FIRMS chunks cover the window and reconcile 1,427,538 downloaded rows
through Stage 2 to 1,246,402, and the figures are real PNGs. 23 checks, all
passing; `results/stage4_validation.json` -> `all_passed: true`.

### 9.4 Boundary

No lag correlation, regression, clustering, prescriptive rule, forecasting
dataset or model was produced. Raw data and all Stage 2/Stage 3 Parquet are
unchanged. Checkpoint 2 requires explicit approval.

## 10. Stage 4 - correlation and lag analysis (executed 2026-11-26, Checkpoint 2)

Inputs are the same read-only feature table as section 9
(`city_daily_features_all_types`, 13,152 city-days). Nothing in Stage 2/3 is
rewritten.

### 10.1 Definitions

* **Lag direction.** Lag k pairs PM2.5 on date t with the fire count on date
  t-k. Positive k = fires precede the PM2.5 reading. Lags 0-5 cover same-day
  and one to five days earlier; future fires (t+k) are never used.
* **Completeness.** Pearson r is computed per city and metric on
  pairwise-complete rows: a city-day enters only when PM2.5 and the lagged
  fire count are both present. No PM2.5 value is filled, and the fire counts
  are complete (Stage 3), so n = PM2.5 days minus the few days at the start of
  a record where the lag does not exist.
* **Uncertainty.** `r_ci_low`/`r_ci_high` and `p_approx_fisher_z` come from
  the Fisher z transform with sqrt(n-3). They assume independent observations;
  daily series are autocorrelated, so they are optimistic and are not used as
  a decision rule.
* **Pooled (secondary).** For each metric and lag, PM2.5 and the lagged fire
  count are centred within each city on the same pairwise rows, then all six
  cities are stacked and one r is computed. Equal weight per city-day; no
  population weighting; seasonality remains.
* **Grid fact used by the producer.** Every city has exactly 2,192 contiguous
  calendar days, so shifting k rows within a city equals shifting k days; the
  producer asserts this and replays the Stage 3 `_lag1..3` columns (0
  mismatches) before computing anything. The verifier rebuilds every pair
  with a date join instead.

### 10.2 Outputs

| file | rows | content |
|---|---:|---|
| `results/correlation_by_city.csv` | 72 | city x metric (total/upwind) x lag 0-5: n, r, 95% CI, approximate p |
| `results/correlation_pooled.csv` | 12 | metric x lag: n, n_cities, pooled within-city demeaned r, CI, p |
| `results/correlation_summary.csv` | 6 | per lag: mean per-city r for each metric, how many cities prefer upwind, pooled r |

Figures: `stage4_lag_curves_by_city.png` (two panels, one line per city) and
`stage4_lag_curves_pooled.png` (pooled demeaned total vs upwind).

### 10.3 Measured results (all from the run above)

Same-day (lag 0) Pearson r with PM2.5, per city:

| city | n | total fires | upwind fires | stronger |
|---|---:|---:|---:|---|
| Delhi | 2,007 | 0.407 | 0.386 | total |
| Gurugram | 1,525 | 0.257 | 0.250 | total (tie-like) |
| Amritsar | 1,093 | 0.321 | 0.256 | total |
| Chandigarh | 289 | 0.382 | 0.390 | upwind (tie-like) |
| Jaipur | 1,102 | 0.133 | 0.206 | upwind |
| Lucknow | 1,907 | 0.057 | 0.097 | upwind |

Highest r over lags 0-5: Delhi total 0.420 (lag 4), upwind 0.386 (lag 0);
Amritsar total 0.348 (lag 1), upwind 0.256 (lag 0); Gurugram both 0.257 / 0.250
(lag 0); Chandigarh total 0.391 (lag 5), upwind 0.390 (lag 0); Jaipur both at
lag 3 (0.167 / 0.270); Lucknow total 0.064 (lag 2), upwind 0.104 (lag 4).

Pooled within-city demeaned r, total: 0.254, 0.248, 0.249, 0.251, 0.250, 0.241
for lags 0-5 (n 7,923 to 7,918). Upwind: 0.267, 0.254, 0.240, 0.227, 0.238,
0.227. The pooled upwind value is higher only at lags 0 and 1 (by 0.014 and
0.007) and lower at lags 2-5 (by up to 0.024).

**Honest answer to the comparison.** Upwind fires are NOT systematically a
better correlate than total fires in this dataset. At the same day the
per-city mean r is 0.260 (total) vs 0.264 (upwind), with upwind stronger in
3 of 6 cities. Upwind is clearly higher in Jaipur (0.206 vs 0.133 at lag 0,
0.270 vs 0.167 at lag 3) and higher in Lucknow, which is the weaker city
overall; total fires are clearly higher in Delhi, Amritsar and Gurugram. The
lag curves are also nearly flat for Delhi (0.39-0.42 across all six lags),
which is more consistent with fires being a seasonal-activity proxy than with
a sharp one-to-three-day transport signal. No significance test of the
difference between two correlated correlations is performed, so these gaps
are descriptive.

### 10.4 Verification

`scripts/verify_stage4_correlation.py` uses pyarrow + numpy only and does not
call the producer's lag code: every pair is formed by joining
`fire_date + k days = pm25_date`, and r comes from `numpy.corrcoef`. 15 checks,
all passing; `results/stage4_correlation_validation.json` -> `all_passed:
true`. It confirms: all 72 cells (r, n, CI ordering, p range; worst |dr| =
4.9e-7), the pooled 12 values (worst |dr| = 4.6e-7), the summary counts, the
date grid, the stored `_lag1..3` replay (0 mismatches), the negative control
(published lag-k r equals fires(t-k) and differs from fires(t+k) in three
checked cells), inputs unchanged, figures and metrics consistency.

### 10.5 Boundary

No regression, clustering, prescriptive output or forecasting dataset exists
yet. Stage 5 training is not started. Raw data and Stage 2/3 Parquet are
unchanged. Checkpoint 3 requires explicit approval.

## 11. Stage 4 - regression analysis (executed 2026-11-27, Checkpoint 3)

Inputs are the read-only feature table `city_daily_features_all_types`
(13,152 city-days; 7,923 with PM2.5). The correlation outputs from section 10
are hashed before the run and verified unchanged afterwards. Decisions D37
(specification, leakage, features) and D38 (Chandigarh, pooled model, residual
uncertainty) govern this section.

### 11.1 Definitions

* **Outcome.** PM2.5 (ug/m3) on the target date. No same-day AQI-derived
  predictor, and no lagged PM2.5: this is a same-day association model, not a
  forecast (D37).
* **Predictors.** Same-day wind speed, temperature, relative humidity,
  precipitation, sine/cosine of the daily vector-mean wind direction; fires
  (total or upwind) on the same day and each of the three preceding days. Fire
  lags 0-3 are one collinear block and are not interpreted lag by lag.
* **Seasonal control.** 11 calendar-month dummies in every specification, so
  the fire coefficients identify within-month variation rather than the
  autumn seasonal cycle. Consequence: temperature is collinear with the month
  dummies (max VIF 11.6-18.4) and its coefficient is not separately
  interpretable.
* **Specifications.** `weather` = weather + month; `total` = weather + total
  fire lags 0-3; `upwind` = weather + upwind fire lags 0-3. All three use the
  same complete-case rows per scope (outcome, weather, wind and fire lag 0-3
  present; no imputation).
* **Split.** Fit on target-date years 2015-2018, evaluate on 2019-2020.
  Per-city fit rows begin when that city's AQI record begins.
* **Estimation.** OLS by least squares. Classical and HC1
  (heteroscedasticity-robust) standard errors; 95% intervals from the normal
  approximation; VIF; residuals diagnosed for autocorrelation,
  heteroscedasticity and shape. No regularisation, no log transform.
* **Pooled model.** Five cities with a training period (Chandigarh has none),
  additive city dummies with Delhi as reference, common slopes. Chandigarh is
  fitted separately in-sample only.

### 11.2 Outputs

| file | rows | content |
|---|---:|---|
| `results/regression_models.csv` | 21 | scope x specification: n, k, fit R2/adj R2/RMSE/MAE, test n/R2/RMSE/MAE, VIF max, residual diagnostics |
| `results/regression_coefficients.csv` | 443 | every term: coefficient, classical and HC1 SE, 95% CI (HC1), approximate p, standardized beta, VIF |
| `results/regression_comparison.csv` | 7 | per scope: R2 and RMSE for the three specifications, delta R2 and upwind-minus-total |

Figures: `stage4_regression_r2_by_spec.png` (evaluation-sample R2 for the
three specifications; Chandigarh hatched as in-sample) and
`stage4_regression_residuals.png` (pooled upwind held-out residuals: vs
fitted, distribution, Q-Q, mean by month).

### 11.3 Measured results (all from the run above)

Complete cases and fit/test rows:

| scope | complete | fit (2015-18) | test (2019-20) |
|---|---:|---:|---:|
| Delhi | 2,004 | 1,456 | 548 |
| Gurugram | 1,525 | 977 | 548 |
| Amritsar | 1,093 | 553 | 540 |
| Chandigarh | 289 | 0 | 289 (in-sample only) |
| Jaipur | 1,102 | 554 | 548 |
| Lucknow | 1,907 | 1,359 | 548 |
| pooled (5 cities) | 7,631 | 4,899 | 2,732 |

Fit and held-out fit quality, specification order weather / total / upwind:

| scope | R2 fit | adj R2 fit | R2 test | RMSE test | MAE test |
|---|---|---|---|---|---|
| Delhi | 0.641 / 0.688 / 0.697 | 0.636 / 0.683 / 0.692 | 0.503 / 0.544 / 0.537 | 54.97 / 52.62 / 53.03 | 40.47 / 38.20 / 39.17 |
| Gurugram | 0.152 / 0.179 / 0.185 | 0.137 / 0.161 / 0.167 | -0.336 / -0.319 / -0.357 | 71.03 / 70.58 / 71.59 | 61.97 / 60.93 / 61.78 |
| Amritsar | 0.157 / 0.195 / 0.192 | 0.130 / 0.163 / 0.160 | -0.336 / -0.217 / -0.276 | 31.79 / 30.35 / 31.07 | 24.03 / 22.34 / 23.15 |
| Jaipur | 0.459 / 0.465 / 0.475 | 0.442 / 0.444 / 0.454 | -0.330 / -0.447 / -0.391 | 22.31 / 23.27 / 22.82 | 17.73 / 18.32 / 18.36 |
| Lucknow | 0.585 / 0.590 / 0.588 | 0.580 / 0.584 / 0.582 | 0.225 / 0.192 / 0.212 | 50.00 / 51.06 / 50.41 | 38.46 / 39.70 / 38.94 |
| pooled | 0.396 / 0.414 / 0.424 | 0.394 / 0.411 / 0.421 | 0.213 / 0.234 / 0.233 | 51.46 / 50.76 / 50.81 | 40.27 / 39.72 / 39.74 |
| Chandigarh (in-sample) | 0.635 / 0.674 / 0.715 | 0.613 / 0.649 / 0.694 | - | 17.02 / 16.09 / 15.04 | 11.75 / 11.23 / 10.87 |

Incremental fit from the fire block on the evaluation sample (delta R2, and
upwind minus total):

| scope | delta total | delta upwind | upwind - total |
|---|---:|---:|---:|
| Delhi | +0.0415 | +0.0344 | -0.0071 |
| Gurugram | +0.0170 | -0.0211 | -0.0381 |
| Amritsar | +0.1189 | +0.0600 | -0.0590 |
| Chandigarh (in-sample) | +0.0388 | +0.0802 | +0.0414 |
| Jaipur | -0.1164 | -0.0608 | +0.0556 |
| Lucknow | -0.0329 | -0.0125 | +0.0204 |
| pooled | +0.0211 | +0.0197 | -0.0013 |

Same-day (lag 0) fire coefficient per city (units of PM2.5 per fire
detection, HC1 95% CI; in-sample for Chandigarh):

| scope | total | upwind |
|---|---|---|
| Delhi | 0.0347 [0.0097, 0.0596] | 0.0419 [0.0183, 0.0655] |
| Gurugram | 0.0463 [0.0199, 0.0727] | 0.0385 [0.0125, 0.0645] |
| Amritsar | -0.0013 [-0.0158, 0.0131] | 0.0428 [0.0066, 0.0790] |
| Chandigarh (in-sample) | 0.0072 [-0.0028, 0.0172] | 0.0213 [0.0054, 0.0372] |
| Jaipur | -0.0368 [-0.1255, 0.0518] | 0.1748 [-0.2112, 0.5608] |
| Lucknow | 0.0140 [-0.0060, 0.0341] | 0.0258 [-0.0243, 0.0758] |

Pooled fire block (HC1):

| specification | term | coef | 95% CI | std beta | VIF |
|---|---|---:|---|---:|---:|
| total | lag 0 | 0.0232 | [0.0096, 0.0368] | 0.125 | 4.57 |
| total | lag 1 | 0.0010 | [-0.0152, 0.0172] | 0.005 | 7.36 |
| total | lag 2 | 0.0011 | [-0.0157, 0.0179] | 0.006 | 7.33 |
| total | lag 3 | 0.0065 | [-0.0087, 0.0218] | 0.035 | 4.63 |
| upwind | lag 0 | 0.0361 | [0.0203, 0.0519] | 0.113 | 2.03 |
| upwind | lag 1 | 0.0225 | [0.0035, 0.0415] | 0.070 | 2.61 |
| upwind | lag 2 | 0.0068 | [-0.0098, 0.0234] | 0.021 | 2.62 |
| upwind | lag 3 | 0.0029 | [-0.0118, 0.0176] | 0.009 | 2.05 |

Pooled weather coefficients (weather specification): wind speed -2.364
[-3.059, -1.668] per km/h; temperature +3.012 [2.034, 3.990] per degC
(VIF 12.3); RH -0.053 [-0.275, 0.170] per point; precipitation -0.681
[-0.920, -0.443] per mm; wind sine -4.963 [-7.692, -2.234]; wind cosine
+2.350 [-1.792, 6.493].

Residual diagnostics on the evaluation sample: lag-1 autocorrelation 0.60-0.77
(pooled upwind 0.74), corr(|residual|, fitted) 0.44-0.63, residual mean
-10.9 to -49.9 ug/m3 in every held-out model (the 2019-2020 level is lower
than the fit period), and skew 1.0-2.1 in Delhi, Gurugram, Jaipur and the
pooled model (near zero in Lucknow and Amritsar, 0.15-0.82 in Chandigarh).
The residual-vs-fitted plot shows a funnel and curvature, so linearity in
levels is an approximation (LIMITATIONS), and HC1 intervals ignore the
autocorrelation.

**Honest answer to the comparison.** The fire block adds explained variance in
Delhi, Amritsar and the pooled model (delta R2 +0.017 to +0.119), is mixed in
Gurugram (+0.017 for total, -0.021 for upwind) and negative in Jaipur and
Lucknow. Upwind fires are not systematically better than total fires: total
wins in four of the six held-out scopes, upwind in two, and the pooled
difference is -0.001 (a tie at this precision). The pooled same-day upwind
coefficient is larger than the total one (0.036 vs 0.023) with a positive
one-day lag (0.022), while total fires show only a same-day association; that
is a difference in coefficient profile, not in predictive gain. The dominant
explained variation comes from season (month dummies) and weather. Nothing
here identifies a causal effect of stubble burning: fires, season, temperature
and humidity move together, the design has no intervention or instrument, and
the 2019-2020 level shift shows the relationship is not stable enough for a
naive levels extrapolation.

### 11.4 Verification

`scripts/verify_stage4_regression.py` uses pyarrow + numpy only and does not
call the producer's lag or fitting code: it rebuilds every fire lag by an
explicit calendar-date join, constructs the design by hand, fits by QR
decomposition, and computes VIF by auxiliary regressions. 25 checks, all
passing; `results/stage4_regression_validation.json` -> `all_passed: true`.
It confirms: Stage 2/3 inputs and the checkpoint-2 correlation outputs are
unchanged; the date-joined lags equal the Stage 3 `_lag1..3` columns (0
mismatches); inventory and the 2015-2018 / 2019-2020 boundary with no overlap
and zero Chandigarh training rows; all 443 coefficient rows (coef, classical
and HC1 SE, CI, standardized beta, p, VIF); all 21 models' fit and test R2,
adjusted R2, RMSE and MAE, including test metrics recomputed from the
published coefficients; residual autocorrelation and |residual|-vs-fitted; the
comparison table, metrics payload, leakage guard, output row counts and
figure bytes.

### 11.5 Boundary

No clustering, prescriptive analysis, forecasting dataset or Stage 5 model
exists. Raw data and Stage 2/3 Parquet are unchanged; the checkpoint-2
correlation outputs are byte-identical to their pre-checkpoint hashes.
Checkpoint 4 (city-month profiles) requires explicit approval.

## 12. Stage 4 - city-month K-Means clustering (executed 2026-11-27, Checkpoint 4)

Input is the read-only feature table `city_daily_features_all_types`
(13,152 city-days, six cities, 2015-01-01..2020-12-31). Every checkpoint 1-3
output and the three earlier `stage4_analysis` metrics sections are hashed
before the run (`results/stage4_checkpoint4_input_snapshot.json`) and verified
unchanged afterwards. Decisions D39 (unit, aggregation, features, scaling, K
rule, labels) and D40 (sensitivity, seasonal interpretation, Chandigarh)
govern this section.

### 12.1 Definitions

* **Unit.** One row per city x calendar month: 432 city-months. A month is
  analysed when PM2.5 was observed on at least 20 of its days (259); the
  other 173 are published with a reason (`no_pm25_observations` or
  `below_min_pm25_days`).
* **Aggregation.** PM2.5 monthly mean over the observed days only; missing
  readings are never filled with zero and nothing is interpolated. Fire means
  (total within 300 km, upwind +/-45 deg) and weather means use every day of
  the month; precipitation is the monthly total. The fire and weather archives
  are complete, so a zero fire day is a measured zero.
* **Features (seven).** `pm25_mean_ugm3`, `log_fires_total`
  (= log1p of the monthly fire mean), `log_fires_upwind`, `temperature_mean_c`,
  `rh_mean_pct`, `wind_speed_mean_kmh`, `precip_sum_mm`.
* **Scaling and model.** MLlib `StandardScaler(withMean=True, withStd=True)`
  (sample standard deviation, n-1) fitted on the 259 analysed months, then
  MLlib `KMeans(seed=42, initMode="k-means||", maxIter=100, tol=1e-6)`.
  Silhouette from `ClusteringEvaluator(squaredEuclidean)`; K=2..8 fitted.
* **K rule.** Highest mean silhouette among K whose smallest cluster holds at
  least 5% of the months.
* **Labels.** Descriptive names attached after inspecting the fitted centres,
  ordered by measured mean PM2.5, with a signature guard that aborts the run
  if the centres no longer match the described pattern. Cluster similarity is
  not causal.

### 12.2 Outputs

| file | rows | content |
|---|---:|---|
| `results/city_month_clusters.csv` | 259 | one row per analysed city-month: coverage, seven raw features, seven z-scores, cluster, label |
| `results/cluster_k_selection.csv` | 7 | per K: WSS, silhouette, observed clusters, min/max size, 5% feasibility, chosen flag |
| `results/cluster_scaler.csv` | 7 | per feature: mean and MLlib sample std |
| `results/cluster_profiles.csv` | 3 | per cluster: label, n, share, z centres, raw means |
| `results/cluster_by_city.csv` | 3 | cluster x city counts (six cities) |
| `results/cluster_by_month.csv` | 3 | cluster x calendar-month counts |
| `results/cluster_by_year.csv` | 3 | cluster x year counts |
| `results/cluster_sensitivity.csv` | 5 | primary + four variants: K scan best, silhouette, min cluster, ARI, matched centre shift |
| `results/cluster_anomaly_profiles.csv` | 3 | season-free anomaly clusters: sizes, months covered, z centres, raw means |
| `results/cluster_excluded_city_months.csv` | 173 | excluded city-months with days, coverage and reason |

Figures: `stage4_cluster_k_selection.png` (WSS elbow and silhouette with the
chosen K marked), `stage4_cluster_profiles.png` (z-centre heat map),
`stage4_cluster_scatter.png` (monthly PM2.5 vs log fire activity, coloured by
cluster and marked by city, with the CPCB 60 ug/m3 reference line),
`stage4_cluster_composition.png` (cluster membership by calendar month and by
city).

### 12.3 Measured results (all from the run above)

Inventory and coverage:

| | value |
|---|---|
| city-days | 13,152 |
| city-months | 432 |
| analysed (>= 20 PM2.5 days) | 259 |
| excluded | 173 (155 no PM2.5, 18 below 20 days) |
| analysed pm25_days range | 21-31 |

| city | analysed months | first | last | mean PM2.5 | excluded (of which no PM2.5) |
|---|---:|---|---|---:|---:|
| Delhi | 66 | 2015-01 | 2020-06 | 117.281 | 6 (5) |
| Gurugram | 49 | 2016-04 | 2020-06 | 115.094 | 23 (17) |
| Amritsar | 37 | 2017-03 | 2020-06 | 55.862 | 35 (31) |
| Chandigarh | 9 | 2019-10 | 2020-06 | 41.863 | 63 (61) |
| Jaipur | 36 | 2017-07 | 2020-06 | 54.602 | 36 (34) |
| Lucknow | 62 | 2015-04 | 2020-06 | 109.265 | 10 (7) |

K scan (seed 42, all figures from `cluster_k_selection.csv`):

| K | WSS (scaled) | silhouette | min size | max size | all clusters >= 5% | chosen |
|---:|---:|---:|---:|---:|---|---|
| 2 | 1323.636692 | 0.377785 | 110 | 149 | yes | |
| 3 | 876.869180 | 0.495761 | 64 | 108 | yes | yes |
| 4 | 738.064770 | 0.438532 | 49 | 75 | yes | |
| 5 | 650.209848 | 0.446568 | 15 | 78 | yes | |
| 6 | 567.180047 | 0.427507 | 31 | 56 | yes | |
| 7 | 532.587702 | 0.411058 | 14 | 67 | yes | |
| 8 | 468.483188 | 0.411339 | 8 | 49 | no (3.1%) | |

Cluster profiles (raw means of the analysed city-months; z centre in
parentheses):

| cluster | label | n | share | PM2.5 | fires/day | upwind/day | temp | RH | wind | precip |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | monsoon: low pollution | 64 | 24.71% | 49.24 (-0.75) | 6.23 (-1.28) | 1.45 (-1.14) | 28.01 (+0.53) | 77.26 (+0.97) | 9.33 (+0.16) | 181.90 (+1.28) |
| 1 | pre-monsoon: warm, dry, high fire | 87 | 33.59% | 78.09 (-0.28) | 198.07 (+0.39) | 48.65 (+0.22) | 29.71 (+0.79) | 43.44 (-1.14) | 10.15 (+0.68) | 26.97 (-0.38) |
| 2 | winter: severe pollution, high fire | 108 | 41.70% | 135.36 (+0.67) | 246.49 (+0.45) | 107.23 (+0.49) | 18.04 (-0.95) | 67.25 (+0.35) | 8.06 (-0.64) | 19.42 (-0.46) |

z entries are the cluster centres on the standardised features. Scaler:
PM2.5 mean 94.8414, std 60.5232; log total fires 3.8213 / 1.7810; log upwind
fires 2.6206 / 1.7068; temperature 24.4236 / 6.7075; RH 61.7257 / 15.9715;
wind speed 9.0744 / 1.5717; precipitation 62.1062 / 93.4411.

Composition by city (rows = clusters 0/1/2):

| city | cluster 0 | cluster 1 | cluster 2 |
|---|---:|---:|---:|
| Delhi | 17 | 22 | 27 |
| Gurugram | 12 | 17 | 20 |
| Amritsar | 7 | 11 | 19 |
| Chandigarh | 1 | 3 | 5 |
| Jaipur | 9 | 15 | 12 |
| Lucknow | 18 | 19 | 25 |

Composition by calendar month (Jan..Dec):

| cluster | Jan | Feb | Mar | Apr | May | Jun | Jul | Aug | Sep | Oct | Nov | Dec |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 monsoon | 0 | 0 | 5 | 1 | 0 | 2 | 19 | 19 | 18 | 0 | 0 | 0 |
| 1 pre-monsoon | 0 | 1 | 13 | 24 | 24 | 23 | 0 | 0 | 0 | 2 | 0 | 0 |
| 2 winter | 22 | 20 | 5 | 0 | 0 | 0 | 0 | 0 | 1 | 18 | 21 | 21 |

By year, all six years are represented; e.g. cluster 2 holds 8 months in 2015
and 30 in 2019. Season dominates but does not determine membership: March
appears in all three clusters (13 pre-monsoon, 5 winter, 5 monsoon). The five
monsoon-cluster March months are Delhi 2015-03 and the four 2020-03 months
(Delhi, Gurugram, Lucknow, Chandigarh; PM2.5 19.6-80.3), the five
winter-cluster March months are Amritsar 2017-2020 and Gurugram 2019-03, and
the remaining outliers are Amritsar 2020-04, Lucknow 2016-06 and 2020-06 (all
monsoon cluster), Amritsar 2017-09 (winter cluster) and Jaipur 2017-10,
2018-10 and 2018-02 (pre-monsoon cluster).

Sensitivity (K=3 refit unless stated; ARI against the primary assignment):

| variant | months | scan-best K (silhouette) | refit silhouette (K=3) | min cluster | ARI | max centre shift (z) |
|---|---:|---:|---:|---:|---:|---:|
| primary | 259 | 3 (0.495761) | 0.495761 | 64 | 1.0000 | 0.0000 |
| coverage_10_days | 268 | 3 (0.494375) | 0.494375 | 61 | 0.9473 | 0.1743 |
| winsorize_p5_p95 | 259 | 3 (0.506567) | 0.506567 | 67 | 0.9706 | 0.0979 |
| seasonal_anomaly | 259 | 2 (0.349437) | 0.347355 | 42 | 0.0023 | 1.9544 |
| exclude_chandigarh | 250 | 3 (0.503411) | 0.503411 | 61 | 0.9396 | 0.1194 |

The season-free anomaly refit at K=3 gives clusters of 113, 42 and 104 months
(12 calendar months each): cluster 1 (42 months) is cold, humid, calm and
fire-heavy (z PM2.5 -0.93, temperature -1.27, wind -1.39, RH +0.78, fires
+0.75; raw PM2.5 57.9, 306.6 fires/day); cluster 2 (104) is hot, dry and
polluted (z PM2.5 +0.70, temperature +0.59, RH -0.49; raw PM2.5 130.4);
cluster 0 (113) is unremarkable (all |z| <= 0.80). Their near-zero ARI with
the seasonal partition shows the split is carried by season, not by
within-season structure.

### 12.4 Verification

`scripts/verify_stage4_clustering.py` (pyarrow + pandas + a fresh MLlib
pipeline; it does not import the producer) passes 30 of 30 checks:
`results/stage4_clustering_validation.json` -> `all_passed: true`. It confirms:
Stage 2 tables, Stage 3 feature tables and all 21 checkpoint 1-3 output files
are unchanged, and the three earlier metrics sections are byte-equal to their
snapshot; the 432/259/173 inventory, coverage reasons and per-month PM2.5
means (rebuilt from observed days only, 155/18 split); the recorded scaler
means and sample stds and every published z-score; the full K=2..8 scan (WSS,
silhouette, cluster sizes, feasibility, chosen K); two independent refits with
seed 42 give identical centres and assignments that equal the published
clusters; every month's nearest published centre; silhouette and WSS
recomputed in numpy (0.495761 / 876.8692); profiles, labels and signature
guard; composition by city, month and year; all four sensitivity variants
(their own scans, silhouettes, ARI and matched centre shifts) and the anomaly
profiles from a fresh refit; the metrics payload, the 10 file row counts and
the 4 figure bytes. A further producer run on the final code reproduced all
14 output files byte-for-byte.

### 12.5 Boundary

No prescriptive analysis, forecasting dataset or Stage 5 model exists. Raw
data and Stage 2/3 Parquet are unchanged; every checkpoint 1-3 output is
byte-identical to its pre-checkpoint-4 hash. Checkpoint 5 (prescriptive
analysis at the 60 ug/m3 standard) requires explicit approval.

## 13. Stage 4 - prescriptive priority analysis (executed 2026-11-27, Checkpoint 5)

### 13.1 Definitions

The unit is the same city x calendar month used by the clustering, rebuilt from
`city_daily_features_all_types` with identical rules: 432 city-months, 259
analysed (PM2.5 observed on >= 20 days), 173 excluded (155 with no PM2.5, 18
with fewer than 20 days). PM2.5 means use observed days only; missing readings
are not zero-filled and nothing is imputed. Fire and weather aggregates use
every day of the month (complete archives).

Thresholds are data-derived with numpy's linear quantile over the 259 analysed
months, one per indicator: PM2.5 P75 = 124.4173 ug/m3, total fires P75 =
126.9581 detections/day, upwind fires P75 = 33.8887/day (65 months each). The
CPCB 24-hour standard (60 ug/m3) is external to the dataset and is used only
for exceedance-day counts, never for the flags.

Indicator scores are 0-100 linear rescalings: monthly values between the 5th
and 95th percentiles of the analysed months (clipped); city aggregates between
the smallest and largest observed city value. `combined_score = (pm25_score +
fire_total_score) / 2`; `combined_score_upwind` replaces the fire score with
the upwind score. `priority_class` checks the three flags in fixed order:
combined_both, combined_total, combined_upwind, pollution_only, fire_only,
none. A high-risk period is a run of at least two consecutive analysed months
flagged high-PM; an excluded month breaks the run. The peak window is the set
of calendar months whose pooled day-weighted PM2.5 is at or above the pooled
analysed mean. Weather profiles are equal-count quarters of city-months sorted
by each variable (temperature, RH, wind speed, precipitation) with the PM2.5
mean, high-PM share and fire means per quarter. Co-occurrence of a fire flag
with high PM2.5 is reported as a 2x2 table with Wilson 95% intervals for each
conditional share; no p-values are used.

### 13.2 Outputs

`results/prescriptive_city_priority.csv` (6 rows),
`results/prescriptive_month_priority.csv` (259 rows),
`results/prescriptive_high_risk_periods.csv` (16 rows),
`results/prescriptive_recommendations.csv` (36 rows),
`results/prescriptive_summary.json` (thresholds, conditions, weather profiles,
periods, recommendations, year summary, rank stability, sensitivity, top-ten
months, manifest). Figures: `stage4_prescriptive_city_priority.png`,
`stage4_prescriptive_month_risk.png`, `stage4_prescriptive_fire_pm.png`,
`stage4_prescriptive_heatmap.png`. Logs:
`stage4_prescriptive.log`, `stage4_prescriptive_validation.log`; records:
`stage4_prescriptive_validation.json` (39 checks),
`stage4_prescriptive_determinism.json`.

### 13.3 Measured results (all from the run above)

City priority (combined rank, combined score, PM2.5 mean over observed days,
exceedance share, total/upwind fire detections per day in analysed months):
Delhi 1, 80.78, 117.23, 72.58%, 194.72/89.75; Gurugram 2, 80.51, 115.66,
72.62%, 198.47/99.38; Amritsar 3, 59.12, 55.63, 29.13%, 288.71/62.41; Lucknow
4, 58.77, 109.39, 66.83%, 112.49/25.39; Chandigarh 5, 46.60, 41.90, 20.44%,
272.06/108.99; Jaipur 6, 8.45, 54.63, 33.15%, 44.16/6.95. The pollution-only
order (PM2.5 mean) is Delhi, Gurugram, Lucknow, Amritsar, Jaipur, Chandigarh;
the fire order is Amritsar, Chandigarh, Gurugram, Delhi, Lucknow, Jaipur.

Classes over 259 months: combined_both 21, combined_total 3, combined_upwind
2, pollution_only 39, fire_only 49, none 145. High-total-fire months contain
high PM2.5 36.9% of the time (95% CI 26.2-49.1) versus 21.1% (16.0-27.4)
otherwise; upwind 35.4% (24.9-47.5) versus 21.6% (16.4-28.0).

Top months by combined score: Delhi 2015-11 (227.71 ug/m3, 1,031.97 total /
525.57 upwind fires/day), Delhi 2016-11 (306.02, 1,287.07/936.87), Delhi
2017-11 (249.79, 779.47/368.83), Gurugram 2016-11 (213.74, 1,251.07/903.97),
Gurugram 2017-11 (214.26, 768.30/399.87).

16 periods cover 60 of the 65 high months. Highest: Delhi 2016-10..2017-02
(5 months, 215.78, 151 exceedance days, 464.72/295.30 fires), Lucknow
2015-11..2016-02 (213.59, 121, 91.70/28.39), Gurugram 2016-11..2017-02
(205.89, 117, 360.09/233.57), Lucknow 2016-11..2017-02 (198.88, 120,
79.14/24.81), Gurugram 2017-04..2017-07 (198.12, 108, 96.25/26.93). Delhi
2015-01..02 (165.36, 59 days, 49.47/12.49 fires) and Lucknow 2019-11..2020-01
(154.24, 89, 55.51/18.89) are high-PM periods with zero or one high-fire
month.

Weather quarters (equal counts, 64-65 months): coldest 10.2-18.4 C -> 52.3%
high-PM, 130.9 ug/m3; driest 0-5.4 mm -> 52.3%, 142.8 ug/m3; wettest
78.7-589.2 mm -> 4.7%, 52.7 ug/m3; lowest RH 24.6-50.0% -> 7.7%, 78.4 ug/m3.
Yearly pooled PM2.5 falls from 130.02 (2016, 31 months) to 55.06 (2020, 36
months, Jan-Jun) with a changing city set; year-wise city rank stability is
0.50 (2016, 3 cities), 0.90 (2017, 5), 0.50 (2018, 5), 0.77 (2019, 6), 0.89
(2020, 6) against the overall ordering.

Sensitivity: P90 -> 26 high-PM months (all inside the P75 set, Jaccard 0.40),
7 periods, city high-share Spearman 0.893; winsorised city order 0.886;
10-day coverage (268 months, 67 high) keeps 96.9% of primary flags, 17
periods, same city order; excluding Chandigarh 0.90 with Delhi still first;
total versus upwind month scores 0.960 with 10 months flagged by each alone
and city fire order 0.657.

### 13.4 Verification

`scripts/verify_stage4_prescriptive.py` (pyarrow + pandas; it does not import
the producer) passes 39 of 39 checks:
`results/stage4_prescriptive_validation.json` -> `all_passed: true`. It
rebuilds the monthly table and confirms the 432/259/173 inventory, the 155/18
exclusion split and the 259-month set against checkpoint 4 (including 9
Chandigarh months); observed-day PM2.5 means and no zero-fill; the three P75
thresholds (equal to numpy's quantile of the published monthly values); all
high flags; the 0-100 scores from the published P5/P95 anchors; ranks and the
fixed class rule; the city aggregates (4.8e-5 or better), city scores and all
rank columns; the 16 periods including the no-gap property; the four condition
counts and Wilson intervals; the 16 weather quarters; the derived peak window;
the year summary and year-wise Spearman values; all four sensitivity variants
recomputed independently (P90, winsorising, 10-day coverage, Chandigarh
removal, total-versus-upwind); that every recommendation row's evidence
equals its source table and its rule set equals the published threshold rule;
that no recommendation uses causal or effect-size wording; the manifest bytes,
the four PNG sizes, the summary/metrics agreement and the top-ten list.
Earlier checkpoints are re-verified against the checkpoint-5 snapshot (48
files and 4 metrics sections unchanged), Stage 2 tables against the Stage 3
snapshot and all five Stage 3 feature tables against the checkpoint-1
snapshot. A second producer run reproduced the 5 CSV/JSON outputs and 4
figures byte-for-byte, and a second verifier run reproduced the validation
JSON byte-for-byte. A checkpoint-6 rerun of this verifier records 38/39: its
guard "all five Stage 4 sections present, no Stage 5 section" now sees the
new `stage4_forecasting` section. The 39/39 result above is the checkpoint-5
run; its JSON record was overwritten by that rerun and no pinned copy
survives (see `docs/PROGRESS.md`, Checkpoint 6).

### 13.5 Boundary

No forecasting dataset, Stage 5 model, dashboard or benchmark exists. Raw data
and Stage 2/3 Parquet are unchanged; checkpoint 1-4 outputs are byte-identical
to the pre-checkpoint-5 snapshot. The recommendations are monitoring and
planning priorities derived from measured associations; they are not tested
interventions and no pollution reduction is claimed. Checkpoint 6 (next-day
forecasting datasets, Scenarios A and B) requires explicit approval.

## 14. Stage 4 - next-day PM2.5 forecasting datasets (executed 2026-11-27, Checkpoint 6)

### 14.1 Definitions

The unit is a city-day with a prediction day t and an observed target on
t+1. Inputs are read-only: the Stage 3 feature table
`city_daily_features_all_types` (13,152 city-days, six cities, one row per
calendar day 2015-01-01..2020-12-31) for pollutants, weather and calendar
inputs, and the Stage 3 rollup tables `fire_city_daily_all_types` and
`fire_city_daily_type0` for fire counts and FRP. Fire values are joined
one-to-one on City and Date so the provisional `type == 0` variant can be
built on the same grid; the all-types fire columns equal the Stage 3 feature
columns by construction of that rollup.

The target is `target_pm25_ugm3 = PM2.5(city, t+1)` taken from the raw Stage 2
AQI table (not the Stage 3 masked `pm25_ugm3`), so the target is the observed
value even where Stage 3 nulls an implausible reading. A target is never a
predictor, appears only shifted forward one calendar day, and rows without a
target are excluded rather than filled.

Feature offsets are negative or zero: `source_offset_days` in
`feature_dictionary.csv` names the day each column comes from.

- Pollutant history: `pm25_lag_1/2/3/7` (t-1, t-2, t-3, t-7), `pm10_lag_1`,
  `no2_lag_1` (t-1). Day-t `pm25_ugm3`, `pm10_ugm3`, `no2_ugm3` exist only in
  after-publication tables.
- Rolling PM2.5: `pm25_rolling_mean_7 = mean(pm25, t-7..t-1)` and
  `pm25_rolling_mean_14` analogously; each is null unless every day in the
  window is observed.
- Weather (day t): `temperature_mean_c`, `rh_mean_pct`,
  `wind_speed_mean_kmh`, `precip_sum_mm`, `wind_dir_vector_strength`,
  `wind_dir_sin = sin(radians(dir))`, `wind_dir_cos = cos(radians(dir))`,
  where `dir` is the direction of the day's vector-mean wind (so the sin/cos
  pair satisfies sin^2+cos^2=1 and avoids the 0/360 discontinuity).
- Calendar (day t): `day_of_year_sin/cos = sin/cos(2*pi*(doy-1)/days_in_year)`
  with days_in_year 365/366, and `month_sin/cos`; `month` and `year` are kept
  as metadata/features as specified.
- Fires (total and upwind kept apart): `fires_total`, `fires_upwind`,
  `frp_total`, `frp_upwind` on day t; `fires_lag_1/3`, `upwind_lag_1/3`;
  `fires_rolling_mean_7/14` and `upwind_rolling_mean_7` strict over t-w..t-1.
- Issue time: operational tables drop the three day-t pollutant columns and
  set `persistence_pred_pm25 = pm25_lag_1`; after-publication tables keep them
  and set `persistence_pred_pm25 = pm25_ugm3` (day t).

Eligibility: the target must be observed and the issue-time persistence value
must exist. 13,152 input city-days produce 7,819 operational rows (5,230 no
target, 103 no PM2.5(t-1)) and 7,857 after-publication rows (5,230 / 65). Six
prediction days at 2020-12-31 are inside the no-target count. `common_row`
marks the 7,795 rows eligible under both issue times.

Split: by target year, train = target year <= 2018, test = 2019-2020.
Prediction day 2018-12-31 has target 2019-01-01 and is test. No random
sampling, no scaling and no imputation is fitted anywhere in the pipeline, so
there is no fitted preprocessing state that could carry information across
the boundary.

Leakage prevention, in the form used for the viva: (1) every predictor has a
documented source day <= t; the verifier recomputes each value from the
processed AQI/weather/fire files by calendar-date lookup and fails on any
mismatch; (2) the target is the raw PM2.5 of t+1 only, checked to equal the
next day's AQI value and never present in the predictor list; (3) rolling
windows are built from t-w..t-1 only and recomputed with an explicit loop in
the verifier; (4) operational tables are checked to contain no day-t
pollutant column at all; (5) the split is chronological on the target date,
so a test row can never sit between train rows of the same city; (6) no
scaler or imputer is fitted in this checkpoint; Stage 5 must fit them on the
train block only.

### 14.2 Outputs

Six hive-partitioned tables under `data/processed/forecasting/`, each
`City=<city>/data.parquet` (6 files per table), with `City`, `scenario`,
`issue_variant`, `fire_variant`, `prediction_date` (date32), `target_date`
(date32), `split`, `year`, `month`, `common_row` as keys:
`scenario_a_operational`, `scenario_a_after_publication`,
`scenario_b_operational`, `scenario_b_after_publication`,
`scenario_b_operational_type0`, `scenario_b_after_publication_type0`.
Support files: `feature_dictionary.csv` (239 rows), `forecasting_missingness.csv`
(185 rows), `forecasting_data_quality.json`, `forecasting_summary.json`.
Records: `stage4_forecasting_input_snapshot.json` (44 earlier result files,
raw and Stage 2/3 inventories), `forecasting_content_hashes.json`,
`stage4_forecasting_validation.json`, `stage4_forecasting_determinism.json`,
logs `stage4_forecasting.log`, `stage4_forecasting_validation.log`, and the
metrics section `stage4_analysis.stage4_forecasting`.

### 14.3 Measured results (all from the run above)

Rows and columns (each schema includes the ten key columns and the
target/persistence pair): A operational 7,819 rows x 31 columns, 1,075,230
bytes; A after publication 7,857 x 34, 1,207,321; B operational 7,819 x 42,
1,376,521; B after publication 7,857 x 45, 1,510,347; B type0 operational
7,819 x 42, 1,369,856; B type0 after publication 7,857 x 45, 1,503,302.
Prediction days run 2015-01-02..2020-06-30 (operational) and
2015-01-01..2020-06-30 (after publication), targets to 2020-07-01.

Per city (operational rows; after-publication in parentheses): Delhi 2,003
(2,005); Lucknow 1,895 (1,900); Gurugram 1,477 (1,494); Jaipur 1,095 (1,098);
Amritsar 1,065 (1,074); Chandigarh 284 (286). Splits: train/test 4,808/3,011
operational and 4,842/3,015 after publication. Per-city operational
train/test: Amritsar 530/535, Chandigarh 0/284, Delhi 1,455/548, Gurugram
929/548, Jaipur 547/548, Lucknow 1,347/548; after publication Amritsar
537/537, Chandigarh 0/286, Delhi 1,457/548, Gurugram 946/548, Jaipur 550/548,
Lucknow 1,352/548.

Target range 2.85..949.99 ug/m3 with zero zeros and zero non-positive values.
Cross-table: A and B keys identical within each issue time; all-types and
type0 keys identical; `common_row` sets identical across all six tables
(7,795 rows); 24 rows exist only operationally, 62 only after publication.

Persistence (rule: predicted PM2.5(t+1) = issue-time PM2.5). Operational:
n 7,819, MAE 31.8074, RMSE 59.9895, bias 0.1593; train 4,808 / 36.9223 /
70.0219 / -0.0975; test 3,011 / 23.64 / 38.9356 / 0.5694. After publication:
n 7,857, MAE 24.522, RMSE 50.531, bias 0.0006; train 4,842 / 29.0574 /
60.1564 / -0.1616; test 3,015 / 17.2381 / 29.0233 / 0.2611. A and B share
the same target and therefore the same baseline statistics.

Missingness (null share, after-publication values; operational in
parentheses where different): `pm10_lag_1` 35.3% (35.0), `pm10_ugm3` 35.0,
`pm25_rolling_mean_14` 8.5% (7.9), `pm25_rolling_mean_7` 4.7% (4.0),
`pm25_lag_7` 2.2% (2.0), `pm25_lag_3` 1.2%; fire variables at most 0.18%
(14-day roll). PM10 is absent for the whole Lucknow record. The targets and
persistence columns have no nulls.

Fire variant: the provisional type0 rollup has 2,536,625 within-300-km
detections and 920,866 upwind over 2015-2020 against 2,570,821 / 930,089 for
all types (summed total FRP 15.32M vs 15.37M).

### 14.4 Verification

`scripts/verify_stage4_forecasting.py` imports only `src.config` and
`src.join_features` (never the producer) and passes 213 of 213 checks:
`results/stage4_forecasting_validation.json` -> `all_passed: true`, stable
byte-for-byte across two verifier runs. It rebuilds the six tables
independently with date-dictionary lookups and explicit rolling loops, and
confirms raw/Stage 2/Stage 3 hash snapshots; six directory partitions per
table; exact schema and date32 types; scenario/issue/fire constants; eligible
row sets and counts; target = raw AQI PM2.5 at t+1 with dates exactly one day
after; every predictor value (weather at 1e-6, others 1e-9); wind sin/cos and
sin^2+cos^2=1; split boundary and per-city train-before-test; persistence
values and all n/MAE/RMSE/bias statistics; common_row sets; missingness and
data-quality null counts; operational tables free of day-t pollutants; no
target among predictors and all dictionary offsets <= 0; no learned
transformations; cross-table row-set identities; dictionary coverage and the
type0 filter wording; summary inventory/SHA, content hashes, metrics section
and the input snapshot.

Earlier checkpoints were re-run against their snapshots: Stage 2 verifier
exit 0; Stage 3 48/48; descriptive 23/23; correlation 15/15; regression
25/25; clustering 29/30 and prescriptive 38/39 where the single failure is
the pre-existing "no later Stage 4 metrics section" guard now seeing
`stage4_forecasting` (all other checks pass). The checkpoint-4 and
checkpoint-5 snapshots still match (21 and 48 files, 3 and 4 metrics
sections, zero mismatches); the clustering record was restored from its
pinned copy. Two consecutive producer runs reproduced all five reports and
all six tables byte-for-byte, including the Parquet files
(`stage4_forecasting_determinism.json`, `all_identical: true`,
`parquet_file_bytes_identical: true`).

### 14.5 Boundary

This checkpoint builds leakage-checked datasets and a persistence baseline
only. No random forest, gradient boosting or linear model is trained, no
hyperparameter is tuned, no benchmark or dashboard is built, and no accuracy
claim is made. Raw data and Stage 2/3 Parquet are unchanged. Stage 5 model
training requires explicit approval.

## 15. Stage 5 - next-day PM2.5 forecasting models (executed 2026-11-27)

### 15.1 Inputs and outputs

Inputs are the six Checkpoint 6 tables under
`data/processed/forecasting/<table>/City=<city>/data.parquet` (read-only) and
the published `persistence_pred_pm25` column in each table. No raw file,
Stage 2 or Stage 3 Parquet is read directly by the model code; the verifier
re-derives values from Stage 3 to cross-check.

Producer: `python -B src/stage5_models.py` (PySpark 4.3.0, local[4]).
Outputs:

- `models/forecasting/<table>/<model>/` - 18 Spark MLlib artifacts
  (`linear_regression`, `random_forest`, `gradient_boosting` per table), each
  reload-probed through its model class after saving.
- `results/forecasting/predictions_<table>.csv` (6 files) - every row with
  `City`, `split`, `prediction_date`, `target_date`, `target_pm25_ugm3`,
  `persistence_pred_pm25`, `common_row` and the three model predictions.
- `results/forecasting/model_comparison.csv` (72 rows = 6 tables x 4 models x
  train/test/test_common), `per_city_metrics.csv` (144, test only),
  `metrics_by_pm25_band.csv` (144, test only), `feature_importance.csv`
  (496 = 6 tables x 2 tree models x features), `linear_coefficients.csv`
  (248 = 6 tables x features), `fire_scenario_by_city.csv` (36),
  `issue_time_by_city.csv` (54), `evaluation_summary.json`,
  `stage5_models.log`.
- Figures: `stage5_actual_vs_pred_<table>.png` and
  `stage5_residuals_<table>.png` (12), `stage5_model_comparison.png`,
  `stage5_fire_effect_operational.png`,
  `stage5_fire_effect_after_publication.png` (15 total).
- Records: `results/stage5_forecasting_input_snapshot.json`,
  `stage5_forecasting_determinism.json`,
  `stage5_forecasting_validation.json` (+ `.log`), metrics section
  `stage5_models.stage5_forecasting` in `results/metrics.json`.

### 15.2 Target, split and evaluation scopes

Target: `target_pm25_ugm3 = PM2.5(city, t+1)` as in Checkpoint 6, never a
predictor and never imputed. Split: target year <= 2018 train,
2019-2020 test, chronological, per D34; no observation is moved and no
random sampling is used. Train/test sizes: operational 4,808/3,011,
after publication 4,842/3,015; per city (operational train/test) Amritsar
530/535, Chandigarh 0/284, Delhi 1,455/548, Gurugram 929/548, Jaipur
547/548, Lucknow 1,347/548.

Three scopes are reported for every model: `train` (diagnostic only),
`test` (primary), and `test_common` (rows whose `common_row` flag is true;
3,009 rows), used for every comparison that must hold inputs fixed. The
after-publication tables are a separate conditional experiment and are never
merged with operational results.

### 15.3 Preprocessing (fit on training rows only)

- Imputation: for each predictor with any null in train, fill the training-row
  median and add a 0/1 `<name>__missing` indicator. The builder asserts that
  no predictor is null only in test; `test_only_missing` is 0 for all six
  tables. Medians are stored in `evaluation_summary.json`
  (`tables[*].preprocessing.medians`); e.g. operational A uses
  pm25_lag_2 83.35, pm25_lag_3 83.42, pm25_lag_7 83.78,
  pm25_rolling_mean_7 89.8557, pm25_rolling_mean_14 92.6736,
  pm10_lag_1 178.485, no2_lag_1 30.88 ug/m3.
- Measured zeros are preserved: fire and FRP counts are filled only where
  null, never converted from 0; missing-vs-zero therefore stays distinct.
- Scaling: Linear Regression consumes z-scores `(x - train_mean) / train_std`
  (population sd; sd < 1e-12 -> 1). Trees consume the imputed unscaled
  columns. No scaler, median or indicator is refit on test.
- Feature counts (predictors + indicators): A operational 20 + 7 = 27;
  A after publication 23 + 10 = 33; B operational 31 + 12 = 43;
  B after publication 34 + 17 = 51; B type0 identical to B.
- Leakage guards: no target, persistence column, `common_row`, dates or
  split label among features; no feature selection; no tuning on test; seed
  42; fixed parameters declared before the first fit.

### 15.4 Models and parameters

All models are PySpark MLlib (no scikit-learn is installed or required).
Persistence is the published column, scored like a model.

- `linear_regression`: regParam 0, elasticNetParam 0, fitIntercept true,
  standardization false (inputs already z-scored), solver `normal`,
  maxIter 100.
- `random_forest`: 150 trees, maxDepth 8, minInstancesPerNode 5,
  featureSubsetStrategy `sqrt`, subsamplingRate 1.0, seed 42.
- `gradient_boosting`: 100 iterations, maxDepth 3, stepSize 0.05,
  minInstancesPerNode 5, subsamplingRate 1.0, seed 42, squared loss.

Fit time per table (A op / A pub / B op / B pub / B0 op / B0 pub, seconds):
LR 2.51 / 0.42 / 1.57 / 0.40 / 0.43 / 0.31; RF 7.08 / 5.36 / 5.47 / 5.48 /
5.89 / 4.91; GBT 23.18 / 21.48 / 21.61 / 23.21 / 22.12 / 20.86. Total
producer runtime 245.1 s. Predictions are stored at 0.0001 ug/m3 because the
normal-equation solver otherwise differs in the last bits (~1e-13) between
runs.

### 15.5 Metrics

For target y and prediction yhat over a scope of n rows:
MAE = mean|y - yhat|; RMSE = sqrt(mean(y - yhat)^2);
R2 = 1 - sum(y - yhat)^2 / sum(y - mean(y))^2 (test-mean reference);
bias = mean(yhat - y); residual percentiles p05..p95 of yhat - y.
`mae_delta_vs_persistence` is model MAE minus persistence MAE on the same
scope (negative = better). R2 can be negative when a model is worse than the
test mean; no model here is.

### 15.6 Measured results (test scope, from the run above)

```
table                                 model                   n      MAE     RMSE      R2    bias    dMAE
scenario_a_operational                persistence          3011  23.6400  38.9356  0.5282  0.5694  0.0000
scenario_a_operational                linear_regression    3011  21.5523  33.0745  0.6595  4.4308 -2.0877
scenario_a_operational                random_forest        3011  22.5836  33.1820  0.6573  8.9019 -1.0564
scenario_a_operational                gradient_boosting    3011  22.0942  33.1651  0.6577  5.8326 -1.5458
scenario_a_after_publication          persistence          3015  17.2381  29.0233  0.7376  0.2611  0.0000
scenario_a_after_publication          linear_regression    3015  17.1187  26.9363  0.7740  2.7440 -0.1194
scenario_a_after_publication          random_forest        3015  18.6220  27.4993  0.7645  6.5795  1.3838
scenario_a_after_publication          gradient_boosting    3015  17.5914  27.6937  0.7611  4.0521  0.3532
scenario_b_operational                persistence          3011  23.6400  38.9356  0.5282  0.5694  0.0000
scenario_b_operational                linear_regression    3011  21.7325  33.6940  0.6467  4.4976 -1.9075
scenario_b_operational                random_forest        3011  23.1467  33.4843  0.6510  9.3604 -0.4933
scenario_b_operational                gradient_boosting    3011  22.3733  33.2406  0.6561  6.4368 -1.2667
scenario_b_after_publication          persistence          3015  17.2381  29.0233  0.7376  0.2611  0.0000
scenario_b_after_publication          linear_regression    3015  17.2703  27.2563  0.7686  2.7994  0.0321
scenario_b_after_publication          random_forest        3015  19.5542  28.7194  0.7431  7.3066  2.3161
scenario_b_after_publication          gradient_boosting    3015  17.7523  27.6936  0.7611  3.5435  0.5141
scenario_b_operational_type0          persistence          3011  23.6400  38.9356  0.5282  0.5694  0.0000
scenario_b_operational_type0          linear_regression    3011  21.7301  33.6913  0.6467  4.4940 -1.9099
scenario_b_operational_type0          random_forest        3011  23.2625  33.7011  0.6465  9.4858 -0.3775
scenario_b_operational_type0          gradient_boosting    3011  22.3198  33.3799  0.6532  6.5537 -1.3202
scenario_b_after_publication_type0    persistence          3015  17.2381  29.0233  0.7376  0.2611  0.0000
scenario_b_after_publication_type0    linear_regression    3015  17.2666  27.2530  0.7687  2.7936  0.0285
scenario_b_after_publication_type0    random_forest        3015  19.5226  28.6537  0.7443  7.3067  2.2844
scenario_b_after_publication_type0    gradient_boosting    3015  17.6971  27.6925  0.7612  3.3968  0.4590
```

Training diagnostics (operational A): persistence 4,808 rows, MAE 36.9223 /
RMSE 70.0219 / R2 0.3492; LR 32.7955 / 58.4906 / 0.5459; RF 26.2937 /
46.1576 / 0.7172; GBT 28.7450 / 48.2463 / 0.6911. Train R2 exceeds test R2
for every model; no success claim is based on training fit.

### 15.7 Sensitivity and interpretation

- Fire block (B vs A) on the same 3,009 common test rows raises MAE for every
  model: operational LR +0.1808, GBT +0.2794, RF +0.5623; after publication
  +0.1461, +0.1700, +0.9242. Type0 vs all types differs by 0.002-0.115 MAE.
  Per city, B helps Delhi and Gurugram (GBT -0.98/-0.75), hurts Amritsar
  (+0.79 to +1.95) and Chandigarh (+1.38 to +3.04).
- Total vs upwind fire importance (RF/GBT, operational B): total 0.109/0.087
  against upwind 0.033/0.055; after publication 0.085/0.121 against
  0.032/0.033. Upwind is not stronger. LR fire coefficients have mixed signs
  (operational: fires_upwind +23.12 sd, fires_total -12.20, frp_total +13.02,
  frp_upwind -15.42) because the aggregates are collinear; no causal reading.
- Issue time: on the 548 common test rows per city, after-publication MAE is
  4.47 (LR), 3.99 (RF), 4.59 (GBT) lower in scenario A, and 4.54 / 3.73 /
  4.85 lower in B. This is the value of PM2.5(t), not a forecast gain; the
  two scopes are never mixed.
- Linear coefficients (operational A, standardized / per original unit):
  pm25_lag_1 29.87 / 0.344, pm25_rolling_mean_7 16.46 / 0.237, month_sin
  -12.00 / -16.82, wind_speed -5.73 / -1.83 km/h, rh -4.67 / -0.26 %,
  temperature -3.97 / -0.61 C, no2_lag_1 2.80 / 0.114. Standardization
  changes magnitudes but not signs; with z-scores the units are sd of each
  predictor.
- PM2.5 bands (operational A test): persistence beats all models at 0-30
  (11.69 vs 15.01 LR) and >250 (90.97 vs 94.98 GBT, 58 rows); models win
  60-90, 90-120, 120-250; only GBT edges 30-60 (14.11 vs 14.70).
- Bias: train target mean 110.50 against test 70.59, so every model
  overpredicts (LR +4.43, GBT +5.83, RF +8.90 operational A). Persistence
  bias is +0.57.

### 15.8 Verification

`scripts/verify_stage5_forecasting.py` uses pandas/numpy only, imports no
producer function, and passes 128/128 checks
(`results/stage5_forecasting_validation.json`, `all_passed: true`):

- A: row alignment (target_date = prediction_date + 1), split rule on target
  year, per-city counts, no null targets/predictions, issue/fire/scenario
  constants, operational tables free of day-t pollutant columns, target and
  persistence re-derived from Stage 3 PM2.5, persistence matching both the
  Checkpoint 6 summary and the Stage 5 comparison;
- B: approved predictor sets per table, indicators exactly the train-null
  columns, train-only medians/means/stds (and a proof that full-data medians
  would differ), feature and scaled-feature lists;
- C: every MAE/RMSE/R2/bias/residual percentile recomputed from the stored
  predictions, per-city metrics and status, Chandigarh test-only, band
  metrics, fire deltas per city, issue-time deltas, identical `test_common`
  keys across all six tables (3,009), summary effects and verdicts, no
  negative R2, R2 range 0.528..0.774;
- D: tree importances per feature summing to 1 with permuted ranks, LR
  per-unit coefficients equal to standardized coefficient / scaler std;
- E: 18 artifacts inventoried, hashed and reloaded, 15 figures are real PNGs
  with recorded sizes;
- F: raw, Stage 2, Stage 3 and forecasting inputs match the Stage 5 input
  snapshot; checkpoint-6 (44 files) and checkpoint-5 (48 files) snapshots
  unchanged; the four Stage 4 metric subsections intact; metrics.json holds
  the four top-level sections (stage2_etl, stage3_features, stage4_analysis,
  stage5_models) and the Stage 5 section mirrors the summary; determinism
  record (28 result files) identical across two producer runs.

Earlier verifiers were re-run for information: Stage 2 10/10, Stage 3
48/48, descriptive 23/23, correlation 15/15, regression 25/25, clustering
28/30, prescriptive 37/39, Stage 4 forecasting 212/213. The failures are
cross-checkpoint guards: a future-section assertion (the Stage 5 metrics
section now exists) and the "earlier validation records unchanged" hash
guards, which trip because each verifier writes fresh records earlier in the
same sequence. No data, feature, model or metric check failed. Records were
restored byte-for-byte from `results/__pre_stage5_verifier_backup` (equal to
the Stage 5 input snapshot): clustering 30/30, prescriptive 38/39 (the
checkpoint-6 run; no 39/39 copy exists), Stage 4 forecasting 213/213. The
Stage 5 verifier re-passed 128/128 afterwards, and no historical record was
edited.

### 15.9 Viva-ready explanations

- **Why these models?** Linear Regression is the transparent additive
  baseline; Random Forest and Gradient-Boosted Trees test whether nonlinear
  interactions between pollution history, weather and fires add skill. All
  three are in PySpark MLlib, the project's approved stack, and persistence
  is the free baseline every forecast must beat.
- **Why persistence as the baseline?** Tomorrow's PM2.5 is usually close to
  today's, so "tomorrow equals today" is hard to beat and exposes models
  that only look accurate in training. It is scored on exactly the same
  rows as every model, with PM2.5(t-1) operationally and PM2.5(t) only in
  the conditional after-publication experiment.
- **Why a temporal split?** Random splitting would let the model learn from
  future days that sit next to test days (autocorrelation, same pollution
  episode). Train on target years <= 2018 and test on 2019-2020 mimics a real
  forecast: the model never sees the future. Nothing is moved across the
  boundary.
- **What do MAE, RMSE and R2 mean?** MAE is the average absolute error in
  ug/m3 (easy to explain to a non-specialist); RMSE punishes large misses
  more; R2 is the share of test variance explained above predicting the test
  mean, and can be negative. They answer different questions, which is why
  GBT can beat persistence on RMSE and lose on MAE after publication.
- **Why can training performance mislead?** Models memorise the training
  years; with 150 trees and deep splits the training R2 is always higher.
  The honest number is the chronological test score, and here the test
  period is also cleaner (mean 70.6 vs 110.5), so training fit says little
  about future skill.
- **Why might upwind fires not improve prediction?** The upwind flag is a
  daily 300-km aggregate with a coarse transport rule; smoke ageing,
  secondary PM2.5 formation and multi-day transport mean the one-day-ahead
  response is weak and partly already encoded in the PM2.5 history. Here
  total-fire importance exceeds upwind importance and adding the fire block
  raised MAE, so the claim "upwind is better" is not supported.
- **Why is prediction not causation?** Coefficients and importances describe
  associations in one sample; collinear fire aggregates even flip sign.
  Nothing here estimates what would happen if burning were reduced; that
  needs a causal design, not a forecast model.
- **Why is Chandigarh different?** Its PM2.5 record starts in 2019, so all
  its rows are test rows. The pooled models are extrapolating to a city they
  never trained on; persistence is better there and no Chandigarh-specific
  model is claimed.

### 15.10 Boundary

Stage 5 trains and evaluates next-day PM2.5 models only. There is no shared
model per city, no tuning, no dashboard and no causal claim. Operational
results and after-publication results are reported separately; Chandigarh is
reported as a test-only limitation. The Spark-vs-pandas benchmark is Stage 6
and is not part of the Stage 5 model results.

## 16. Stage 6 - Spark vs pandas performance benchmark (executed 2026-11-27)

### 16.1 Question and environment

The benchmark asks one question: on the real Airtrace tables, in this local
installation, how do Apache Spark and pandas compare for reading, aggregating,
filtering, joining, writing and a 300 km fire-proximity scaling job? It is not
a cluster benchmark. Environment (measured): Windows 11 10.0.26300, Intel
i3-1125G4 with 8 logical CPUs, 7.75 GiB RAM, Python 3.14.6, pandas 3.1.1,
NumPy 2.5.4, pyarrow 26.0.1, PySpark 4.3.0, OpenJDK 25.0.5, Spark `local[4]`,
4 GiB driver heap, 8 shuffle partitions, UTC, Snappy Parquet. Full details are
in `results/benchmark/environment.json` and `config.json`.

### 16.2 Inputs (real rows only)

| dataset | rows | columns* | source |
|---|---:|---:|---|
| fires_all | 1,246,402 | 18 | Stage 2 processed FIRMS detections |
| aqi_all | 8,336 | 18 | Stage 2 processed city-day AQI |
| weather_all | 315,648 | 15 | Stage 2 processed city-hour weather |
| features_all | 13,152 | 45 | Stage 3 city-day feature table |
| forecasting_a_operational | 7,819 | 30 | Stage 4 forecasting dataset A |

\*column counts are the Parquet schemas actually read; the forecasting table
is the operational-no-leakage dataset from Checkpoint 6. The benchmark never
writes into `data/raw`, `data/processed` (Stage 2/3), `models` or previous
`results` files; derived copies live under `data/benchmark/`.

### 16.3 Protocol

Each task runs one untimed cold pass (first in the process), one untimed
warm-up, and three timed repetitions. The reported number is the median; min
and max are kept in `aggregated.csv` and `raw_timings.csv`. Spark
transformations are materialised by an action inside the timed region
(`count`, `agg`, `toPandas`, or `coalesce(1).write`). Reads and the scaling
job read Parquet from disk in every repetition for both frameworks. Compute
and write tasks use resident inputs: pandas tables loaded once, Spark tables
`.cache()`/`persist()`ed. Spark is never timed warm-cached against an
uncached pandas run, and pandas is never timed against a cached Spark frame
unless both sides are resident. Aggregation and scaling timings end with
`toPandas()`, so both frameworks are compared up to a Python DataFrame; the
collection cost is Spark's to pay, not an accounting difference.

Experiments:

1. **Read** all columns of the five tables (`read_all_columns`).
2. **Aggregate**: fires by date, AQI city-month (mean/max/exceedance days),
   weather city-day (mean T/RH/wind, precipitation sum), features city-month.
3. **Filter**: 2019 fires with FRP >= 1; Oct/Nov/Dec/Jan features with
   PM2.5 > 60 ug/m3 and wind < 10 km/h.
4. **Join**: weather city-day inner join AQI city-day on City and date.
5. **Scaling**: fires 2015+ slice, 300 km haversine to six cities, city-day
   counts/FRP for 1, 3, 5 and 6 years.
6. **CSV vs Parquet**: fires 2019, AQI, features; pandas and Spark writers;
   pandas and Spark readers; file bytes; null/date/number/string/bool quality.
7. **Partitioning**: features written `partitionBy("City")` and
   unpartitioned, read with no filter and `City == Delhi`, both frameworks.

The six-city coordinates and 300 km radius are `config.CITIES` and
`config.RADIUS_KM`; the haversine uses the IUGG mean Earth radius
(6,371.0088 km). No synthetic rows were generated.

### 16.4 Correctness gates

The producer writes 18 checkpoint pairs under `data/benchmark/checkpoints/`
and compares pandas vs Spark before any result is accepted: row counts,
columns, null positions, dates, strings, booleans and numeric values
(atol 1e-6, rtol 1e-9). All 18 pairs passed with maximum absolute numeric
difference 0.0 (`results/benchmark/equivalence.csv`). The scaling outputs are
2,002 / 6,056 / 10,038 / 12,042 city-days for the four slices.

### 16.5 Results

Scaling (median of 3 timed runs, local[4]):

| slice | rows | pandas s | Spark s | pandas/Spark |
|---|---:|---:|---:|---:|
| 2015 | 166,491 | 0.335 | 5.273 | 0.063 |
| 2015-2017 | 638,216 | 0.649 | 5.319 | 0.122 |
| 2015-2019 | 1,057,316 | 0.919 | 5.462 | 0.168 |
| 2015-2020 | 1,246,260 | 1.141 | 5.552 | 0.205 |

Reads/aggregates/filters/join are in D48 and in `results/benchmark/
summary.json`; pandas is faster in every measured pair. CSV/Parquet sizes and
read/write times are in `results/benchmark/csv_vs_parquet.csv`: 2019 fires are
26.4 MB CSV vs 6.13 MB Parquet (76.8% smaller), AQI 894 KB vs 355 KB, features
4.69 MB vs 1.81 MB. Quality is exact on all three tables (0 null/date/string/
bool mismatches, 0.0 numeric max difference). Partitioned features are
2.27 MB/24 files vs 1.65 MB/1 file and are slower to read at this size.

### 16.6 Memory

Reported but not used for ranking. pandas deep bytes for the five reads are
267 MB, 51 MB, 1.6 MB, 5.6 MB and 2.5 MB; the Python process working set after
the fires read was 842 MB. Spark JVM heap after persist ranged from 187 to
596 MB for the reads (fires 187 MB in the final run), with a 4 GiB max; the
`java.exe` working set was 0.91-1.29 GB. These are snapshots/lifetime peaks,
not sampled peaks; see LIMITATIONS.

### 16.7 Verification and reproducibility

- `scripts/verify_stage6_benchmark.py` is independent (no `src` imports). It
  re-hashes 3,140 earlier files, re-reads input row counts, checks the 18
  checkpoints against pandas recomputations, recomputes every aggregation,
  filter and join, checks CSV/Parquet quality, checks file-size arithmetic and
  timing medians against raw timings, checks the environment and summary
  claims, and passed **189/189** on the final run.
- Two complete producer runs were made (382.8 s and 273.0 s). Their semantic
  outputs - inputs, checkpoint values, equivalence/quality, file sizes, row
  counts and measured-faster directions - are identical
  (`scripts/compare_stage6_runs.py`, **17/17**); timings differ as expected.
- 3,140 earlier files were SHA-256 identical before and after both runs; no
  Stage 2/3 Parquet, model artifact or previous result was modified.

### 16.8 Commands

```
python -m src.benchmark
python scripts/verify_stage6_benchmark.py
python scripts/compare_stage6_runs.py results/benchmark/determinism/run_2026-11-27_231225
```

Outputs: `results/benchmark.csv` (the SPEC file), `results/benchmark/`
(raw/aggregated tables, CSV-vs-Parquet tables, memory, environment, config,
summary, equivalence, verification, determinism, logs),
`data/benchmark/` (checkpoints, format copies, partitioned copies) and
`results/figures/stage6_benchmark_*.png` (5 figures).
