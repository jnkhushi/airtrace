# Dataset catalog

Complete inventory and provenance of every raw dataset used by Airtrace.
Every statement is tagged:

* **VERIFIED** - observed directly in the files on disk, in the raw API
  response, or on the official publisher page on 2026-11-26.
* **INTERPRETED** - a reasoned reading of verified facts; not explicitly
  stated by the publisher.
* **UNKNOWN** - not established anywhere; deliberately not guessed.

All file sizes are bytes as stored under `data/raw/`. SHA-256 values are from
`results/data_audit_summary.json`, produced by `scripts/audit_data.py`
(exit code 0 on 2026-11-26 13:23).

## 0. At a glance

| dataset | publisher | files on disk | bytes | records | period | status |
|---|---|---|---:|---:|---|---|
| Air quality (Kaggle / CPCB) | CPCB (measurements), Vopani on Kaggle (compilation) | 1 zip + 5 CSV | 373,016,222 | 3,434,524 data rows + 230 stations | 2015-01-01 .. 2020-07-01 | present, audited |
| Weather (Open-Meteo) | Open-Meteo (ECMWF IFS/ERA5/ERA5-Land reanalysis) | 6 JSON | 14,206,593 | 315,648 hourly records | 2015-01-01 00:00 .. 2020-12-31 23:00 IST | present, audited |
| Fire detections (NASA FIRMS) | NASA FIRMS / LANCE, product from NASA Land SIPS + UMD | 439 chunk CSV + 1 manifest | 110,617,454 | 1,427,538 detections | 2015-01-01 .. 2020-12-31 | present, audited |

Raw total excluding the duplicate zip: **421,349,567 bytes (421.35 MB)**;
including the zip: **497,819,146 bytes (497.82 MB)**. AQI data rows:
29,531 + 707,875 + 108,035 + 2,589,083 = **3,434,524**. Weather hourly
records: 6 x 52,608 = **315,648**. Fire detections: **1,427,538**.

---

## 1. Air quality - "Air Quality Data in India (2015 - 2020)"

### 1.1 Identity and provenance

| item | value | status |
|---|---|---|
| Exact title | Air Quality Data in India (2015 - 2020) | VERIFIED (Kaggle page title and JSON-LD `name`) |
| Publisher of measurements | Central Pollution Control Board (CPCB), Government of India | VERIFIED (Kaggle description: "made publicly available by the Central Pollution Control Board: https://cpcb.nic.in/") |
| Compiler / uploader | Kaggle user **Vopani** (`rohanrao`), displayed name Vopani | VERIFIED (JSON-LD `creator`) |
| Kaggle dataset id | 630055 | VERIFIED (JSON-LD `identifier`) |
| Version | **12** | VERIFIED (JSON-LD `version`) |
| Last modified | **2020-07-28T12:33:10Z** | VERIFIED (JSON-LD `dateModified`; zip member timestamps 2020-07-28 12:33-12:34 agree) |
| Official page | https://www.kaggle.com/datasets/rohanrao/air-quality-data-in-india | VERIFIED |
| Download URL actually used | https://www.kaggle.com/api/v1/datasets/download/rohanrao/air-quality-data-in-india | VERIFIED (this session's acquisition command) |
| Download date | **2026-11-26, 12:29 IST** | VERIFIED from preserved file mtime of the zip (`2026-11-26T12:29:15`); Kaggle does not record it in the file |
| Original format | ZIP archive containing 5 CSV files | VERIFIED (`zipfile` listing, CRC test OK) |
| Licence | **CC0 1.0 Universal (Public Domain Dedication)** | VERIFIED (JSON-LD `license`, link to creativecommons.org/publicdomain/zero/1.0/) |
| Attribution | Not legally required under CC0; cite the dataset and CPCB academically | INTERPRETED from the CC0 terms |

### 1.2 Files, sizes and integrity

| file | bytes | MB | rows | columns | SHA-256 |
|---|---:|---:|---:|---:|---|
| kaggle_air_quality_india.zip | 76,469,579 | 76.470 | - | - | `4ce4e048e6698b277b6d8f14d830c1f7434769416302dcdbab4f0826ee750ff9` |
| city_day.csv | 2,574,056 | 2.574 | 29,531 | 16 | `0d84b21c3e4878bbad8df362f2ab05f61ad959538dddf5918e714077ed3c1847` |
| city_hour.csv | 65,648,581 | 65.649 | 707,875 | 16 | `fae474062ec6b10af7c5b2ac4e32f5c240a0ef80835ee3a50332fec06e2190a4` |
| station_day.csv | 8,634,105 | 8.634 | 108,035 | 16 | `f07787eb4c36c53b07763f591ee29fa01fbaa4d18df1a470447d04def79677b9` |
| station_hour.csv | 219,675,434 | 219.675 | 2,589,083 | 16 | `26a423c66fe9763064d580ffb007150375cfa2056e62b29d52b1b7857af54fde` |
| stations.csv | 14,467 | 0.014 | 230 | 5 | `ce2b7081c3e3c89145613eb724d7d2149ef79c6e16f36bb8a835747a673ed410` |

`zipfile.ZipFile(...).testzip()` returned `None` (all CRCs valid) and the zip
has exactly 5 members, one per CSV. The CSVs were extracted from this zip and
the zip was kept untouched beside them.

### 1.3 Coverage and shape

* Daily and hourly data: **2015-01-01 to 2020-07-01**. `city_day` and
  `station_day` start at 00:00; the hourly tables' first timestamp is
  **01:00** (no 00:00 record), last is 2020-07-01 00:00. VERIFIED.
* **26 cities** in `city_day`; **127 cities** and **21 states** in the
  230-row station registry; **110 distinct stations** actually contribute
  `station_day`/`station_hour` rows. VERIFIED.
* No duplicate key rows: `(City, Date)`, `(City, Datetime)`,
  `(StationId, Date)`, `(StationId, Datetime)` all have 0 duplicates.
  VERIFIED.
* Geographic coverage: all-India urban monitors, not a spatially balanced
  grid. The six study cities are a subset (see section 4).

### 1.4 Collection methodology

* CPCB operates the national ambient air quality monitoring network
  (CAAQMS), publishes station readings and AQI through
  https://cpcb.nic.in/ and https://app.cpcbccr.com/AQI_India/. VERIFIED from
  the Kaggle description, which acknowledges CPCB and links both portals.
* The Kaggle compiler assembled hourly station data, hourly city data, daily
  station data and daily city data into four tables, and pre-computed AQI and
  `AQI_Bucket`. The exact aggregation rule from stations to city-day values is
  **not documented** in the dataset. UNKNOWN.
* Instruments, calibration history and CPCB's own QA/QC flags are **not**
  included in the CSVs. UNKNOWN.
* Hourly timestamps carry no timezone field. CPCB reports in Indian Standard
  Time (UTC+05:30); treating them as IST is an **INTERPRETED** assumption,
  relevant only to the hourly tables (the pipeline uses daily data).

### 1.5 Quality summary (all measured, see `docs/data_audit.md`)

* `city_day`: PM2.5 missing **15.57%** (4,598 of 29,531), PM10 **37.72%**
  (11,140), NO2 **12.14%** (3,585), NH3 **34.97%**, Xylene **61.32%**.
* AQI **15.85%** missing; **543** rows have AQI > 500, of which **93** exceed
  1000 (the index scale is 0-500). 412 of the 543 are Ahmedabad; the six
  study cities contribute 89 (Delhi 48, Gurugram 22, Lucknow 15, Amritsar 4).
  VERIFIED.
* No negative concentrations anywhere. Zeros occur only in NOx (740), CO
  (2,328), Benzene (3,802), Toluene (2,861), Xylene (1,747); they are kept as
  plausible sub-detection values. VERIFIED.
* PM2.5 maximum 949.99 ug/m3 (Gurugram); PM10 maximum exactly 1000.000 on a
  single Guwahati row. VERIFIED.
* `AQI_Bucket` distribution (non-null): Moderate 8,829; Satisfactory 8,224;
  Poor 2,781; Very Poor 2,337; Good 1,341; Severe 1,338. VERIFIED.

### 1.6 Known limitations

* Ends 2020-07-01, so the 2020 Oct-Nov stubble season has no AQI target.
* City-level values are aggregates of a changing station mix; a "city" series
  is not one fixed instrument.
* Coverage start differs by city: Delhi and Lucknow from 2015-01-01,
  Gurugram from 2015-11-27, Amritsar from 2017-02-27, Jaipur from 2017-06-14,
  Chandigarh only from 2019-09-02.
* Units are not stated inside the CSVs; see `DATA_DICTIONARY.md`, where the
  CPCB unit convention is marked as INTERPRETED.
* Column `AQI` is not a physical concentration and contains implausible values;
  the project uses PM2.5 as the target instead.

---

## 2. Weather - Open-Meteo historical archive

### 2.1 Identity and provenance

| item | value | status |
|---|---|---|
| Provider | Open-Meteo (open-meteo.com), Historical Weather API | VERIFIED (request URL and response schema) |
| Endpoint | `https://archive-api.open-meteo.com/v1/archive` | VERIFIED (`scripts/download_weather.py`) |
| Underlying data | "Best Match" blend of ECMWF IFS HRES, ERA5 (0.25 deg) and ERA5-Land (0.1 deg) | VERIFIED from Open-Meteo docs: "The default Best Match combines IFS HRES, ERA5 and ERA5-Land seamlessly." |
| Download date | **2026-11-26, 12:35-12:36 IST** | VERIFIED from file mtimes; the JSON payload has no timestamp |
| Original format | JSON, one file per city | VERIFIED |
| Licence | **CC BY 4.0** for the free API; free tier is non-commercial | VERIFIED (Open-Meteo Terms of Use: "You accept to the CC-BY 4.0 licence"; non-commercial free API) |
| Attribution | "Weather data by Open-Meteo.com" plus ECMWF/Copernicus | VERIFIED requirement of CC BY; exact wording is a recommendation |

Requested parameters (identical for all six cities):

```
latitude=<city lat>, longitude=<city lon>
start_date=2015-01-01, end_date=2020-12-31
hourly=temperature_2m,relative_humidity_2m,wind_speed_10m,
       wind_direction_10m,precipitation
wind_speed_unit=kmh
timezone=Asia/Kolkata
```

No `models=` parameter was sent, so the documented default **Best Match**
was used. VERIFIED from the stored `_request` object plus the docs.

### 2.2 Files and integrity

| file | bytes | MB | hourly rows | SHA-256 |
|---|---:|---:|---:|---|
| Amritsar.json | 2,356,728 | 2.357 | 52,608 | `a0fe28d1576f74b89cd0a28447be790ca081e55112c44807dbdc41de32a720b5` |
| Chandigarh.json | 2,367,792 | 2.368 | 52,608 | `7470eda1816bc569ba03d2d8238e12ea3aff223ab7e7369673a86822e933da2b` |
| Delhi.json | 2,374,302 | 2.374 | 52,608 | `52d50bb23af8351b44c61b04757e9e4e6a171589686ebd035cf15ba6745ab9db` |
| Gurugram.json | 2,371,017 | 2.371 | 52,608 | `b80be5e916447d35f605ab4b6d90d19f278e22169f34f551b90e3c76cb585e76` |
| Jaipur.json | 2,367,925 | 2.368 | 52,608 | `fca189c470211fa7ee6910a4a6cfbe2c1a9c8d1026ae6222483b9977855db3c8` |
| Lucknow.json | 2,368,829 | 2.369 | 52,608 | `c84f921974e92aba797dd711125e1eb0937e8df28bc6e158ec5138ea876ae384` |

Total **14,206,593 bytes**.

### 2.3 Coverage and grid

* 52,608 hours per city = 2,192 days x 24 hours, **2015-01-01 00:00 to
  2020-12-31 23:00**, timezone Asia/Kolkata (UTC+05:30, `utc_offset_seconds`
  19800). **0 nulls** in every variable. VERIFIED.
* The response returns the **nearest model grid cell**, not the requested city
  point. Requested and returned coordinates differ by up to about 0.05 deg
  (see the table in `docs/data_audit.md` section 3.1). VERIFIED.
* Elevations returned: Amritsar 234 m, Chandigarh 343 m, Delhi 214 m,
  Gurugram 228 m, Jaipur 431 m, Lucknow 117 m. VERIFIED.

### 2.4 Variables and measured ranges (all six cities, 0 nulls)

| variable | unit | observed range across cities |
|---|---|---|
| temperature_2m | degC | 1.2 .. 46.0 |
| relative_humidity_2m | % | 4 .. 100 |
| wind_speed_10m | km/h | 0.0 .. 48.9 |
| wind_direction_10m | degrees | 1 .. 360 |
| precipitation | mm (hourly amount) | 0.0 .. 46.6 |

Exact per-city minima, maxima and means are in `docs/data_audit.md` 3.2.

### 2.5 Collection methodology and limitations

* Reanalysis/model data, not a local weather station: the value for a city is
  the model grid cell containing it. VERIFIED.
* Best Match can switch source model by date (IFS HRES from 2017, ERA5 and
  ERA5-Land for the full period). The JSON does not identify which model
  produced each hour, so the series is not guaranteed to be model-homogeneous.
  VERIFIED that Best Match blends models; the per-hour model choice is
  UNKNOWN.
* 10 m wind is a proxy for the smoke transport layer (typically tens to
  hundreds of metres deep). This is a documented modelling assumption, not a
  data error.
* No uncertainty/ensemble members are requested; only deterministic values.
* Wind direction convention: meteorological "direction FROM which the wind
  blows" (0/360 = north, 90 = east). Open-Meteo labels it only as "Wind
  direction at 10 m"; the from-convention is the WMO/ECMWF standard that the
  underlying models follow. **INTERPRETED**, corroborated by the values and by
  ERA5's definition.

---

## 3. Fire detections - NASA FIRMS VIIRS S-NPP 375 m standard processing

**Status: COMPLETE.** 439 chunk CSVs plus a download manifest are on disk in
`data/raw/fires/`; **1,427,538** detections were measured by
`scripts/audit_data.py` on 2026-11-26. No value in this section is estimated.

### 3.1 Identity and product

| item | value | status |
|---|---|---|
| Provider | NASA FIRMS (Fire Information for Resource Management System), NASA ESDIS/LANCE | VERIFIED (firms.modaps.eosdis.nasa.gov) |
| Product / source code | **`VIIRS_SNPP_SP`** = Suomi-NPP VIIRS 375 m, standard processing | VERIFIED (FIRMS API source list; `src/config.py`) |
| Underlying product | VNP14IMG / VNP14IMGTML, Collection 2 (ML monthly archive) | VERIFIED (FIRMS FAQ and VIIRS C2 375 m User Guide) |
| Satellite / sensor | Suomi-NPP (S-NPP) / VIIRS | VERIFIED (every row has `satellite=N`, `instrument=VIIRS`) |
| Nominal pixel | 375 m at nadir after onboard aggregation; grows with scan angle | VERIFIED (User Guide) |
| Licence | NASA-led mission data are CC0; citation urged | VERIFIED (NASA Earthdata guidance) |
| Access method | FIRMS area CSV API, 5-day chunks, personal MAP_KEY | VERIFIED (439 manifest rows) |
| Download window | **2026-11-26 14:08-14:42 IST** | VERIFIED (file mtimes; the API response carries no download timestamp) |
| Files on disk | 439 `firms_VIIRS_SNPP_SP_*.csv` + `_download_manifest.csv` | VERIFIED |
| Total data size | **110,596,331 bytes (110.60 MB)**; with manifest **110,617,454 bytes** | VERIFIED |
| Corpus fingerprint | `4a501c24f7ee1e974b3ebf84fb3bf46be6eda035520d6c54bd1d39960863a851` | VERIFIED (SHA-256 over sorted `name:sha256` lines) |

### 3.2 Acquisition method

* Request: `https://firms.modaps.eosdis.nasa.gov/api/area/csv/<KEY>/VIIRS_SNPP_SP/70.0,24.0,84.0,34.5/<days>/<start_date>`; the key is never written to disk or logs.
* **439 requests**: 438 chunks of 5 days plus one of 2 days (2020-12-30..2020-12-31), covering 2,192 days exactly once. 1.5 s between calls.
* Manifest: **439 attempts, all `ok`**, 0 `request_error` / `http_*` / `invalid_response` / `invalid_key`; total rows recorded 1,427,538, total bytes 110,596,331 (matches the files).
* Every response was validated before writing: one of the documented FIRMS schemas, constant field count per row, categorical confidence, satellite `N` and instrument `VIIRS`. HTML/error bodies were rejected. Files were written to `.part` and atomically renamed; a resumed chunk would be skipped only after the same validation.
* Per-file sizes and SHA-256: `results/fire_file_hashes.csv`. Size range 1,757 .. 2,398,022 bytes; zero-byte files 0.

### 3.3 Actual schema (15 columns, identical in all 439 files)

| column | observed content | note |
|---|---|---|
| latitude, longitude | 24.0000..34.49998 N, 70.00001..83.99997 E | pixel centres inside the requested bbox |
| bright_ti4, bright_ti5 | brightness temperatures | I-4 / I-5 channels |
| scan, track | 0.32..0.80, 0.36..0.78 (median 0.43, 0.44) | pixel dimensions; unit km is INTERPRETED from the FIRMS table |
| acq_date, acq_time | 2015-01-01..2020-12-31, valid HHMM | UTC acquisition |
| satellite | `N` in every row | Suomi-NPP |
| instrument | `VIIRS` in every row | |
| confidence | raw lowercase `l`, `n`, `h` | categorical VIIRS classes, uppercased for reporting |
| version | `2` in every row | Collection 2 (INTERPRETED); does not establish the within-collection product version (see 3.6 and 6) |
| frp | 0.04..569.58 | Fire Radiative Power, **MW** |
| daynight | `D` 1,166,040 / `N` 261,498 | day / night acquisition |
| type | 0, 2, 3 (type 1 absent from the raw corpus) | 0 presumed vegetation fire, 2 other static land source, 3 offshore |

The web response is therefore the documented 14-column schema **plus a trailing
`type` column**; it is not the 29-field ML form. The downloader accepted it
because the 14 documented columns are present and row widths are constant.

### 3.4 Temporal coverage (measured)

First/last acquisition: **2015-01-01 .. 2020-12-31** (UTC dates). 2,190 distinct
dates out of 2,192; the two dates with **zero detections** are **2019-07-27**
and **2019-08-01**.

| year | detections |
|---|---:|
| 2015 | 189,732 |
| 2016 | 312,051 |
| 2017 | 223,191 |
| 2018 | 246,966 |
| 2019 | 237,512 |
| 2020 | 218,086 |

| month | detections |
|---|---:|
| Jan | 37,999 |
| Feb | 55,893 |
| Mar | 58,255 |
| Apr | 213,227 |
| May | 330,002 |
| Jun | 38,896 |
| Jul | 7,065 |
| Aug | 3,309 |
| Sep | 11,337 |
| Oct | 238,822 |
| Nov | 368,866 |
| Dec | 63,867 |

October + November account for **607,688 detections (42.57%)**. Oct-Nov by
year: 2015 94,257; 2016 134,345; 2017 97,552; 2018 92,971; 2019 71,471;
2020 117,092. Busiest Oct-Nov days: 2016-11-07 (9,887), 2016-11-06 (7,314),
2020-11-07 (7,308), 2019-11-05 (6,830), 2016-11-01 (6,327). The April-May peak
(543,229 detections, 38.05%) shows the archive is bimodal; it is not only a
stubble-season product.

### 3.5 Geographic coverage (measured)

* Latitude **24.0000 .. 34.49998 N**, longitude **70.00001 .. 83.99997 E**.
* Points outside the requested bbox: **0**.
* Detections within 300 km of each city (all detections, before any Stage 2
  confidence/type filter): Delhi 495,434 (34.7%); Gurugram 471,068 (33.0%);
  Amritsar 800,043 (56.0%); Chandigarh 766,689 (53.7%); Jaipur 114,571 (8.0%);
  Lucknow 263,594 (18.5%). Circles overlap, so these do not sum to the corpus.
* Latitude bands: 24-26 175,244; 26-28 118,821; 28-30 352,671; 30-32 654,333;
  32-34 118,340; 34-34.5 8,129.
* The CSV has **no state or district field**. Punjab/Haryana totals cannot be
  claimed from this file without an administrative boundary layer, which is not
  part of the raw data.

### 3.6 Confidence, day/night and type (measured)

| confidence | detections | % |
|---|---:|---:|
| N (nominal) | 1,203,708 | 84.32 |
| L (low) | 181,136 | 12.69 |
| H (high) | 42,694 | 2.99 |

| day/night | detections | % |
|---|---:|---:|
| D (day) | 1,166,040 | 81.68 |
| N (night) | 261,498 | 18.32 |

| type | meaning | detections | % |
|---|---|---:|---:|
| 0 | presumed vegetation fire | 1,388,616 | 97.27 |
| 2 | other static land source | 38,643 | 2.71 |
| 3 | offshore | 279 | 0.02 |

`type` 1 (active volcano) does not occur anywhere in the raw corpus, so its
absence is not a result of the confidence filter. Stage 2 keeps confidence N/H
and **does not apply** a `type == 0` filter: all types remain in the fire
table. The filter is **provisional** and is not a claim that every kept row is
agricultural burning, or that all type classifications are correct. Every row
reports `version=2`, which is consistent with Collection 2 but does not
establish the within-collection product version. User Guide 1.2 section 6.1
records that product versions 1 and 2 mislabelled many type-2 hotspots as
type-0, fixed in v3 in May 2025. The files were downloaded in November 2026, so
v3 is expected, but this is **INFERRED, not VERIFIED** from the CSV. Stage 3
completed both all-types and type-0-only feature variants (D31). The measured
sensitivity is recorded in `results/type_filter_sensitivity.csv`: across all six
cities, type 0 reduces within-radius pairs by 1.3302% and upwind pairs by 0.9916%,
with larger relative differences for Jaipur and small-count months. The filter
remains provisional and is not a crop-residue label.

### 3.7 FRP (measured, MW)

| statistic | MW |
|---|---:|
| non-null | 1,427,538 |
| min | 0.040 |
| p25 | 2.360 |
| median | 4.020 |
| mean | 5.728 |
| p75 | 6.800 |
| p95 | 15.760 |
| p99 | 31.440 |
| max | 569.580 |
| sum | 8,176,771.130 |
| missing / zero / negative | 0 / 0 / 0 |

FRP is pixel-integrated radiative power in megawatts; it is not burned area and
not a count of fires.

### 3.8 Data quality (measured)

* Nulls: **0** in every one of the 15 columns; 0 rows missing any required field
  (latitude, longitude, acq_date, confidence, frp).
* Duplicates: **0** fully duplicated rows; **0** duplicates on
  `(latitude, longitude, acq_date, acq_time, satellite)`.
* Invalid acquisition dates: **0**; invalid HHMM times: **0**; rows whose date
  falls outside their own chunk's requested range: **0**.
* Chunk integrity: 439/439 present, 0 missing, 0 overlapping, 0 longer than
  5 days, 0 zero-row files, one shared header across all files.
* Manifest: 439 attempts, 439 `ok`, 0 failures.

### 3.9 Known limitations

* A detection is a hot pixel, not a counted fire: one large burn can produce
  several detections, and small, short-lived or cloud-covered burns are missed.
* 375 m is the nominal nadir pixel; scan/track (0.32-0.80 km here) grow toward
  the swath edge, and geolocation carries residual error.
* S-NPP gives a few looks per day; fires that start and end between overpasses
  are invisible, and heavy cloud or smoke can hide others.
* FRP saturates for very large fires and is a radiative measure, not area.
* Confidence classes are algorithmic. Low confidence is associated with sun
  glint/water and a brightness-temperature anomaly below 15 K (User Guide 1.2;
  FIRMS FAQ), which is why Stage 2 keeps N/H. Any hot-soil or industrial-heat
  explanation is an inference, not a User Guide statement.
* `type` distinguishes vegetation from static/offshore sources, but "presumed
  vegetation fire" still includes forest, grassland and waste burning; it does
  not identify crop residue burning. Because the CSV reports `version=2`
  without the within-collection product version, the `type == 0` filter is
  provisional (see 3.6).
* Two zero-detection calendar days exist; they mean no detection passed the
  algorithm, not that no fire occurred.
* The archive ends 2020-12-31 while AQI ends 2020-07-01, so the 2020 Oct-Nov
  season has fire data but no PM2.5 target.

---

## 4. Six-city coverage (final, measured)

All six cities are retained. "Training eligible" reflects only the
time-based split (2015-2018) and actual PM2.5 availability; no city is
silently dropped from descriptive analysis.

| city | lat, lon used | first date | last date | rows | PM2.5 missing | train rows / PM2.5 | test rows / PM2.5 | role |
|---|---|---|---:|---:|---:|---:|---:|---|
| Delhi | 28.6139, 77.2090 | 2015-01-01 | 2020-07-01 | 2,009 | 0.1% | 1,461 / 1,459 | 548 / 548 | main receptor (NCR) |
| Gurugram | 28.4595, 77.0266 | 2015-11-27 | 2020-07-01 | 1,679 | 9.2% | 1,131 / 977 | 548 / 548 | NCR receptor |
| Amritsar | 31.6340, 74.8723 | 2017-02-27 | 2020-07-01 | 1,221 | 10.5% | 673 / 553 | 548 / 540 | source belt |
| Chandigarh | 30.7333, 76.7794 | 2019-09-02 | 2020-07-01 | 304 | 4.9% | 0 / 0 | 304 / 289 | descriptive only (test-only) |
| Jaipur | 26.9124, 75.7873 | 2017-06-14 | 2020-07-01 | 1,114 | 1.1% | 566 / 554 | 548 / 548 | comparison (SW) |
| Lucknow | 26.8467, 80.9462 | 2015-01-01 | 2020-07-01 | 2,009 | 5.1% | 1,461 / 1,359 | 548 / 548 | comparison (E) |

Six-city totals: **8,336 daily rows, 7,923 with PM2.5**. Station registry
counts for the six cities: Delhi 38, Gurugram 4, Amritsar 1, Chandigarh 1,
Jaipur 3, Lucknow 5 = **52 listed stations**; `station_day` rows for the six
cities total **58,904**.

---

## 5. Attribution wording

Suggested attribution block for the report/dashboard:

> Air quality: Central Pollution Control Board (CPCB), Government of India;
> compiled as "Air Quality Data in India (2015 - 2020)" by Vopani on Kaggle
> (CC0 1.0). Weather: Open-Meteo.com historical archive (CC BY 4.0), based on
> ECMWF IFS/ERA5/ERA5-Land. Fire detections: NASA FIRMS, VIIRS S-NPP 375 m
> standard processing (VNP14IMGML); NASA data are CC0, citation requested.

## 6. What is still not verifiable

| question | status |
|---|---|
| CPCB's station-level QA/QC flags and calibration history | UNKNOWN - not in the Kaggle files |
| Exact rule used to aggregate stations into `city_day` | UNKNOWN - not documented by the compiler |
| Whether hourly AQI timestamps are IST | INTERPRETED as IST (CPCB convention); no field in the file |
| Which Open-Meteo model produced each hourly value | UNKNOWN - Best Match blend, model not labelled per row |
| Exact SP API column set | **RESOLVED** - the area API returned the 14 documented web columns plus a trailing `type` (15 total), identical in all 439 files |
| Meaning of `version=2` | INTERPRETED as Collection 2 from the product documentation; the CSV stores only the bare number |
| Within-collection product version | **NOT VERIFIED** - the CSV does not expose it; v3 is expected from the November-2026 download date, but the `type` classifications remain provisional (see 3.6) |
| Whether a given detection is crop-residue burning | UNKNOWN - the product flags thermal anomalies and a broad `type` class, not land use or cause |
| CPCB licence for the underlying government data | UNKNOWN - the Kaggle compilation is CC0; no separate licence file is bundled |
