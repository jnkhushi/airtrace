# Data dictionary

Column-by-column definitions for every raw dataset. Tags follow
`DATASET_CATALOG.md`: **VERIFIED**, **INTERPRETED**, **UNKNOWN**.

Important unit caveat: the Kaggle CSVs contain **no unit metadata**. The
concentrations below follow the CPCB CAAQMS reporting convention (particles
and gases in ug/m3, CO in mg/m3). This is **INTERPRETED**; the magnitude of
the values is consistent with it (e.g. PM2.5 daily means of tens to hundreds,
CO below ~200), but it is not stated in the files.

## 1. `city_day.csv` (29,531 rows x 16 columns)

One row per **(City, Date)**; daily city-level aggregate. 0 duplicate keys.
Dates 2015-01-01 .. 2020-07-01.

| # | column | type | unit | meaning | nulls | null % |
|---|---|---|---:|---|---:|---:|
| 1 | City | string | - | City name as written by CPCB/Kaggle; 26 distinct values | 0 | 0.00 |
| 2 | Date | date (YYYY-MM-DD) | - | Calendar day, no timezone field (IST assumed, INTERPRETED) | 0 | 0.00 |
| 3 | PM2.5 | float | ug/m3 | Fine particulate matter, aerodynamic diameter <= 2.5 um; 24 h city value | 4,598 | 15.57 |
| 4 | PM10 | float | ug/m3 | Particulate matter <= 10 um | 11,140 | 37.72 |
| 5 | NO | float | ug/m3 | Nitric oxide | 3,582 | 12.13 |
| 6 | NO2 | float | ug/m3 | Nitrogen dioxide | 3,585 | 12.14 |
| 7 | NOx | float | ug/m3 | Nitrogen oxides, reported as NO2 equivalent (INTERPRETED) | 4,185 | 14.17 |
| 8 | NH3 | float | ug/m3 | Ammonia | 10,328 | 34.97 |
| 9 | CO | float | mg/m3 | Carbon monoxide (note: mg, not ug) | 2,059 | 6.97 |
| 10 | SO2 | float | ug/m3 | Sulphur dioxide | 3,854 | 13.05 |
| 11 | O3 | float | ug/m3 | Ozone | 4,022 | 13.62 |
| 12 | Benzene | float | ug/m3 | Benzene (VOC) | 5,623 | 19.04 |
| 13 | Toluene | float | ug/m3 | Toluene (VOC) | 8,041 | 27.23 |
| 14 | Xylene | float | ug/m3 | Xylene (VOC) | 18,109 | 61.32 |
| 15 | AQI | float | index (0-500) | CPCB National Air Quality Index, unitless; computed from pollutant sub-indices | 4,681 | 15.85 |
| 16 | AQI_Bucket | string | - | Category of AQI; 6 values (see 1.2) | 4,681 | 15.85 |

Measured ranges: PM2.5 0.04..949.99; PM10 0.01..1000.0; NO 0.02..390.68;
NO2 0.01..362.21; NOx 0..467.63; NH3 0.01..352.89; CO 0..175.81;
SO2 0.01..193.86; O3 0.01..257.73; Benzene 0..455.03; Toluene 0..454.85;
Xylene 0..170.37; AQI 13..2049. VERIFIED.

### 1.1 AQI vs concentrations

* AQI is a **dimensionless index**, not a concentration. CPCB converts each
  pollutant concentration to a sub-index using health-based breakpoints and
  reports the worst sub-index as the AQI. **INTERPRETED** from the CPCB
  National AQI method; the dataset does not include the formula or sub-indices.
* PM2.5 (ug/m3) is a measured mass concentration; AQI answers "how bad is the
  air overall", PM2.5 answers "how much fine dust is there". AQI can be driven
  by another pollutant (e.g. O3), which is why PM2.5 is the modelling target
  (D13).
* The dataset's AQI exceeds the 0-500 scale in 543 rows (93 above 1000), so it
  is treated as unreliable; Stage 2 sets AQI > 500 to null but keeps the row.

### 1.2 AQI_Bucket categories (CPCB)

| bucket | AQI range | rows (non-null) |
|---|---|---:|
| Good | 0-50 | 1,341 |
| Satisfactory | 51-100 | 8,224 |
| Moderate | 101-200 | 8,829 |
| Poor | 201-300 | 2,781 |
| Very Poor | 301-400 | 2,337 |
| Severe | 401-500 | 1,338 |

Thresholds are the CPCB National AQI categories (**INTERPRETED** from CPCB's
published method; not restated in the CSV).

## 2. `city_hour.csv` (707,875 rows x 16 columns)

Same 16 columns as `city_day.csv`, with `Date` replaced by **Datetime**
(ISO timestamp, hourly, first record 2015-01-01 01:00, last 2020-07-01 00:00;
timezone not stated, IST assumed). Each row is a city-hour. 0 duplicate
(City, Datetime) keys. Full missingness:

| column | null % |
|---|---:|
| PM2.5 | 20.50 |
| PM10 | 41.92 |
| NO | 16.48 |
| NO2 | 16.55 |
| NOx | 17.41 |
| NH3 | 38.50 |
| CO | 12.22 |
| SO2 | 18.42 |
| O3 | 18.25 |
| Benzene | 23.12 |
| Toluene | 31.16 |
| Xylene | 64.39 |
| AQI | 18.23 |
| AQI_Bucket | 18.23 |

The hourly tables are **not used** by the daily pipeline; they exist for
audit and possible future intra-day analysis.

## 3. `station_day.csv` (108,035 rows x 16 columns)

One row per **(StationId, Date)**; 0 duplicate keys; 110 distinct stations.

| # | column | type | unit | meaning |
|---|---|---|---:|---|
| 1 | StationId | string | - | CPCB station code, joins `stations.csv` (0 unmatched rows) |
| 2 | Date | date | - | Calendar day (IST assumed) |
| 3-14 | PM2.5 ... Xylene | float | as in section 1 | Station-level daily concentrations |
| 15 | AQI | float | index | Station-level AQI |
| 16 | AQI_Bucket | string | - | Category |

Missingness: PM2.5 20.02%, PM10 39.53%, NO 15.83%, NO2 15.32%, NOx 14.35%,
NH3 44.53%, CO 12.03%, SO2 23.33%, O3 23.67%, Benzene 29.12%, Toluene 35.82%,
Xylene 78.81%, AQI 19.45%. VERIFIED.

Station-day rows for the six cities: Delhi 45,360 (38 listed stations);
Gurugram 2,831 (4); Amritsar 1,221 (1); Chandigarh 304 (1); Jaipur 3,089 (3);
Lucknow 6,099 (5). The station mix inside a city can change over time, and
`city_day` aggregation hides that.

## 4. `station_hour.csv` (2,589,083 rows x 16 columns)

One row per **(StationId, Datetime)**; 0 duplicate keys; 110 stations; same
schema as `station_day` with `Datetime` instead of `Date`. Missingness:
PM2.5 25.02%, PM10 43.23%, NO 21.39%, NO2 20.43%, NOx 18.96%, NH3 47.76%,
CO 19.28%, SO2 28.69%, O3 28.04%, Benzene 33.28%, Toluene 40.26%,
Xylene 80.15%, AQI 22.02%. VERIFIED.

## 5. `stations.csv` (230 rows x 5 columns)

| column | type | meaning |
|---|---|---|
| StationId | string | CPCB station code; the file begins with a UTF-8 BOM, removed by `encoding="utf-8-sig"` |
| StationName | string | Human-readable station name (often includes the operator, e.g. "- APPCB") |
| City | string | City name reported for the station (127 distinct) |
| State | string | State/UT (21 distinct) |
| Status | string | `Active` (131 rows), blank (97), `Inactive` (2) |

This is a **registry** of 230 stations; only **110** of them contribute rows
to `station_day`/`station_hour`. The other 120 are listed but have no data in
this compilation. VERIFIED.

## 6. Weather JSON (`data/raw/weather/<City>.json`)

One file per city, raw Open-Meteo response plus an added `_request` object.

### 6.1 Top level

| key | type | meaning |
|---|---|---|
| latitude | float | Latitude of the **returned model grid cell**, not the requested city point |
| longitude | float | Longitude of the returned grid cell |
| generationtime_ms | float | Server processing time (not data) |
| utc_offset_seconds | int | 19800 for Asia/Kolkata |
| timezone | string | `Asia/Kolkata` |
| timezone_abbreviation | string | `GMT+5:30` |
| elevation | float | Model grid-cell elevation (m) |
| hourly_units | object | Units per hourly variable |
| hourly | object | Six parallel arrays of length 52,608 |
| _request | object | Added by `download_weather.py`: city, requested lat/lon, start, end, variables, timezone. **Not** part of the API response. |

### 6.2 `hourly` arrays

| key | type | unit | meaning |
|---|---|---|---|
| time | ISO 8601 string | local IST | Hour beginning; 2015-01-01T00:00 .. 2020-12-31T23:00 |
| temperature_2m | float | degC | Air temperature 2 m above ground |
| relative_humidity_2m | float | % | Relative humidity 2 m above ground |
| wind_speed_10m | float | km/h | Wind speed 10 m above ground (explicitly requested in km/h) |
| wind_direction_10m | float/int | degrees | Meteorological direction **from** which the wind blows; 0/360 = north, 90 = east, 180 = south, 270 = west (INTERPRETED as the WMO/ECMWF convention) |
| precipitation | float | mm | Precipitation amount in the hour (rain + snow water equivalent) |

All six files have 0 nulls in all five variables. Observed ranges across the
six cities: temperature 1.2..46.0 degC, RH 4..100%, wind speed 0.0..48.9 km/h,
direction 1..360 deg, precipitation 0.0..46.6 mm. VERIFIED.

### 6.3 Planned daily derivatives (not raw)

These will be computed in Stage 2/3, not read from the raw file:

| derived field | rule | note |
|---|---|---|
| temp_mean_c | arithmetic mean of 24 hourly values | daily |
| rh_mean_pct | arithmetic mean | daily |
| wind_speed_mean_kmh | arithmetic mean | daily |
| wind_dir_from_deg | vector mean: mean of (sin d, cos d), then atan2(mean_east, mean_north) in compass degrees | circular statistic, not an arithmetic mean (D9) |
| precip_sum_mm | sum of 24 hourly values | daily |
| wind_u, wind_v | vector components for modelling | optional |

## 7. FIRMS CSV - actual schema (downloaded)

All **439** files in `data/raw/fires/` share one **15-column** header. The area
API returned the documented web-service 14 columns plus a trailing `type`
column; it did **not** return the 29-field ML form. There are **0 nulls** in any
column across 1,427,538 rows.

Header (verbatim): `latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,
satellite,instrument,confidence,version,bright_ti5,frp,daynight,type`

### 7.1 Web-service form as returned (15 columns)

| column | dtype in audit | unit | meaning | observed |
|---|---|---|---|---|
| latitude | float64 | degrees | Centre of a nominal 375 m fire pixel | 24.0000 .. 34.49998 |
| longitude | float64 | degrees | Centre of the pixel | 70.00001 .. 83.99997 |
| bright_ti4 | float64 | K | I-4 channel brightness temperature of the fire pixel | no nulls |
| scan | float64 | km (INTERPRETED) | Along-scan pixel size; grows toward swath edge | 0.32 .. 0.80 |
| track | float64 | km (INTERPRETED) | Along-track pixel size | 0.36 .. 0.78 |
| acq_date | string `YYYY-MM-DD` | - | Acquisition date (UTC) | 2015-01-01 .. 2020-12-31 |
| acq_time | int HHMM | UTC | Acquisition time as an integer, leading zero dropped (`744` = 07:44); zero-pad to 4 before parsing | all valid 00:00-23:59 |
| satellite | string | - | `N` = Suomi NPP | `N` in every row |
| instrument | string | - | `VIIRS` | `VIIRS` in every row |
| confidence | string | class | VIIRS categorical confidence; **stored lowercase** `l`/`n`/`h` | n 1,203,708; l 181,136; h 42,694 |
| version | int | - | Processing collection; `2` = Collection 2 (INTERPRETED); does not establish the within-collection product version (D5) | `2` in every row |
| bright_ti5 | float64 | K | I-5 channel brightness temperature | no nulls |
| frp | float64 | MW | Pixel-integrated Fire Radiative Power | 0.04 .. 569.58 |
| daynight | string | - | `D` day, `N` night | D 1,166,040; N 261,498 |
| type | int | code | 0 presumed vegetation fire, 1 active volcano, 2 other static land source, 3 offshore | 0: 1,388,616; 2: 38,643; 3: 279; type 1 does not occur anywhere in the raw corpus |

Normalisation the ETL must apply: uppercase `confidence`; zero-pad `acq_time`;
parse `acq_date` as a UTC date and shift `acq_date`+`acq_time` by +05:30 before
assigning an IST day (D19). Nothing else is renamed or converted. The raw
`acq_date` string and integer `acq_time` are carried into the processed table
losslessly as `date_utc` and the zero-padded `acq_time_utc`; the two clock
columns and the join key are defined in section 9.

### 7.2 Full ML 29-field form (not returned by this download)

Kept for reference only. The archive is documented to use VNP14IMGML
Collection 2, but this area-API call returned the web form above, so none of
these fields are on disk. No field is imputed from this table.

| field | unit | meaning |
|---|---|---|
| YYYYMMDD | - | Detection date (UTC) |
| HHMM | UTC | Detection hour/minute |
| Line, Sample | index | VIIRS I-band image line/sample |
| Lat, Lon | degrees | Fire pixel centre |
| T4, T5 | K | Fire pixel brightness temperatures, channels I4/I5 |
| MeanT4, MeanT5 | K | Background brightness temperatures |
| MeanDT | K | Background I4-I5 difference |
| MADT4, MADT5, MADDT | K | Background mean absolute deviations |
| FRP | MW | Fire radiative power |
| Rad13, Mean13 | W m-2 sr-1 um-1 | M13 radiance, fire pixel and background |
| AdjC, AdjW | count | Adjacent cloud / water pixels |
| WinS | pixels | Background window size |
| Confidence | class | L / N / H |
| DNFlag | flag | D day / N night |
| SZA, SAA | degrees | Solar zenith / azimuth angles |
| VZA, VAA | degrees | View zenith / azimuth angles |
| Glint | degrees | Glint angle |
| type | code | 0 vegetation, 1 volcano, 2 other static land source, 3 offshore |
| PixArea | km2 | I-band fire pixel area |

The ML product's header capitalises this field; the downloaded 15-column web
CSV stores it lowercase as `type`, which is the field the project uses.

### 7.3 Derived fire fields (Stage 3)

Written to `data/processed/features/`, not to the Stage 2 fire table. Full
definitions are in section 10.

| field | meaning |
|---|---|
| fires_total_300km | Retained detections within 300 km of the city that day (wind-blind control) |
| fires_upwind_300km | Those within +/-45 deg of the wind-from direction at the detection hour |
| frp_total_300km_sum / frp_upwind_300km_sum | Sum of FRP (MW) of all / upwind detections |
| frp_upwind_weighted_300km | Sum of FRP / max(distance_km, 1) for upwind detections |

### 7.4 Download manifest (`_download_manifest.csv`)

Written by `scripts/download_fires.py`, one row per request attempt. It is
metadata, not fire data, so the audit excludes files whose name starts with
`_`.

| column | type | meaning |
|---|---|---|
| chunk_start | date | First day requested in the chunk |
| chunk_end | date | Last day requested (start + days - 1) |
| rows | int | Parsed detection rows in the response (0 on failure) |
| bytes | int | Response/file size in bytes (0 on failure) |
| status | string | `ok`, `request_error`, `http_<code>`, `invalid_response`, `invalid_key` |
| detail | string | Schema kind on success; error text on failure, with any MAP_KEY replaced by `<MAP_KEY>` |

A chunk can appear more than once if an early attempt failed and a later run
succeeded; the audit reports failed attempts separately from on-disk coverage.

## 8. Missing-value conventions

* Missing values are **empty CSV fields**, read as NaN. There are no -999,
  -9999 or sentinel fill values in the AQI CSVs (verified: no negative
  concentrations).
* No missing value is imputed in the raw files. Stage 2 documents every
  drop/fill applied to the processed tables; the raw files stay unchanged.
  Stage 3 rules are in section 10: missing weather or AQI stays null, and a
  zero fire count only ever means the archive contains no detection.

## 9. Processed tables - time columns

The Stage 2 Parquet tables use three kinds of time column. Spark's
`TimestampType` carries no timezone, so a stored timestamp is an instant whose
displayed clock depends on `spark.sql.session.timeZone`; the project keeps it
at `UTC` (asserted by `get_spark()`, D30).

| kind | fires | weather | AQI | meaning |
|---|---|---|---|---|
| true UTC instant | `acq_ts_utc` | `ts_utc` | - | The actual point in time |
| IST wall-clock label | `acq_ts_ist` | `time_local` | - | `instant + 05:30` stored in TimestampType; shows the IST clock only under a UTC session |
| local date | `date_ist` | `date_local` | `Date` | Plain date; the Stage 3 join key |
| UTC date | `date_utc` | - | - | Plain date of the UTC day |

Rules (D30):

* The label columns are **not** a second instant and must not be treated as
  interchangeable with the instant columns. Measured: `acq_ts_ist - acq_ts_utc`
  = +19,800 s on every fire row; `ts_utc - time_local` = -19,800 s on every
  weather row.
* Stage 3 joins fires on `date_ist`, AQI on `Date` and weather on `date_local`.
* Do not derive local hours from timestamps collected into Python or pandas:
  `collect()` converts through the OS timezone (IST on this machine, so an
  08:00 label came back as 13:30). Use `date_format`/`hour` inside Spark.

Fires also keep `acq_time_utc`, the zero-padded `HHMM` string from the raw
`acq_time`; together with `date_utc` it carries the raw `acq_date`/`acq_time`
losslessly.

## 10. Stage 3 feature tables (`data/processed/features/`, measured 2026-11-26)

Grain: one row per **city and calendar day**, 2015-01-01 .. 2020-12-31
(2,192 days x 6 cities = **13,152 rows** per table). Everything lives under
`year=YYYY/month=MM/` (72 month partitions), Snappy Parquet, one data file per
partition.

| table | rows | columns | files on disk | bytes |
|---|---:|---:|---:|---:|
| `city_weather_daily` | 13,152 | 11 + year/month | 146 | 721,260 |
| `fire_city_daily_all_types` | 13,152 | 15 + year/month | 146 | 975,298 |
| `fire_city_daily_type0` | 13,152 | 15 + year/month | 146 | 951,795 |
| `city_daily_features_all_types` | 13,152 | 45 + year/month | 146 | 3,017,850 |
| `city_daily_features_type0` | 13,152 | 45 + year/month | 146 | 2,972,803 |

"Files on disk" includes the per-partition `_SUCCESS`/checksum files, not just
Parquet data files. The `.__previous-*` siblings are the safe writer's backups
from the first (superseded) run; the current tables are the verified ones.

### 10.1 Keys and identifiers

| column | type | meaning |
|---|---|---|
| City | string | One of the six configured cities; never blank |
| Date | date | Local (IST) calendar day; the join key (D30) |
| variant | string | `all_types` or `type0`; present in the fire and feature tables |
| year, month | int | Partition columns derived from `Date` |

### 10.2 Fire columns (both variants; `fire_city_daily_*` and `city_daily_features_*`)

Counts are **city-detection pairs**: a detection within 300 km of two cities
contributes to both. They are not a count of distinct fires (D5, D31).

| column | type | meaning |
|---|---|---|
| fires_total_300km | long | Retained N/H detections within 300 km (wind-blind) |
| fires_wind_matched_300km | long | Subset with a weather hour at the detection hour (D32) |
| fires_wind_unknown_300km | long | total minus matched; 0 in this window |
| fires_upwind_300km | long | Matched detections whose bearing is within +/-45 deg of wind-from; null if detections exist but none matched wind; 0 only on true-zero days |
| fires_nonupwind_300km | long | Matched complement of upwind, same null/zero rule |
| frp_total_300km_sum | double | Sum of FRP (MW) of all detections; 0 on true-zero days |
| frp_upwind_300km_sum | double | Sum of FRP of upwind detections, same null/zero rule |
| frp_nonupwind_300km_sum | double | Sum of FRP of matched non-upwind detections |
| frp_upwind_weighted_300km | double | Sum FRP / max(distance_km, 1) for upwind detections |
| frp_mean_300km | double | Mean FRP per detection; **null on zero-fire days** |
| frp_max_300km | double | Max FRP; **null on zero-fire days** |
| fire_coverage_complete | bool | False only for 2015-01-01, whose previous UTC evening was outside the FIRMS request window |

FRP is pixel-integrated radiative power in MW; it is not burned area, not a
fire count and not energy (D5).

### 10.3 Weather columns (`city_weather_daily` and `city_daily_features_*`)

| column | type | meaning |
|---|---|---|
| weather_hours_present | long | Hourly records that day; 24 everywhere |
| wind_dir_valid_hours | long | Non-null wind directions; 24 everywhere |
| weather_complete | bool | True when both are 24; true on all 13,152 city-days |
| temperature_mean_c | double | Daily mean 2 m temperature (degC) |
| rh_mean_pct | double | Daily mean relative humidity (%) |
| wind_speed_mean_kmh | double | Daily mean 10 m wind speed (km/h) |
| precip_sum_mm | double | Daily precipitation sum (mm) |
| wind_dir_from_deg | double | Circular (vector) mean direction the wind comes FROM, 0-360 (D9) |
| wind_dir_vector_strength | double | Mean resultant length R in [0, 1]; near 0 means the direction is ill-defined that day |

### 10.4 Air-quality columns (`city_daily_features_*`)

Joined on `Date` from the Stage 2 AQI table; no interpolation.

| column | type | meaning |
|---|---|---|
| pm25_ugm3 | double | PM2.5 in ug/m3; null when the city-day has no AQI row or the source value is missing |
| pm10_ugm3 | double | PM10 in ug/m3, same null rule |
| no2_ugm3 | double | NO2 in ug/m3, same null rule |
| aqi | double | CPCB AQI; null above 500 (D14) or when absent |
| aqi_bucket | string | CPCB bucket; null exactly when AQI is null (D27) |
| aqi_row_present | bool | True when the city-day existed in `city_day.csv`; false after 2020-07-01 and before a city's coverage starts |

### 10.5 Lag columns (`city_daily_features_*`)

Computed over the complete city grid, ordered by `Date`; only earlier days are
read (D33). A null input produces a null lag, never 0.

| column | type | meaning |
|---|---|---|
| fires_total_300km_lag1/2/3 | long | Fire count 1, 2, 3 days earlier |
| fires_upwind_300km_lag1/2/3 | long | Upwind count at those lags |
| frp_total_300km_sum_lag1/2/3 | double | Total FRP at those lags |
| frp_upwind_300km_sum_lag1/2/3 | double | Upwind FRP at those lags |
| pm25_ugm3_lag1, pm25_ugm3_lag7 | double | PM2.5 one and seven days earlier |
| pm25_ugm3_roll7_mean_lag1 | double | Mean PM2.5 of days t-7..t-1; null unless all seven exist |

## 11. Stage 4 result tables (`results/`, Checkpoint 1)

These are derived CSVs, not source data. Every row is reproducible from
`city_daily_features_all_types` with the definitions in
`docs/DATASET_METHODOLOGY.md` section 9; `scripts/verify_stage4.py` recomputes
them independently.

### 11.1 `monthly_fires.csv` (72 rows = 6 cities x 12 months)

| column | meaning |
|---|---|
| City | city label as in `config.CITIES` |
| month | calendar month 1-12 (Jan = 1) |
| city_days | city-days in that month, summed over 2015-2020: 186 for 31-day months, 180 for 30-day months, 170 for February (measured) |
| mean_fires_total_300km | mean detections within 300 km on those days |
| mean_fires_upwind_300km | mean upwind detections on those days |
| mean_frp_upwind_300km_sum | mean upwind FRP sum (MW) on those days |

### 11.2 `yearly_fires_pm25.csv` (36 rows = 6 cities x 6 years)

`City`, `year`, `days`, `pm25_days` (non-null PM2.5), `mean_pm25_ugm3`,
`mean_fires_total_300km`, `mean_fires_upwind_300km`. A year with no PM2.5
days (Gurugram 2015) has an empty `mean_pm25_ugm3`, not a zero.

### 11.3 `monthly_pm25.csv` (64 rows; 2015-2019 only)

| column | meaning |
|---|---|
| City, month | as above |
| days | PM2.5 days in that city-month across 2015-2019 |
| years_covered | distinct years contributing (at most 5) |
| mean_pm25_ugm3 / median_pm25_ugm3 / max_pm25_ugm3 | PM2.5 statistics (ug/m3) |
| days_above_standard | days with PM2.5 strictly > 60 (CPCB 24-h NAAQS) |
| pct_days_above_standard | 100 x days_above_standard / days |

### 11.4 `city_pm25_summary.csv` (12 rows = 6 cities x 2 windows)

`window` is `full_2015_01_01_2020_12_31` or `common_2019_09_02_2020_07_01`.
Columns: `days`, `pm25_days`, `pm25_missing`, `mean_pm25_ugm3`,
`median_pm25_ugm3`, `p95_pm25_ugm3`, `max_pm25_ugm3`, `max_pm25_date`,
`days_above_standard`, `pct_days_above_standard`, `mean_fires_total_300km`,
`mean_fires_upwind_300km`. Fire means are over all days in the window,
including days without PM2.5, and are documented as such.

## 12. Stage 4 correlation tables (`results/`, Checkpoint 2)

Derived from `city_daily_features_all_types`; definitions in
`docs/DATASET_METHODOLOGY.md` section 10. `lag_days = k` pairs PM2.5 on day t
with the fire count on day t-k (fires precede PM2.5).

### 12.1 `correlation_by_city.csv` (72 rows)

| column | meaning |
|---|---|
| City | city label |
| fire_metric | `total` = `fires_total_300km`, `upwind` = `fires_upwind_300km` |
| lag_days | 0-5 |
| n | pairwise-complete city-days (both PM2.5 and the lagged count present) |
| r | Pearson correlation coefficient |
| r_ci_low, r_ci_high | 95% Fisher-z interval (approximate; assumes independence) |
| p_approx_fisher_z | two-sided p from atanh(r)*sqrt(n-3); approximate |

### 12.2 `correlation_pooled.csv` (12 rows)

`fire_metric`, `lag_days`, `n` (stacked city-days), `n_cities`,
`r_pooled_demeaned` (both variables centred within each city on the same
rows), `r_ci_low`, `r_ci_high`, `p_approx_fisher_z`.

### 12.3 `correlation_summary.csv` (6 rows)

Per lag: `mean_r_total`, `mean_r_upwind`,
`mean_r_difference_upwind_minus_total`, `cities_upwind_stronger`,
`cities_total_stronger`, `cities_tied`, `pooled_r_total`, `pooled_r_upwind`.

## 13. Stage 4 regression tables (`results/`, Checkpoint 3)

Derived from `city_daily_features_all_types`; definitions in
`docs/DATASET_METHODOLOGY.md` section 11 and decisions D37-D38. Outcome is
PM2.5 on the target date; every predictor is same-day weather, a fire count
from the same day or the three preceding days, or a calendar indicator.
`split = train_test` means fit on 2015-2018 target dates and scored on
2019-2020; `in_sample_only` means the city has no training rows (Chandigarh)
and was fitted and scored on all available days.

### 13.1 `regression_models.csv` (21 rows = 6 cities + pooled, x 3 specs)

| column | meaning |
|---|---|
| scope | city label or `pooled` (five cities with a training period) |
| spec | `weather` (weather + month), `total` (+ total fire lag 0-3), `upwind` (+ upwind fire lag 0-3) |
| split | `train_test` or `in_sample_only` |
| fit_window | `2015-2018`, or the actual date span for Chandigarh |
| eval_sample | `test` for split models, `fit` for Chandigarh |
| n_fit, k_predictors | estimation rows and non-intercept parameters |
| r2_fit, adj_r2_fit, rmse_fit, mae_fit | in-sample fit quality |
| n_test, r2_test, rmse_test, mae_test | held-out quality (empty for Chandigarh) |
| r2_eval, rmse_eval, mae_eval | the evaluation sample named in `eval_sample` (used by the comparison table and figure) |
| cond_number | condition number of the design matrix |
| max_vif | largest variance inflation factor among all non-intercept terms |
| eval_rows | rows scored |
| eval_resid_mean, eval_resid_sd | residual mean and standard deviation |
| eval_resid_skew | residual skewness |
| eval_resid_q05, eval_resid_q95 | residual 5th and 95th percentiles |
| eval_resid_ac1 | mean within-city lag-1 residual autocorrelation |
| eval_ac1_groups | number of city series contributing to that mean |
| eval_corr_absresid_fitted | Pearson corr of abs(residual) with fitted value (heteroscedasticity indicator) |

### 13.2 `regression_coefficients.csv` (443 rows)

| column | meaning |
|---|---|
| scope, spec, term | model key and parameter name (`const`, weather terms, `wind_sin`/`wind_cos`, `total_lag0..3`/`upwind_lag0..3`, `month_*`, `city_*`) |
| n_fit | rows used to estimate the parameters |
| coef | OLS coefficient in raw units (PM2.5 ug/m3 per unit of the predictor) |
| se_classical | homoscedastic standard error |
| se_hc1 | HC1 heteroscedasticity-robust standard error |
| ci95_low_hc1, ci95_high_hc1 | 95% interval, `coef +/- 1.96 * se_hc1` (normal approximation) |
| p_hc1_approx | two-sided normal p-value from `coef/se_hc1`; descriptive only |
| std_beta | `coef * sd(x)/sd(y)` on the fit sample; empty for dummies and the intercept |
| vif | variance inflation factor from the inverse predictor correlation matrix; empty for the intercept |

### 13.3 `regression_comparison.csv` (7 rows)

Per scope: `eval_sample`, `r2_weather`, `r2_total`, `r2_upwind`,
`delta_r2_total`, `delta_r2_upwind` (each against weather),
`upwind_minus_total`, and `rmse_weather`, `rmse_total`, `rmse_upwind`.

Figures: `stage4_regression_r2_by_spec.png` (evaluation-sample R2 by scope and
specification; Chandigarh hatched as in-sample) and
`stage4_regression_residuals.png` (pooled upwind model: residual vs fitted,
histogram with normal overlay, Q-Q, mean residual by month).

## 14. Stage 4 clustering tables (`results/`, Checkpoint 4)

Derived from `city_daily_features_all_types`; definitions in
`docs/DATASET_METHODOLOGY.md` section 12 and decisions D39-D40. One row per
city x calendar month in the main table; a month is analysed only when PM2.5
was observed on at least 20 of its days. Missing PM2.5 is never zero-filled
and nothing is interpolated. Raw fire and weather columns are monthly means
(monthly total for precipitation) over every day of the month; the fire
columns are in detections per day within 300 km (upwind = +/-45 deg of the
monthly vector-mean wind). `z_*` columns are standardised with the MLlib
scaler recorded in `cluster_scaler.csv` (sample std, n-1).

### 14.1 `city_month_clusters.csv` (259 rows)

| column | meaning |
|---|---|
| City, month_start, year, month | city and first day of the calendar month (YYYY-MM-DD); year and month repeated as integers |
| days_in_month | calendar days with a row in the city-day table (28-31) |
| pm25_days | days with a PM2.5 observation used in the mean (21-31 in analysed months) |
| pm25_coverage_pct | `100 * pm25_days / days_in_month` |
| pm25_mean_ugm3 | monthly mean over the observed days only |
| fires_total_mean_per_day | mean daily FIRMS detections within 300 km |
| fires_upwind_mean_per_day | mean daily upwind detections (+/-45 deg) |
| temperature_mean_c, rh_mean_pct, wind_speed_mean_kmh | monthly means of the daily values |
| precip_sum_mm | monthly precipitation total |
| z_pm25_mean_ugm3, z_log_fires_total, z_log_fires_upwind, z_temperature_mean_c, z_rh_mean_pct, z_wind_speed_mean_kmh, z_precip_sum_mm | standardised model features; the fire z-scores use log1p of the monthly mean, the others the raw value |
| cluster | K-Means assignment, K=3, seed 42 (0, 1, 2) |
| label | descriptive cluster name (see `cluster_profiles.csv`); a description, not a cause |

### 14.2 `cluster_k_selection.csv` (7 rows, K=2..8)

| column | meaning |
|---|---|
| k | number of clusters fitted |
| n_clusters_observed | non-empty clusters after fitting (equals k here) |
| wss_scaled | within-cluster sum of squares on the standardised features (`KMeans.summary.trainingCost`) |
| silhouette | mean silhouette, ClusteringEvaluator with squared Euclidean |
| min_cluster_size, max_cluster_size | smallest and largest cluster in months |
| min_share_ok | smallest cluster >= 5% of the analysed months |
| chosen | the K selected by the documented rule (exactly one true) |

### 14.3 `cluster_scaler.csv` (7 rows)

Per model feature: `feature`, `mean` and `std` (MLlib StandardScaler with
mean and sample standard deviation).

### 14.4 `cluster_profiles.csv` (3 rows)

Per cluster: `cluster`, `label`, `n_months`, `share_pct`, the seven `z_*`
centre coordinates and the seven raw-feature means of the member months
(`pm25_mean_ugm3`, `fires_total_mean_per_day`, `fires_upwind_mean_per_day`,
`temperature_mean_c`, `rh_mean_pct`, `wind_speed_mean_kmh`, `precip_sum_mm`).
Clusters are ordered by raw PM2.5.

### 14.5 `cluster_by_city.csv`, `cluster_by_month.csv`, `cluster_by_year.csv` (3 rows each)

Cluster membership counts: columns `cluster`, `label`, one column per city
(Delhi, Gurugram, Amritsar, Chandigarh, Jaipur, Lucknow) / per month
(Jan..Dec) / per year (2015..2020), and `n_months` per cluster. Each table
sums to 259.

### 14.6 `cluster_sensitivity.csv` (5 rows)

One row per variant (`primary`, `coverage_10_days`, `winsorize_p5_p95`,
`seasonal_anomaly`, `exclude_chandigarh`): `detail`, `n_months`, `k_scan_best`
(the variant's own silhouette-selected K), `k_scan_best_silhouette`,
`k_refit` (K used for the comparison refit, always the primary K=3),
`refit_silhouette`, `min_cluster_size`, `ari_vs_primary` (adjusted Rand index
against the primary assignment on shared months; 1.0 = identical),
`max_center_shift_z` (largest distance between greedily matched centres in z
units) and `note`.

### 14.7 `cluster_anomaly_profiles.csv` (3 rows)

Season-free refit (each feature minus the all-city mean for that calendar
month), K=3: `cluster`, `n_months`, `months_covered` (distinct calendar months
represented), the seven `z_*` centres and the seven raw-feature means. Not
labelled with seasons.

### 14.8 `cluster_excluded_city_months.csv` (173 rows)

City-months not clustered: `City`, `month_start`, `year`, `month`,
`days_in_month`, `pm25_days`, `pm25_coverage_pct` and `reason`
(`no_pm25_observations` when no day had a PM2.5 value, `below_min_pm25_days`
when there were 1-19).

Figures: `stage4_cluster_k_selection.png` (WSS elbow and silhouette by K, the
chosen K starred, infeasible K marked), `stage4_cluster_profiles.png`
(z-centre heat map with values printed), `stage4_cluster_scatter.png`
(monthly PM2.5 against log fire activity, coloured by cluster and marked by
city, CPCB 60 ug/m3 reference line) and `stage4_cluster_composition.png`
(cluster membership by calendar month and by city).

## 15. Stage 4 prescriptive outputs (Checkpoint 5, 2026-11-27)

### 15.1 `prescriptive_city_priority.csv` (6 rows, ordered by combined rank)

| column | meaning |
|---|---|
| City | city name |
| combined_rank | 1-6, the priority order (PM2.5 and total-fire score, equal weights) |
| analysed_months, excluded_months | months with >= 20 PM2.5 days / months excluded by the coverage rule |
| pm25_days | observed PM2.5 days summed over the analysed months |
| pm25_mean_ugm3 | day-weighted mean over the observed days only (not zero-filled) |
| exceed_days, exceed_share_pct | observed days with PM2.5 > 60 ug/m3 (CPCB 24-h reference) and their share of PM2.5 days |
| fire_total_mean_analysed, fire_upwind_mean_analysed | mean daily total / upwind detections within 300 km, weighted over the analysed months |
| fire_total_mean_all_days, fire_upwind_mean_all_days | mean over every day 2015-2020 (fires archive is complete) |
| n_high_pm_months, n_high_fire_total_months, n_high_fire_upwind_months, n_combined_months | counts of the respective P75 flags, and months with high PM2.5 and at least one fire flag |
| pm25_score, fire_total_score, fire_upwind_score | 0-100 rescalings (city aggregates between the smallest and largest observed city value) |
| combined_score, combined_score_upwind | mean of PM2.5 and total-fire score / of PM2.5 and upwind-fire score |
| pollution_rank, fire_total_rank, fire_upwind_rank | 1 = highest on that single aggregate |

### 15.2 `prescriptive_month_priority.csv` (259 rows, one per analysed city-month)

| column | meaning |
|---|---|
| City, year, month, month_start | city and the first day of the calendar month |
| pm25_days, days_in_month, pm25_mean_ugm3, exceed_days, exceed_share_pct | monthly PM2.5 mean over observed days, observed-day count and CPCB exceedance counts |
| fires_total_mean_per_day, fires_upwind_mean_per_day | mean daily detections within 300 km, total and wind-matched upwind |
| temperature_mean_c, rh_mean_pct, wind_speed_mean_kmh, precip_sum_mm | monthly weather aggregates (rainfall is a sum) |
| high_pm, high_fire_total, high_fire_upwind | measured value >= the published P75 threshold for that indicator |
| priority_class | combined_both / combined_total / combined_upwind / pollution_only / fire_only / none (fixed precedence) |
| pm25_score, fire_total_score, fire_upwind_score | 0-100 rescalings between the P5 and P95 anchors in `prescriptive_summary.json` |
| combined_score, combined_score_upwind | mean of the corresponding two scores |
| priority_rank | 1-259 by combined_score, ties broken by City then month_start |

### 15.3 `prescriptive_high_risk_periods.csv` (16 rows)

One row per run of at least two consecutive analysed months flagged high-PM:
`period_rank` (by period mean PM2.5), `City`, `period_start`, `period_end`
(YYYY-MM), `n_months`, `pm25_mean_ugm3` (day-weighted), `exceed_days`,
`exceed_share_pct`, `fire_total_mean`, `fire_upwind_mean` (weighted over the
period's months), `max_month_pm25`, `n_high_fire_total_months`,
`n_high_fire_upwind_months`, `threshold_pm25`. A run never bridges an excluded
month.

### 15.4 `prescriptive_recommendations.csv` (36 rows, rules R1-R6)

| column | meaning |
|---|---|
| rec_id, rule_id | row id and the rule that generated it (R1 city exceedance, R2 city fire exposure, R3 lead priority city, R4 period monitoring, R5 period upwind watch, R6 pre-season readiness) |
| action | monitoring or planning action text; no reduction or effect estimate |
| City, period_start, period_end | target city and period (period blank for city-level rules) |
| n_months, pm25_mean, exceed_days, exceed_share_pct, fire_total_mean, fire_upwind_mean | the measured evidence copied from the source table |
| threshold_pm25, threshold_fire_total, threshold_fire_upwind | the published P75 thresholds used by the rule |
| source | the file and row the evidence comes from |
| note | rule context and the standing caveat (observational, no intervention effect) |

### 15.5 `prescriptive_summary.json`

`method` (unit, thresholds, scores, class rule, period rule, peak window,
recommendation rule, interpretation), `input` (13,152 days; 432/259/173
city-months; 155 no-PM2.5 and 18 below-min exclusions), `thresholds` (the
three P75 values, flag counts 65/65/65, CPCB 60, peak months, P5/P95 score
anchors, class counts), `conditions` (65/65/65 flags, combined counts 24 and
23, 2x2 tables with Wilson 95% shares), `weather_profiles` (16 quarter rows),
`city_priority`, `high_risk_periods`, `recommendations`, `year_summary`,
`rank_stability` (year, cities ranked, top city, Spearman vs overall),
`sensitivity` (P90, winsorising, 10-day coverage, Chandigarh removal,
total-versus-upwind), `top_months` (10), `outputs` and `figures` (path, rows,
bytes).

Figures: `stage4_prescriptive_city_priority.png` (burden with exceedance
labels and total/upwind fire bars with P75 lines),
`stage4_prescriptive_month_risk.png` (PM2.5 by calendar month with IQR band,
fire medians on a log scale), `stage4_prescriptive_fire_pm.png` (PM2.5 against
total and upwind fires, coloured by priority class, city markers, P75 lines),
`stage4_prescriptive_heatmap.png` (share of analysed months above P75 by city
x calendar month and by city x year, with flagged/analysed counts printed).

Verification records: `stage4_prescriptive_validation.json` (39 checks),
`stage4_prescriptive_determinism.json` (sha256 and bytes of the 9 outputs,
byte-identical across two runs; validation JSON stable across two verifier
runs), `stage4_prescriptive.log`, `stage4_prescriptive_validation.log`.

## 16. Stage 4 forecasting datasets (`data/processed/forecasting/`, Checkpoint 6, 2026-11-27)

### 16.1 Layout

Six Parquet datasets, hive-partitioned `City=<city>/data.parquet` (six files
each): `scenario_a_operational`, `scenario_a_after_publication`,
`scenario_b_operational`, `scenario_b_after_publication`,
`scenario_b_operational_type0`, `scenario_b_after_publication_type0`.
`scenario`/`issue_variant`/`fire_variant` name the table in every row. Rows:
A operational 7,819, A after publication 7,857, B operational 7,819, B after
publication 7,857, B type0 operational 7,819, B type0 after publication
7,857. Columns: 31, 34, 42, 45, 42, 45 respectively.

### 16.2 Key and metadata columns (all tables)

| column | meaning |
|---|---|
| City | city partition key |
| scenario | A (environmental) or B (environmental + fires) |
| issue_variant | operational (no day-t pollutants) or after_publication |
| fire_variant | none (A), all_types, or type0 (provisional type==0 filter) |
| prediction_date | day t the forecast is issued for (date32) |
| target_date | day t+1 the target is observed on (date32, always t+1) |
| split | train (target year <= 2018) or test (2019-2020) |
| year, month | calendar year and month of the prediction day |
| common_row | True when the row is eligible under both issue times (7,795 rows) |

### 16.3 Predictors

Source day is relative to the prediction day t; every value is <= 0.

| column | source day | meaning | where |
|---|---|---|---|
| pm25_ugm3 | t | Stage 3 PM2.5 on day t | after publication only |
| pm10_ugm3 | t | Stage 3 PM10 on day t (absent for Lucknow) | after publication only |
| no2_ugm3 | t | Stage 3 NO2 on day t | after publication only |
| pm25_lag_1, pm25_lag_2, pm25_lag_3, pm25_lag_7 | t-1, t-2, t-3, t-7 | Stage 3 PM2.5 on that day | all |
| pm10_lag_1, no2_lag_1 | t-1 | previous-day PM10 / NO2 | all |
| pm25_rolling_mean_7, pm25_rolling_mean_14 | t-7..t-1, t-14..t-1 | strict mean; null unless every day observed | all |
| temperature_mean_c | t | daily mean 2 m temperature | all |
| rh_mean_pct | t | daily mean relative humidity | all |
| wind_speed_mean_kmh | t | daily mean 10 m wind speed | all |
| precip_sum_mm | t | daily precipitation sum | all |
| wind_dir_sin, wind_dir_cos | t | sin/cos of the daily vector-mean wind direction | all |
| wind_dir_vector_strength | t | length of the daily mean direction vector (0-1) | all |
| day_of_year_sin, day_of_year_cos | t | annual sinusoid, leap-year aware | all |
| month_sin, month_cos, month | t | monthly sinusoid and calendar month (1-12) | all |
| fires_total, fires_upwind | t | within-300-km detections, all / wind-matched upwind | B only |
| frp_total, frp_upwind | t | summed FRP, all / upwind | B only |
| fires_lag_1, fires_lag_3, upwind_lag_1, upwind_lag_3 | t-1 / t-3 | fire counts on that day | B only |
| fires_rolling_mean_7, fires_rolling_mean_14, upwind_rolling_mean_7 | t-w..t-1 | strict fire means | B only |

`_type0` B tables carry the same columns computed from the provisional
`type == 0` fire rollup.

### 16.4 Target and baseline

| column | meaning |
|---|---|
| target_pm25_ugm3 | observed raw AQI PM2.5 on day t+1; never a predictor; rows with no value are excluded |
| persistence_pred_pm25 | baseline prediction: PM2.5(t-1) in operational tables, PM2.5(t) in after-publication tables |

### 16.5 Support files

`feature_dictionary.csv` (239 rows): `table`, `scenario`, `issue_variant`,
`fire_variant`, `column`, `role` (predictor/target/baseline/metadata),
`source_offset_days`, `dtype`, `missing_rule`, `description`.

`forecasting_missingness.csv` (185 rows): `table`, `column`, `role`,
`n_rows`, `n_null`, `null_share`, `non_null` for every predictor, the target
and the baseline.

`forecasting_data_quality.json`: per-table rows, per-city and split counts,
prediction/target date ranges, exclusion tallies, null counts, target range
and zero counts, persistence statistics, cross-table identities
(A=B, all_types=type0, common_row, 24/62/7,795 issue-time differences),
internal checks, and the file inventories.

`forecasting_summary.json`: target, split, scenario/fire-variant matrix,
per-table rows/cities/splits/dates/exclusions/persistence/predictors,
file SHA-256, schema offsets and warm-up rule, output manifest.

Figure: none in this checkpoint (dataset preparation only). Records:
`stage4_forecasting_input_snapshot.json` (raw, Stage 2/3 and 44 earlier
result hashes), `forecasting_content_hashes.json` (content SHA-256 per
table), `stage4_forecasting_validation.json` (213 checks),
`stage4_forecasting_determinism.json` (all_identical true, Parquet bytes
identical across two producer runs), `stage4_forecasting.log`,
`stage4_forecasting_validation.log`.

## 17. Stage 5 forecasting models and results (`models/forecasting/`, `results/forecasting/`, 2026-11-27)

### 17.1 Model artifacts

`models/forecasting/<table>/<model>/` for the six Checkpoint 6 tables and
`model` in `linear_regression`, `random_forest`, `gradient_boosting`: 18
directories in Spark MLlib native format (`data/part-*.snappy.parquet`,
`metadata/part-*.txt`, `_SUCCESS` and `.crc` files). They load with
`LinearRegressionModel.load`, `RandomForestRegressionModel.load` and
`GBTRegressionModel.load` under PySpark 4.3.0 and are not portable to other
stacks. Persistence has no artifact (it is the stored column). Per-artifact
file inventory, bytes and SHA-256 are in
`evaluation_summary.json` under `tables[*].artifacts`.

### 17.2 Test predictions

`results/forecasting/predictions_<table>.csv`, 7,819 rows (operational) or
7,857 (after publication) per table - every dataset row, with `split` naming
train/test. Columns:

| column | meaning |
|---|---|
| City | city |
| split | train (target year <= 2018) or test (2019-2020) |
| prediction_date | day t the forecast is issued for |
| target_date | day t+1 (always prediction_date + 1) |
| target_pm25_ugm3 | observed raw AQI PM2.5 on t+1 |
| persistence_pred_pm25 | published baseline (PM2.5(t-1) operational, PM2.5(t) after publication) |
| common_row | eligible under both issue times |
| lr_prediction, rf_prediction, gb_prediction | model predictions, rounded to 0.0001 ug/m3 |

### 17.3 Comparison tables

`model_comparison.csv` (72 rows = 6 tables x 4 models x 3 scopes):
`table`, `scenario`, `issue_variant`, `fire_variant`, `split`
(train/test/test_common), `model`, `n`, `mae`, `rmse`, `r2`, `bias`,
`resid_p05`, `resid_p25`, `resid_p50`, `resid_p75`, `resid_p95`,
`mae_delta_vs_persistence` (model MAE - persistence MAE on the same rows;
negative = better).

`per_city_metrics.csv` (144 rows, test only): `table`, `City`, `model`,
`n_train_city`, `city_model_status` (`pooled_train` or
`test_only_no_city_training`), `n` plus the same metric columns. It is the
pooled model's error on each city's rows, not a city-specific model.

`metrics_by_pm25_band.csv` (144 rows, test only): `table`, `band`
(0-30, 30-60, 60-90, 90-120, 120-250, >250 ug/m3), `model`, `n`, `mae`,
`rmse`, `bias`.

`feature_importance.csv` (496 rows): `table`, `model`, `feature`,
`feature_kind` (predictor / missing_indicator), `importance` (RF impurity or
GBT gain, normalized to sum 1 within model), `rank`.

`linear_coefficients.csv` (248 rows): `table`, `feature`, `feature_kind`,
`coefficient_standardized` (per 1 sd), `coefficient_per_original_unit`,
`scaler_mean`, `scaler_std`, `intercept_standardized`.

`fire_scenario_by_city.csv` (36 rows): `issue_variant`, `City`, `model`,
`mae_a`, `mae_b_all`, `mae_b_type0`, `delta_b_all`, `delta_b_type0`
(common test rows only, same 3,009 rows).

`issue_time_by_city.csv` (54 rows): `scenario`, `fire_variant`, `City`,
`model`, `n_common_test`, `mae_operational`, `mae_after_publication`,
`delta_after_minus_operational` (negative = knowing PM2.5(t) reduces MAE).

### 17.4 Summary and records

`evaluation_summary.json`: `method` (target, issue times, split, imputation
and scaling rules, tuning, rounding, seed, metric definitions),
`model_parameters`, per-table `city_counts`/`preprocessing`/`fit_seconds`/
`metrics`/`artifacts`/`predictions_file`, pooled `metrics`, `per_city`,
`bands`, `fire_scenario_effects`, `fire_importance_groups`,
`issue_time_effects`, `verdicts` (best model, improvement %, tree/persistence
verdict per table), `city_coverage.chandigarh`, `files`, `figures`,
`outputs`, `runtime_seconds`. Values are Python/NumPy scalars printed as
plain JSON numbers.

Records: `results/stage5_forecasting_input_snapshot.json` (raw, Stage 2 and
Stage 3 inventories, six forecasting tables, support files, 47 earlier result
files), `results/stage5_forecasting_determinism.json` (28 result files
identical across two producer runs; model dirs and the runtime field are
excluded), `results/stage5_forecasting_validation.json` (128 checks),
`results/stage5_forecasting_validation.log`, `results/forecasting/
stage5_models.log`, metrics section `stage5_models.stage5_forecasting` (same
content as the summary, with absolute paths). Figures:
`stage5_actual_vs_pred_<table>.png` and `stage5_residuals_<table>.png` (12),
`stage5_model_comparison.png` (test MAE by model across the six tables),
`stage5_fire_effect_operational.png`,
`stage5_fire_effect_after_publication.png`.

## 18. Stage 6 benchmark outputs (`results/benchmark/`, `data/benchmark/`)

All are written by `src/benchmark.py`; none replaces Stage 2/3 data. Existing
files are copied to a timestamped `.__previous-*` sibling before a new run.

### 18.1 `results/benchmark.csv` (the SPEC file)

One row per scaling slice, mirrored at
`results/benchmark/benchmark_scaling.csv`:

| column | meaning |
|---|---|
| slice_years | 1, 3, 5 or 6 calendar years from 2015 |
| period | first-last year label |
| fire_rows | real fire detections read in that slice |
| pandas_median_s / spark_median_s | median of 3 timed runs |
| pandas_cold_s / spark_cold_s | first in-process run |
| pandas_over_spark_ratio | pandas median / Spark median (<1 means pandas faster) |
| measured_faster | framework with the lower median |
| pandas_process_peak_bytes | Python process lifetime peak working set after the pandas task |
| spark_jvm_heap_used_bytes | JVM heap snapshot after the Spark task |
| spark_jvm_peak_bytes | `java.exe` lifetime peak working set |
| output_rows | city-day rows produced |
| notes | protocol line |

### 18.2 `results/benchmark/` tables

| file | columns / content |
|---|---|
| raw_timings.csv | timestamp, experiment, task, dataset, slice_years, detail, framework, phase (cold/warmup/timed), rep, seconds, rows_in, rows_out, notes; 344 rows in the final run |
| aggregated.csv | per group: reps, cold_s, warmup_median_s, median_s, min_s, max_s, rows_in, rows_out, notes; 70 groups |
| csv_vs_parquet.csv | dataset, layout (single_file/partitioned_parquet/unpartitioned_parquet/single_csv), format, writer, reader, filter, bytes, files, rows, write_median_s, read_median_s, notes; 30 rows |
| csv_vs_parquet_quality.csv | dataset, rows_csv, rows_parquet, columns_csv, columns_parquet, null_count_mismatches, numeric_max_abs_diff, date_mismatches, string_mismatches, boolean_mismatches, notes |
| memory.csv | dataset, framework, metric (deep_bytes / process_working_set_bytes / jvm_heap_used_bytes / jvm_working_set_bytes), bytes, rows, notes |
| equivalence.csv | one row per checkpoint pair: rows_pandas, rows_spark, rows_equal, columns_match, numeric_max_abs_diff, numeric_mismatch_columns, exact_mismatch_columns, ok, task |
| configuration | config.json (protocol, slices, datasets, paths, known limits), environment.json (OS/CPU/RAM/packages/Java/Spark settings), summary.json (input rows, all experiment medians, equivalence and artifact status, caveats) |
| verification.json | independent verifier result: checks_total/passed/failed, failures, input rows, and every named check |
| determinism.json | comparison of two full runs: 17 named checks, failures, and per-task run-A/run-B medians |
| earlier_hashes_before.json / earlier_hashes_after.json | SHA-256 of 3,140 earlier files, before and after the benchmark |
| input_hashes.json | pointers to the before/after files and `changed_files: []` |
| logs/benchmark.log, logs/verification.log, logs/console*.log | producer, verifier and console output |

### 18.3 `data/benchmark/`

| path | content |
|---|---|
| checkpoints/*.csv | 18 task outputs in pandas and Spark versions (`<task>__pandas.csv`, `<task>__spark.csv`); scaling_1y/3y/5y/6y, agg_*, filter_*, join_weather_aqi, fmt_<dataset>_<format>__<framework>, partition_features_delhi |
| formats/<dataset>/csv_rep0..4.csv, parquet_rep0..4.parquet | pandas-written canonical copies; `rep4` is the file read by both read benchmarks |
| formats_spark/<dataset>/<format>/rep0..4/ | Spark coalesced(1) outputs (sizes exclude `_SUCCESS` and `.crc`) |
| partitioned/features_by_city/ | Spark `partitionBy("City")` copy (24 part files, 6 City folders) |
| partitioned/features_unpartitioned/ | single-file Parquet copy |

### 18.4 Figures (`results/figures/`)

`stage6_benchmark_time_vs_size.png` (scaling medians with min-max bars),
`stage6_benchmark_read_times.png` (read medians by dataset),
`stage6_benchmark_operations.png` (aggregate/filter/join medians),
`stage6_benchmark_csv_vs_parquet_size.png` and
`stage6_benchmark_csv_vs_parquet_read.png` (format size and read time).

## 19. Stage 7 dashboard mappings and evidence (2026-11-27)

Stage 7 creates **no analytical data table**. It reads the Stage 2-6 outputs
listed in `app/airtrace/settings.py` and adds only presentation copies,
display-only geometry and validation records.

### 19.1 Dashboard source mapping

| Page | Saved source files |
|---|---|
| Project Overview | `results/metrics.json`, `results/monthly_fires.csv`, `results/yearly_fires_pm25.csv`, Stage 4 result CSVs and the processed feature table |
| Fire Activity Explorer | `data/processed/fires/` (VIIRS_SNPP_SP, N+H) |
| Air Quality Analysis | `data/processed/aqi/`, `data/processed/features/city_daily_features_all_types/` and `results/city_pm25_summary.csv` |
| Upwind Fire Explorer | processed fires, `data/processed/weather/weather_hourly/` and `city_daily_features_all_types` |
| Clustering and Seasonal Patterns | `cluster_profiles.csv`, `cluster_by_city.csv`, `cluster_by_month.csv`, `cluster_k_selection.csv`, `cluster_sensitivity.csv`, `city_month_clusters.csv` |
| Prescriptive Insights | `prescriptive_summary.json`, `prescriptive_city_priority.csv`, `prescriptive_month_priority.csv`, `prescriptive_high_risk_periods.csv`, `prescriptive_recommendations.csv` |
| Next-Day PM2.5 Prediction | six `results/forecasting/predictions_*.csv` files plus `model_comparison.csv`, `per_city_metrics.csv`, `feature_importance.csv`, `linear_coefficients.csv`, `fire_scenario_by_city.csv`, `issue_time_by_city.csv` |
| Spark vs Pandas Benchmark | `results/benchmark/benchmark_scaling.csv`, `aggregated.csv`, `csv_vs_parquet.csv`, `memory.csv`, `summary.json`, `environment.json` |

The fire Parquet loader adds `distance_km`, the great-circle distance from the
selected city, and filters it to `<= 300`. Study-wide rows have no single city
distance and are not assigned one.

### 19.2 Dashboard-only upwind fields

These fields exist only in the presentation DataFrame returned by
`annotate_day_fires`; they do not rewrite Stage 2 or Stage 3 files.

| field | type | meaning |
|---|---|---|
| `distance_km` | float | Great-circle city-to-detection distance using the 6371.0088 km mean Earth radius |
| `bearing_deg` | float | Initial compass bearing from city to detection; 0 north, 90 east |
| `wind_from_deg` | float | Hourly wind-from direction matched to the detection's IST hour; null if unknown |
| `wind_known` | bool | Whether a non-null detection-hour wind direction was available |
| `angular_diff_deg` | float | Smallest circular difference between bearing and wind-from direction, 0-180 degrees; null if wind is unknown |
| `upwind` | bool | `wind_known` and `angular_diff_deg <= 45` |
| `category` | string | `upwind`, `non-upwind` or `wind unknown` |

The reconciliation summary has `upwind`, `non_upwind`, `unknown_wind`, `total`
(detection counts) and `frp_upwind` (MW sum of upwind detections). On a real
zero-detection day the four counts and FRP sum are zero; missing PM2.5 is not
part of that zero-fill rule and remains null.

### 19.3 Prediction table selector

The labels in the prediction page map to the saved files as follows. Scenario A
has no fire predictors; Scenario B includes them. Type0 is the provisional
`type == 0` variant.

| selector label | stored table / prediction CSV |
|---|---|
| A / operational (no day-t PM2.5) | `scenario_a_operational` / `predictions_scenario_a_operational.csv` |
| A / after publication (not operational) | `scenario_a_after_publication` / `predictions_scenario_a_after_publication.csv` |
| B / operational (no day-t PM2.5) | `scenario_b_operational` / `predictions_scenario_b_operational.csv` |
| B / after publication (not operational) | `scenario_b_after_publication` / `predictions_scenario_b_after_publication.csv` |
| B vegetation-only / operational | `scenario_b_operational_type0` / `predictions_scenario_b_operational_type0.csv` |
| B vegetation-only / after publication | `scenario_b_after_publication_type0` / `predictions_scenario_b_after_publication_type0.csv` |

Prediction columns retain the Stage 5 definitions in section 17.2. The
`city_model_status` value `test_only_no_city_training` identifies Chandigarh;
its predictions come from the pooled model.

### 19.4 `results/stage7_validation.json` and `.log`

Written by `scripts/verify_stage7_dashboard.py` after each run.

| field | meaning |
|---|---|
| `stage` | 7 |
| `validated_at` | UTC timestamp of the verifier run |
| `runtime_seconds` | Wall-clock verifier runtime |
| `python`, `streamlit` | Versions used for validation |
| `status` | `PASS` only when every check passes |
| `passed`, `failed` | Check counts |
| `checks` | Ordered list of check records |

Each `checks[]` item has `name`, `status`, `seconds` and a `detail` object. The
12 names are `dashboard_sources_exist`, `processed_and_result_schemas`,
`pm25_missingness_and_aqi_equivalence`, `fire_arrow_query_and_city_disk`,
`upwind_reconstruction_matches_stage3`, `stored_predictions_equal_saved_metrics`,
`benchmark_tables_equal_saved_results`, `dashboard_is_read_only_and_spark_free`,
`all_eight_pages_apptest`, `filters_and_empty_states_apptest`,
`browser_screenshots_present` and `preserved_stage1_to_stage6_hashes`. The `.log`
file is the same outcome in one `PASS`/`FAIL` line per check plus a total line.

### 19.5 `results/stage7_browser_validation.json`

Written by `scripts/capture_stage7_browser.py` using Chrome DevTools Protocol.

| field | meaning |
|---|---|
| `captured_at`, `finished_at` | UTC start/end timestamps |
| `url`, `debug_port` | Local Streamlit URL and Chrome debugging port |
| `browser` | Protocol version, Chrome product, revision, user agent and JS version |
| `viewport` | Width and height; recorded as 1440x1000 |
| `pages` | Eight ordered page records |
| `interactions` | Three real filter-interaction records |
| `console_errors` | Browser console errors; empty in the passing run |
| `status` | `PASS` only when the capture's page and interaction gates pass |

Each `pages[]` item has `page`, `hero`, `state` and `screenshot`. `state`
includes `heroRenderId`, `finalSourceRenderId`, `finalSourceText`, `radios`,
`plotlyCharts`, `plotlyReady`, `clippedChartLabels`, `exceptions`,
`escapedMarkdown`, `running`, `tables`, `kpiCards`, `textLength`, `viewport`
and `visibility`. Matching render IDs prove the final source caption belongs
to the same complete Streamlit render as the page header. `screenshot` has
`file` and `bytes`.

Each `interactions[]` item has `page`, `filter`, `value` and `screenshot`.
The three recorded filters are Fire Activity `Area`, Prediction `Prediction
table` and Benchmark `Task`.

### 19.6 Preservation manifest and screenshots

`results/stage7_preserved_hashes_before.json` has `captured_at`, `roots` and
`files`. `files` maps each project-relative path to its SHA-256 before Stage 7;
the verifier's preservation detail reports `files_checked`, `changed`,
`missing` and the original `captured_at`. The final passing run checked 5,292
files with no changes or omissions.

`results/stage7_screenshots/` contains presentation evidence only:

| file | rendered state |
|---|---|
| `01_overview.png` .. `08_benchmark.png` | One complete default page per approved navigation item |
| `09_fire_activity_delhi.png` | Fire Activity filtered to the Delhi 300 km disk |
| `10_prediction_scenario_b_operational.png` | Scenario B operational stored predictions |
| `11_benchmark_selected_task.png` | Benchmark task `aqi_city_month` |

## 20. Stage 8 audit records and results summary

### 20.1 `docs/RESULTS_SUMMARY.md`

A one-page, resume-safe summary of saved real results: retained data counts,
seasonal/city findings, correlation, OLS, K-Means, prescriptive priorities,
forecasting holdout, benchmark and delivery status. It is documentation, not an
analytical output; every number must trace to a saved CSV/JSON/Parquet artifact.

### 20.2 `results/stage8_audit/pre_audit_hashes.json`

Pre-audit SHA-256 inventory. Top-level fields include `captured_at`, `root`,
`excluded_dirs`, `file_count`, `total_bytes` and `files`. `files` maps each
project-relative path to its SHA-256. The baseline contains 5,688 files and
1,104,525,224 bytes. The audit directory and cache directories are excluded so
fresh evidence does not invalidate its own comparison.

### 20.3 `baseline_adjustments.json` and `canonical_validation_backup/`

`baseline_adjustments.json` records why the newly created Stage 8 utility's
hash was rebased after its exclusion logic was corrected. It reports
`pre_existing_files_rebased: 0`. The backup contains 36 canonical
validation/log records copied before fresh verifier runs; those copies protect
approved closeout records from verifier timestamp rewrites.

### 20.4 `command_records.json`, `logs/`, `fresh_records/` and `generated_backups/`

`command_records.json` is an ordered list of executed checks. Each record has
`label`, `command`, `exit_code`, `seconds`, `log`, `fresh_primary_record`,
`fresh_status`, `fresh_passed`, `fresh_total` and `fresh_failed_checks`; some
records also carry recovery/harness details. `logs/` stores complete command
output. `fresh_records/<label>/` preserves each verifier's newly generated
records separately. `generated_backups/` retains timestamped previous records
created by verifiers. None of these directories replaces the canonical result.

### 20.5 `wrapper_failure.json` and `wrapper_failure_artifacts/`

`wrapper_failure.json` records the recovered evidence-wrapper incident: the
wrapper exited 1 after moving four canonical audit copies, and recovery restored
all 36 canonical copies from unchanged originals after hash verification.
`wrapper_failure_artifacts/` retains the 17 mistakenly moved duplicates as
incident evidence. No raw, processed, model, analytical, dashboard or screenshot
file was changed by the incident.

### 20.6 `stage6_guard_diagnosis.json`

Independent diagnosis of the Stage 6 verifier's one failing hash guard. It
records 299 changed paths, all attributable to later Stage 7/8 evidence, and
zero protected raw/processed/model/Stage 2-5 analytical changes. The canonical
Stage 6 closeout remains the authoritative 189/189 record.

### 20.7 Integrity comparison JSON files

`pre_verification_integrity.json`, `post_verification_pre_docs_integrity.json`
and `post_documentation_integrity.json` compare current files against the
pre-audit baseline. Important fields are `baseline_file_count`,
`current_file_count`, `status`, `protected_ok`, `documentation_changes_allowed`,
`documentation_missing`, `documentation_additions_allowed`, `protected_changes`,
`protected_missing` and `unexpected_additions`. A final `PASS` requires unchanged
protected files and no unexpected additions; documentation changes are listed
explicitly rather than treated as analytical changes.

### 20.8 Final quality logs and summary

`results/stage8_audit/final_quality_checks.json` summarises final exit codes and
evidence paths. Supporting logs are `final_syntax_dependencies.log`,
`final_documentation_links.log`, `final_secret_scan.log`,
`final_reproducibility.log`, `final_directory_structure.log` and
`final_integrity_compare.log`. They record Python syntax/import checks, pinned
dependency versions, local-link resolution, placeholder-aware credential scan,
README command/artifact checks, the summarized directory inventory and the final
protected-artifact comparison.
