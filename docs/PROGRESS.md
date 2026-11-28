# Progress log

Each stage is logged here with commands run, real numbers and open issues.

## Stage 1 - Setup and data audit (2026-11-26)

**Done**
* Folder structure created exactly as in the spec (`data/`, `src/`, `app/`,
  `results/figures/`, `docs/`, `scripts/`), plus `SPEC.md`, `requirements.txt`,
  `.gitignore`, `src/config.py` (paths, 6 cities, radius 300 km, ±45°, lags,
  train/test years).
* `spark.range(10).count()` = **10** with Spark 4.3.0 / OpenJDK 25.0.5.
* AQI dataset downloaded from Kaggle and extracted into `data/raw/aqi/`:
  zip **76,469,579 bytes**, 5 files.
  `city_day.csv`: **29,531 rows**, **26 cities**, **2015-01-01 .. 2020-07-01**,
  0 duplicate (city, date) rows.
  `stations.csv`: 230 stations. Hourly files present (city_hour 65.6 MB,
  station_hour 219.7 MB) but not needed for the daily pipeline.
* Weather downloaded from the Open-Meteo archive for all 6 cities:
  **52,608 hourly rows each** (2015-01-01 00:00 .. 2020-12-31 23:00),
  **0.00% nulls** in temperature / RH / wind speed / wind direction.
* `scripts/audit_data.py` run; full profile in `docs/data_audit.md`.
* City selection fixed from the coverage table (see DECISIONS.md D3):
  Delhi, Gurugram, Amritsar, Chandigarh, Jaipur, Lucknow.
* `scripts/download_fires.py` written and dry-run validated: 439 five-day
  chunks, exits with a clear error when no MAP_KEY is set.

**Blocked / pending (as of this checkpoint; superseded later the same day)**
* **FIRMS fire archive is not on disk at this point.** It was downloaded later
  on 2026-11-26 - see "FIRMS acquisition complete and audited" at the end of
  this file. Until then the fire ETL, upwind join, models, benchmark and
  dashboard could not run.
* ~~Spark cannot write/read files~~ **RESOLVED 2026-11-26** - winutils
  installed and verified; see "Environment unblock" below.
* `docs/data_audit.md` showed the fire section as PENDING at this checkpoint; it
  was regenerated after the download with the measured archive (1,427,538
  detections).

**Real coverage facts already visible**
* Delhi: 2,009 rows, 0.1% PM2.5 missing. Gurugram: 1,679 rows, 9.2% missing.
  Amritsar: 1,221 rows from 2017-02-27, 10.5% missing. Jaipur: 1,114 rows,
  1.1% missing. Lucknow: 2,009 rows, 5.1% missing but PM10 100% missing.
  Chandigarh: 304 rows from 2019-09-02.
* `AQI` column has 93 values > 1000 (implausible); no negative concentrations.

## Environment unblock - Windows Hadoop winutils (2026-11-26)

Executed from `<PROJECT_ROOT>`. The C-drive copy was not
touched.

**Installed**
* Source: `cdarlint/winutils`, pinned commit `7386986d5d8a079b5cd4464f4599766dd27e7d13`,
  folder `hadoop-3.3.6/bin`. Both downloads were verified to be the exact git
  blobs of that commit (winutils.exe blob `676b246c48c9101ea8565b18a8aa71e16e356789`,
  hadoop.dll blob `2a3e2e88b0c507985bef7467db9f723aae18a31e`).
* `<HADOOP_HOME>\bin\winutils.exe` - 119,296 bytes, SHA-256
  `496A591EB1E67DF2A620F710D529BA6DDFE1C19149E6647CC4E320BB0EFD8553`.
* `<HADOOP_HOME>\bin\hadoop.dll` - 78,848 bytes, SHA-256
  `D7AB36A68518748CEF142BE2DA5069B4C763C2CD764C1D2E6AC48C7200405BE3`.
* Both are x64 PE32+, unsigned (no Authenticode signature). Windows Defender is
  disabled on this machine (McAfee is the active antivirus), so a Defender scan
  could not run; McAfee real-time protection remains active.
* `winutils.exe ls <HADOOP_HOME>` ran successfully, exit code 0.

**Environment (user scope only)**
* `HADOOP_HOME=<HADOOP_HOME>`.
* User `PATH` appended with `<HADOOP_HOME>\bin` (length 319 -> 333). Machine PATH,
  JAVA_HOME and all other variables were left unchanged.

**Versions**
Java 25.0.5, PySpark 4.3.0, Hadoop client 3.5.0, Windows x64.

**Verification (fresh Python process after configuration)**
```
python scripts/verify_env.py
spark.range(10).count() = 10
SPARK_OK
Parquet round-trip rows: 100
SPARK_PARQUET_OK
exit code 0
```
Additional I/O test in a temp directory outside the project:
`partitioned_read=4 prune_2020_10=2 after_overwrite=4 csv_city_day_rows=29531`
(partitioned Parquet write, partition-pruned read, overwrite, and a real CSV
read of `data/raw/aqi/city_day.csv`).

**Still pending:** FIRMS fire archive (unchanged). Stage 2 was not started.

## Dataset transparency checkpoint (2026-11-26)

Executed from `<PROJECT_ROOT>`. Nothing was downloaded; no
raw file was modified. Purpose: make every dataset claim checkable before
Stage 2.

**Inventory measured on disk**
* AQI: 1 zip (76,469,579 B) + 5 CSVs (296,546,643 B; 373,016,222 B with the
  zip; 3,434,524 data rows: city_day 29,531, city_hour 707,875, station_day
  108,035, station_hour 2,589,083) + stations.csv 230 stations / 127 cities /
  21 states. Date range 2015-01-01 .. 2020-07-01. 0 duplicate keys in all four
  tables.
* Weather: 6 JSON, 14,206,593 B, 52,608 hourly rows each (315,648 total),
  2015-01-01 00:00 .. 2020-12-31 23:00 IST, 0 nulls.
* Fires: not on disk at this checkpoint (downloaded later the same day:
  110,596,331 B, 1,427,538 detections).
* Raw bytes excluding zip **before** the fire download: 310,753,236; including
  zip 387,222,815. Current totals after the download: 421,349,567 excluding the
  zip, 497,819,146 including it.

**Verification run**
```
python scripts/audit_data.py            -> exit 0
zip testzip                             -> None (valid)
extracted vs zip members                -> EXTRACTED_MATCHES_ZIP=True (5/5)
python scripts/download_weather.py      -> 6x "exists, skipping", WEATHER_EXIT=0
python scripts/download_fires.py        -> "ERROR: a 32-character FIRMS MAP_KEY
                                           is required.", FIRES_EXIT=2
```
Hashes and all computed statistics are in `results/data_audit_summary.json`;
the rendered audit is `docs/data_audit.md`.

**New documentation**
* `docs/DATASET_CATALOG.md` - provenance, URLs, sizes, hashes, licences,
  coverage, unknowns.
* `docs/DATA_DICTIONARY.md` - every column, dtype, unit, null count, meaning.
* `docs/DATASET_METHODOLOGY.md` - acquisition, cleaning plan, timezone/date
  policy, join policy, verification evidence.
* `docs/DATASET_VIVA_QA.md` - 62 project-specific Q&A.

**Corrections made from official sources**
* VIIRS confidence is L/N/H, not numeric 0-100 (MODIS is numeric). D4/D5 and
  `src/config.py` corrected.
* AQI > 500 rows are 543 (not 93; 93 are the subset > 1000). D14 and
  `config.AQI_INVALID_ABOVE = 500` updated.
* `src/config.py` now carries `FIRE_CONFIDENCE_CLASSES = ("N", "H")` and
  `FIRE_TYPE_VEGETATION = 0`.

**Six-city status (all retained)**
8,336 daily rows, 7,923 with PM2.5. Train/test PM2.5: Delhi 1,459/548,
Gurugram 977/548, Amritsar 553/540, Chandigarh 0/289 (test only), Jaipur
554/548, Lucknow 1,359/548. Chandigarh is kept in descriptive analysis and is
excluded only from training, explicitly.

**Not done (by instruction):** Stage 2, FIRMS download, any change to raw
files.

## FIRMS acquisition pre-flight (2026-11-26, before download)

No fire data was downloaded and the raw AQI/weather files were not touched.
Only `scripts/download_fires.py` and `scripts/audit_data.py` were hardened,
plus this documentation.

**Chunk plan verified by importing the generator**
```
chunks 439 days 2192 unique 2192
first 2015-01-01 last 2020-12-31
expected_days 2192 contiguous True
lengths [2, 5]
```
The script also asserts this plan internally and exits before any request if a
gap or overlap is introduced.

**Nine-point check**

| # | check | result |
|---|---|---|
| 1 | product is `VIIRS_SNPP_SP` | PASS - `config.FIRMS_SOURCE`, used in the URL; response validator requires satellite `N`, instrument `VIIRS` |
| 2 | chunks cover 2015-01-01..2020-12-31 without gaps/overlaps | PASS - 439 chunks, 2,192 unique days, contiguous, lengths <= 5 |
| 3 | API format/columns verified | PASS with one live caveat - endpoint/5-day/5,000-per-10-min confirmed on the FIRMS API page; documented 14-column schema is enforced, 29-field ML schema also recognised; the first real chunk is the final confirmation |
| 4 | confidence categorical L/N/H | PASS - numeric confidence is rejected by the validator (test: `confidence is not categorical L/N/H: '50'=1 (wrong product?)`); config keeps N/H |
| 5 | resumable, valid downloads not overwritten | PASS - existing files are re-validated; only a failing file is re-downloaded; writes go to `.part` then atomic rename |
| 6 | MAP_KEY from `FIRMS_MAP_KEY` | PASS - argument default is `os.environ.get("FIRMS_MAP_KEY","")` |
| 7 | key never printed/logged/written/committed | PASS - key not printed; exception text and error bodies redacted to `<MAP_KEY>`; manifest detail redacted; `data/raw/*` is gitignored; `--key` remains available but env is preferred |
| 8 | failed requests recorded in manifest | PASS - statuses `request_error`, `http_<code>`, `invalid_response`, `invalid_key`, with redacted detail |
| 9 | partial/error responses cannot count as success | PASS - HTTP status check, HTML/error rejection, schema check, per-row field-count check, confidence/satellite/instrument checks, atomic write; format failure stops with exit 4 |

**Validator tests (in-memory strings, no project data)**
```
valid14 -> rows 2, kind web
numeric_rejected: confidence is not categorical L/N/H: '50'=1 (wrong product?)
satellite_rejected: satellite values ['N20'] are not Suomi-NPP 'N'
html_rejected: HTML response, not CSV
key_error: Invalid MAP_KEY <MAP_KEY> | leaked: False
wrong_header_rejected: unexpected columns: latitude, longitude
valid_ml -> kind ml
```
The audit's fire section was exercised on a temporary fixture outside the
project (deleted afterwards) to confirm it renders all required sections; that
test caught and fixed a bbox-axis bug before any real data existed.

**State at this checkpoint (before the download)**
```
python scripts/download_fires.py   -> ERROR: a 32-character FIRMS MAP_KEY is required.
                                       (exit 2, no file, no manifest)
data/raw/fires                     -> empty
```
The next step was the user-run download with the local key; it was completed
later on 2026-11-26 (see the final section), after which
`python scripts/audit_data.py` measured the real archive.


## FIRMS acquisition complete and audited (2026-11-26)

The user ran `scripts/download_fires.py` with the MAP_KEY entered locally
(hidden prompt, environment variable only). The exit code printed by that
terminal was not captured in this session, so completion is asserted from the
files and manifest rather than from the exit code: **439** chunk CSVs exist,
`_download_manifest.csv` has **439 attempts, all `ok`**, and the summed manifest
rows/bytes match the files exactly.

**Measured archive**
- 439 files, 110,596,331 bytes (110.60 MB); manifest adds 21,123 bytes.
- 1,427,538 detections, 2015-01-01 .. 2020-12-31; 2 zero-detection dates
  (2019-07-27, 2019-08-01).
- One 15-column header in all files: the 14 documented web columns plus `type`.
  Confidence is stored lowercase (`l`/`n`/`h`); `version=2`; `satellite=N`;
  `instrument=VIIRS` in every row.
- Confidence: N 1,203,708 (84.32%), L 181,136 (12.69%), H 42,694 (2.99%).
- Oct-Nov: 607,688 detections (42.57%); Apr-May: 543,229 (38.05%).
- FRP: median 4.02 MW, mean 5.728 MW, p99 31.44 MW, max 569.58 MW.
- 0 nulls, 0 exact/key duplicates, 0 invalid dates/times, 0 outside bbox.
- Corpus SHA-256 `4a501c24f7ee1e974b3ebf84fb3bf46be6eda035520d6c54bd1d39960863a851`.

**Work done in this checkpoint**
- `scripts/audit_data.py` extended to compute schema consistency, monthly and
  Oct-Nov counts, day/night, type, satellite/instrument/version, scan/track,
  invalid times, rows outside their own chunk, zero-detection dates, per-city
  300 km counts and latitude bands; the summary JSON now carries the full FRP
  percentiles and all of the above.
- `docs/data_audit.md` and `results/data_audit_summary.json` regenerated
  (exit 0).
- `docs/DATASET_CATALOG.md` section 3 replaced with measured results;
  `docs/DATA_DICTIONARY.md` section 7 rewritten to the actual 15-column schema;
  `docs/DATASET_METHODOLOGY.md` section 3 converted from plan to record;
  `docs/DATASET_VIVA_QA.md` gained 26 measured FIRMS questions (Q65-Q90);
  `docs/DECISIONS.md` gained D24-D25.

**Boundary**
Stage 2 (ETL, Parquet, upwind features, modelling) has not started. Raw AQI,
weather and fire files are unchanged. All six cities remain in scope,
including Chandigarh as descriptive/test-only.

## Stage 2 - ETL to Parquet (2026-11-26)

Scope: the three ETL jobs, Parquet outputs, read-back verification and
documentation. No Stage 3 work (joins, haversine, upwind, lags) was started.

**New code**
* `src/etl_common.py` - Spark session (local[4], UTC session timezone,
  Hadoop env fallback), guarded partitioned writer, metrics merge, read-back.
* `src/etl_fires.py` - 439 chunks -> `data/processed/fires/`.
* `src/etl_aqi.py` - six-city `city_day` -> `data/processed/aqi/`.
* `src/etl_weather.py` - six Open-Meteo JSON -> `data/processed/weather/`.
* `scripts/verify_stage2.py` - raw-hash + Parquet verification.
* `src/config.py`: the stale fire-filter comment (previously said the `type`
  field might be absent) was corrected; constants are unchanged.

**Commands and exit codes**
```
python src/etl_fires.py            -> 0
python src/etl_aqi.py              -> 1 first attempt, 0 after fixing PM2.5 quoting
python src/etl_weather.py          -> 1 first attempt, 0 after fixing nested-row access
python src/etl_weather.py --replace -> 0 (coverage formatting corrected in Spark)
python scripts/verify_stage2.py    -> 0, 10/10 checks passed
```
Logs: `results/etl_fires.log`, `results/etl_aqi.log`,
`results/etl_weather.log`, `results/stage2_validation.log`.

**Measured results**
* Fires: 1,427,538 rows in; confidence N 1,203,708 / H 42,694 / L 181,136;
  181,136 excluded; 0 exact and 0 key duplicates; **1,246,402 rows out**
  (43,702,398 bytes; 7 year + 73 month folders; 511 Parquet files).
  All `type` values kept (0: 1,208,117; 2: 38,028; 3: 257; type 1 does not
  occur anywhere in the raw corpus, so its absence is not from the filter).
  261,498 night detections shift to the next IST day; 142 land on 2021-01-01.
* AQI: 29,531 rows in; 8,336 six-city rows out; no negatives; 89 AQI > 500
  nulled with bucket; 413 PM2.5 nulls (4.95%); max AQI 498; 6 year + 67 month
  folders; 836,762 bytes logical (~1.1 MB allocated).
* Weather: 6 JSON -> 315,648 hourly rows (52,608 per city); 0 duplicates and
  0 nulls; local 2015-01-01 00:00 .. 2020-12-31 23:00 IST, UTC 2014-12-31
  18:30 .. 2020-12-31 17:30; 6 year + 72 month folders; 4,877,299 bytes.

**Verification**
`results/stage2_validation.json` -> `all_passed: true`. All 12 AQI/weather
file hashes and the 439-file fire corpus fingerprint
`4a501c24...63a851` match Stage 1. Parquet read-back counts, per-city counts,
AQI ceiling and weather null counts all match `results/metrics.json`.

**Issues found and fixed during the run**
1. Spark 4 parsed an unquoted `PM2.5` as nested field `PM2`.`5`; dotted names
   are now backtick-quoted.
2. A `Row` from a nested struct cannot be indexed as `row["_request.timezone"]`;
   the fields are now aliased in the query.
3. Collecting weather timestamps into Python re-rendered them in the OS
   timezone; coverage is now formatted inside Spark.
4. The weather table was rewritten with `--replace` after fix 3, so
   `data/processed/weather.__previous-20261126-213523/` remains as the
   timestamped backup created by the safe writer.

**Boundary**
Stage 3 (city-day joins, haversine, upwind counts, lags) and everything after
it has not started. Raw files are unchanged; all six cities remain in scope.

## Stage 3 - upwind fire features and weather alignment (2026-11-26)

Scope: §3-§11 of the Stage 3 brief, checkpoints 1-6. No model training,
benchmark or dashboard. Every raw and Stage 2 file preserved.

**Decisions taken at Checkpoint 1**
* Wind matching: hourly, at the detection hour (D32).
* Feature window: 2015-01-01 .. 2020-12-31 (D33); IST 2021-01-01 is excluded
  because no weather row exists for it.
* Both fire variants kept (D31): all types and `type == 0`.

**New code**
* `src/features_common.py` - haversine, initial bearing, circular difference,
  circular mean, and the Spark column equivalents (`pmod`-based).
* `src/join_features.py` - Stage 2 inventory snapshot, geometry-padded
  candidate join, hourly wind match, both fire variants, weather daily
  circular mean, complete date grid, AQI join, lags, safe writes.
* `src/config.py` - added `EARTH_RADIUS_KM`, `FEATURE_START`, `FEATURE_END`.
* `src/etl_common.py` - `update_metrics(..., stage=...)` so Stage 3 writes
  under `stage3_features` without touching the Stage 2 block.
* `scripts/test_geometry.py` - 11 fixed geometry cases.
* `scripts/verify_stage3.py` - 48 read-only checks.
* `scripts/type_filter_sensitivity.py` - variant comparison CSV.
* Docs: new `docs/TYPE_FILTER_SENSITIVITY.md`; Stage 3 sections added to
  DATA_DICTIONARY, DATASET_METHODOLOGY, DECISIONS (D32, D33), LIMITATIONS.

**Commands and exit codes**
```
python scripts/test_geometry.py            -> 0, 11/11 passed
python src/join_features.py                -> 0 (first run; see fix 1)
python src/join_features.py --replace      -> 0 (final tables)
python scripts/verify_stage3.py            -> 1 first attempt (fix 2), then 0, 48/48
python scripts/type_filter_sensitivity.py  -> 0
```

**Measured results**
* Pairs within 300 km: 2,570,913 all-types, 2,536,705 type-0; geometry invalid
  0. Outside the window: 92 / 80 (all on IST 2021-01-01). In window:
  **2,570,821 / 2,536,625**; in-window detections 1,246,260.
* Upwind: 930,089 (36.18%) all-types; 920,866 (36.30%) type-0. Unknown wind:
  0 pairs, 0 city-days.
* FRP: 15,371,320.80 MW total / 5,821,338.74 MW upwind (A); 15,315,430.61 /
  5,804,924.67 (B). Upwind + non-upwind reconciles exactly on every city-day.
* Grid: 13,152 city-days per table (6 x 2,192); 72 month partitions, 146 files
  per table. Bytes: weather 721,260; A 975,298; B 951,795; features A
  3,017,850; features B 2,972,803.
* AQI join: 8,336 rows, 413 PM2.5 nulls inside them, 0 PM2.5 values outside
  AQI coverage. 2015-01-01 is the only incomplete fire day.
* Seasonal mean fires per city-day (A): Nov 889.89, Oct 543.24, May 420.41,
  Jul 5.41, Aug 2.38.
* Type-filter effect: A - B = 34,196 pairs (1.33%), 9,223 upwind pairs
  (0.99%), 55,890.19 MW (0.36%), 16,414.07 MW upwind (0.28%); largest city
  loss Jaipur 9.17%, largest month August 40.49% on a small base.

**Verification**
`results/stage3_validation.json` -> `all_passed: true` (48 checks). Raw
hashes, fire corpus `4a501c24...63a851`, the Stage 2 inventory snapshot and
Stage 2 row counts all match; a fresh pair rebuild reconciles every count and
FRP sum; three city-days recomputed from their 24 hourly rows in Python match;
every lag equals the earlier calendar day. Logs:
`results/stage3_validation.log`, `results/type_filter_sensitivity.log`,
`results/etl_features.log`.

**Issues found and fixed during the run**
1. First `join_features.py` run omitted `city_weather_daily` and printed a
   Delhi 2020-11 sample whose PM2.5 is null (AQI ends 2020-07-01). The weather
   table was added and the sample moved to Delhi 2019-11; the run was repeated
   with `--replace`, and the safe writer kept four `.__previous-20261126-23*`
   backups under `data/processed/features/`.
2. `verify_stage3.py` first attempt failed with
   `WINDOW_FUNCTION_NOT_ALLOWED_IN_CLAUSE`: the lag replay put `lag()` inside
   `filter()`. The expected value is now materialised as a column first; all
   48 checks then passed.
3. Checkpoint 1's probe used a tighter candidate box and undercounted by 72
   pairs; the pipeline's conservative padding (R/110 deg and
   R/(111.320 cos lat)) captures them. The probe was a measurement aid, not a
   result.

**Boundary**
Stage 3 is complete. No model, benchmark, dashboard or deployment was built,
and no raw or Stage 2 file was modified. Stage 4 requires explicit approval.

## Stage 4 - Checkpoint 1: descriptive analysis (2026-11-26)

Scope: monthly/yearly fire and PM2.5 climatology, per-city PM2.5 summaries,
city x month PM2.5, four figures. No correlation, regression, clustering,
prescriptive output or forecasting dataset was produced; Checkpoints 2-6
require separate approval.

**Commands and exit codes**
```
python -B src/analysis.py --checkpoint descriptive   -> 0 (three runs; see fix 1)
python -B scripts/verify_stage4.py                   -> 1 (21/22; fix 2) then 0, 23/23
```

**New or changed files**
* `src/stage4_common.py` (new): read-only daily loader, and CSV/figure writers
  that copy an existing result to `.__previous-<timestamp>` instead of
  overwriting it. Metrics reuse `etl_common.update_metrics`, which merges one
  section and preserves every other section.
* `src/analysis.py` (new): `--checkpoint descriptive` dispatcher; produces
  everything below and records `stage4_analysis.stage4_descriptive` in
  `results/metrics.json`.
* `src/config.py`: added `PM25_STANDARD_24H_UGM3 = 60.0` (CPCB 24-h standard).
* `scripts/verify_stage4.py` (new): 23 independent checks, including
  recomputing all four tables from the Parquet with pyarrow + pandas.
* Outputs: `results/monthly_fires.csv` (72 rows), `yearly_fires_pm25.csv`
  (36), `monthly_pm25.csv` (64), `city_pm25_summary.csv` (12),
  `results/figures/stage4_{monthly_fires, monthly_pm25_by_city,
  pm25_timeseries, city_month_pm25_heatmap}.png`,
  `results/stage4_analysis.log`, `results/stage4_validation.{json,log}`,
  `results/stage4_input_snapshot.json` (fingerprint of the five Stage 3
  feature tables).
* Docs: `DECISIONS.md` D34 (two forecasting scenarios; day-t PM2.5 not
  operational) and D35 (windows, strict `>` 60, unweighted pooling),
  `LIMITATIONS.md` Stage 4 section, `DATASET_METHODOLOGY.md` section 9,
  `DATA_DICTIONARY.md` section 11.

**Measured results (from the run above)**
* Input: `city_daily_features_all_types`, 13,152 city-days (6 cities x 2,192
  days, 2015-01-01..2020-12-31), 7,923 with PM2.5 (= 8,336 AQI rows - 413
  null PM2.5).
* Coverage (PM2.5 days / first date): Delhi 2,007 / 2015-01-01; Gurugram
  1,525 / 2016-01-22; Amritsar 1,093 / 2017-02-27; Chandigarh 289 /
  2019-09-02; Jaipur 1,102 / 2017-06-19; Lucknow 1,907 / 2015-03-20. All end
  2020-07-01.
* Fire climatology peaks in November: 889.89 mean detections per city-day
  within 300 km, 379.07 upwind. Secondary April-May bump (May 420.41 total in
  Stage 3's seasonal table).
* PM2.5 mean by calendar month (2015-2019) peaks in November at 150.1 ug/m3
  averaged over cities. November city means: Delhi 238.2, Lucknow 217.8,
  Gurugram 194.1, Amritsar 89.3, Jaipur 85.0, Chandigarh 76.4; 60.0-98.7% of
  November days are above the standard depending on city.
* Fair common window 2019-09-02..2020-07-01 (all six cities present):
  Delhi 304 PM2.5 days, mean 106.00, p95 287.05, 176 days > 60; Gurugram
  304 / 88.12 / 219.18 / 173; Amritsar 297 / 48.78 / 111.05 / 80;
  Chandigarh 289 / 41.13 / 102.66 / 56; Jaipur 304 / 46.06 / 77.41 / 55;
  Lucknow 304 / 92.21 / 207.88 / 187. Pooled (unweighted mean of city means)
  70.38 ug/m3.
* Exceedance over the full record: 4,572 of 7,923 PM2.5 city-days are strictly
  above 60 ug/m3; `>=` would give 4,574 because exactly two readings equal 60.
* Delhi yearly means: 117.34 (2015), 138.50 (2016), 125.09 (2017), 115.02
  (2018), 108.50 (2019), 80.32 (2020, 183 days only).

**Verification**
`results/stage4_validation.json` -> `all_passed: true` (23 checks):
Stage 3 still 48/48; Stage 2 tables still match the Stage 3 snapshot; the five
Stage 3 feature tables still match the checkpoint-start fingerprint; all four
CSVs match an independent recomputation (max abs diff 5.0e-4, i.e. rounding);
Delhi November mean x days equals the raw 172,669 detections; strict `>` is
proven; the FIRMS manifest covers every day in 439 chunks and reconciles
1,427,538 -> 1,246,402 rows; figures are real PNGs with recorded byte sizes.

**Issues found and fixed during the run**
1. First run wrote its metrics under `stage2_etl` because
   `etl_common.update_metrics` defaults to `stage="stage2_etl"`. Fixed by
   passing `stage="stage4_analysis"`; the misplaced key was removed with a
   one-off JSON edit and the run repeated. Measured numbers did not change.
   The re-run's byte-identical `.__previous-*` copies were deleted after
   comparing them (`cmp`).
2. First `verify_stage4.py` reported 21/22: the manifest check assumed every
   chunk spans 5 days, but the last chunk is clipped at the request end
   (2020-12-30..2020-12-31, 2 days). The check now allows a clipped final
   chunk and also reconciles manifest rows through Stage 2 and 3; 23/23 pass.
3. Data-quality finding, logged not fixed: extreme PM2.5 readings (six
   Gurugram values > 800 ug/m3, max 949.99; two Amritsar > 800) inflate some
   monthly means (Gurugram July 2017 mean 236.9 vs median 103.6). See
   `docs/LIMITATIONS.md`.

**Boundary**
Checkpoint 1 is complete. No lag correlation, regression, clustering,
prescriptive rule, forecasting dataset or model exists yet; Stage 5 training
is not started. Raw data and Stage 2/3 Parquet are unchanged. Checkpoint 2
requires explicit approval.

## Stage 4 - Checkpoint 2: correlations and lag analysis (2026-11-26)

Scope: per-city Pearson r between PM2.5 and total/upwind fire counts at fire
lead lags 0-5 with n, a secondary pooled within-city demeaned r, lag-curve
figures. No regression, clustering, prescriptive rule, forecasting dataset or
model was produced.

**Commands and exit codes**
```
python -B src/analysis.py --checkpoint correlation      -> 0
python -B scripts/verify_stage4_correlation.py          -> 0, 15/15 checks
```

**New or changed files**
* `src/analysis.py`: `--checkpoint correlation` with `pearson_stats`,
  `add_fire_lags` (asserts a contiguous daily grid, replays Stage 3 `_lag1..3`),
  `correlation_by_city`, `pooled_demeaned`, `comparison_summary`,
  `make_correlation_figures`. The descriptive checkpoint is unchanged.
* `scripts/verify_stage4_correlation.py` (new): independent date-join
  recomputation, negative control, pooled loop, input-preservation checks.
* Outputs: `results/correlation_by_city.csv` (72 rows),
  `correlation_pooled.csv` (12), `correlation_summary.csv` (6),
  `figures/stage4_lag_curves_by_city.png`,
  `figures/stage4_lag_curves_pooled.png`,
  `stage4_correlation.log`, `stage4_correlation_validation.{json,log}`;
  metrics section `stage4_analysis.stage4_correlation`.
* Docs: `DECISIONS.md` D36, `LIMITATIONS.md` Stage 4 correlations,
  `DATASET_METHODOLOGY.md` section 10, `DATA_DICTIONARY.md` section 12.

**Measured results**
* Lag 0 per-city r (n): Delhi 0.407 total / 0.386 upwind (2,007); Gurugram
  0.257 / 0.250 (1,525); Amritsar 0.321 / 0.256 (1,093); Chandigarh 0.382 /
  0.390 (289); Jaipur 0.133 / 0.206 (1,102); Lucknow 0.057 / 0.097 (1,907).
* Peaks over lags 0-5: Delhi total 0.420 at lag 4, upwind 0.386 at lag 0;
  Amritsar total 0.348 at lag 1, upwind 0.256 at lag 0; Jaipur total 0.167 at
  lag 3, upwind 0.270 at lag 3; Lucknow total 0.064, upwind 0.104.
* Pooled within-city demeaned r (n 7,923-7,918): total 0.254 -> 0.241, upwind
  0.267 -> 0.227 across lags 0-5.
* Honest comparison: upwind is NOT systematically stronger. Lag 0 mean r is
  0.260 (total) vs 0.264 (upwind), upwind higher in 3/6 cities; pooled upwind
  is higher only at lags 0-1 and lower at lags 2-5. Upwind is clearly higher
  in Jaipur and Lucknow; total is clearly higher in Delhi, Amritsar and
  Gurugram. The Delhi lag curve is nearly flat (0.39-0.42), more consistent
  with shared seasonality than a sharp transport lag.
* n at lag 0 equals PM2.5 days per city; each lag loses only the leading days
  of Delhi's record (Delhi 2,007 -> 2,002 from lag 0 to 5).

**Verification**
`results/stage4_correlation_validation.json` -> `all_passed: true` (15
checks). The verifier does not reuse the producer's row shifts: it joins
`fire_date + k days = pm25_date` and computes r with `numpy.corrcoef`. Worst
|dr| across the 72 cells 4.9e-7 and across the 12 pooled values 4.6e-7;
published lag-k r equals fires(t-k) and differs from fires(t+k) in three
control cells; stored `_lag1..3` replay has 0 mismatches; Stage 2/3 tables
unchanged since their snapshots; figures and metrics consistent.

**Issues found and fixed during the run**
1. The first log was filtered too broadly (`grep -v "Stage [0-9]"`), which
   removed the lag-replay line that mentions "Stage 3". The checkpoint was
   re-run with a filter on Spark's `[Stage` progress lines only, so the log
   now contains every script line; outputs were byte-identical.
2. Re-run backups and one identical validation backup were removed after
   `cmp` confirmed equality; metrics `previous_backup` fields pointing at the
   deleted copies were set to null.
3. Interpretation caveat recorded rather than hidden: fire and PM2.5 series
   are autocorrelated and seasonal, so Fisher-z p-values (72 cells,
   uncorrected) are optimistic, and no formal test of the difference between
   total and upwind r is performed.

**Boundary**
Checkpoint 2 is complete. No regression, clustering, prescriptive output,
forecasting dataset or Stage 5 model exists. Raw data and Stage 2/3 Parquet
are unchanged. Checkpoint 3 requires explicit approval.

## Stage 4 - Checkpoint 3: regression analysis (2026-11-27)

Scope: 21 OLS models - six cities x three specifications plus a pooled
five-city model x three - with PM2.5 on the target date as the outcome,
same-day weather and month effects, and a fire block (lag 0-3) added for the
total and upwind variants. Fit on target-date years 2015-2018, evaluate on
2019-2020. No clustering, prescriptive rule, forecasting dataset or Stage 5
model was produced.

**Commands and exit codes**
```
python -B src/regression.py                             -> 0
python -B scripts/verify_stage4_regression.py           -> 0, 25/25 checks
```

**New or changed files**
* `src/stage4_common.py`: `FIRE_METRICS` and `add_fire_lags(pdf, max_lag)`
  moved here so checkpoints 2 and 3 share one lag definition; the correlation
  checkpoint was re-run afterwards and its five outputs were byte-identical.
* `src/regression.py` (new): design construction (weather, circular wind,
  fire lags, month dummies, pooled city dummies), OLS via least squares,
  classical and HC1 standard errors, normal-approximation 95% CIs, VIF,
  residual diagnostics, two figures, metrics section
  `stage4_analysis.stage4_regression`.
* `scripts/verify_stage4_regression.py` (new): independent date-join lags,
  hand-built design, QR fit, auxiliary-regression VIF, published-coefficient
  test predictions, boundary and leakage checks.
* Outputs: `results/regression_models.csv` (21 rows),
  `regression_coefficients.csv` (443), `regression_comparison.csv` (7),
  `figures/stage4_regression_r2_by_spec.png`,
  `figures/stage4_regression_residuals.png`,
  `stage4_regression.log`, `stage4_regression_validation.{json,log}`,
  `stage4_checkpoint3_input_snapshot.json` (hashes of the checkpoint-2
  outputs taken before the run).
* Docs: `DECISIONS.md` D37-D38, `LIMITATIONS.md` Stage 4 regression,
  `DATASET_METHODOLOGY.md` section 11, `DATA_DICTIONARY.md` section 13.

**Measured results**
* Complete cases (fit / test): Delhi 2,004 (1,456/548); Gurugram 1,525
  (977/548); Amritsar 1,093 (553/540); Chandigarh 289 (0/289, in-sample
  only); Jaipur 1,102 (554/548); Lucknow 1,907 (1,359/548); pooled five
  cities 7,631 (4,899/2,732).
* Fit R2, weather / total / upwind: Delhi 0.641/0.688/0.697; Gurugram
  0.152/0.179/0.185; Amritsar 0.157/0.195/0.192; Jaipur 0.459/0.465/0.475;
  Lucknow 0.585/0.590/0.588; pooled 0.396/0.414/0.424; Chandigarh in-sample
  0.635/0.674/0.715.
* Held-out R2 and RMSE (ug/m3): Delhi 0.503/0.544/0.537 and
  54.97/52.62/53.03; Gurugram -0.336/-0.319/-0.357 and 71.03/70.58/71.59;
  Amritsar -0.336/-0.217/-0.276 and 31.79/30.35/31.07; Jaipur
  -0.330/-0.447/-0.391 and 22.31/23.27/22.82; Lucknow 0.225/0.192/0.212 and
  50.00/51.06/50.41; pooled 0.213/0.234/0.233 and 51.46/50.76/50.81.
* Fire-block delta R2 on the evaluation sample: positive in Delhi, Amritsar
  and pooled (+0.017 to +0.119), mixed in Gurugram (+0.017 total, -0.021
  upwind), negative in Jaipur and Lucknow. Upwind minus total R2: -0.007
  Delhi, -0.038 Gurugram, -0.059 Amritsar, +0.056 Jaipur, +0.020 Lucknow,
  -0.001 pooled; total wins 4 of 6 held-out scopes.
* Pooled same-day fire coefficients (HC1): total 0.0232 [0.0096, 0.0368],
  upwind 0.0361 [0.0203, 0.0519]; pooled upwind lag 1 is 0.0225 [0.0035,
  0.0415]. Other lags include zero. Max VIF 11.6-18.4, driven by temperature
  against the month dummies; fire-lag VIF 2.0-7.4.
* Held-out residuals: lag-1 autocorrelation 0.60-0.77, corr(|residual|,
  fitted) 0.44-0.63, mean residual negative in every model (-10.9 to -49.9
  ug/m3) because 2019-2020 is cleaner than the fit period.

**Verification**
`results/stage4_regression_validation.json` -> `all_passed: true` (25
checks). The verifier rebuilds every fire lag by date join (equal to the
Stage 3 `_lag1..3` columns, 0 mismatches), fits by QR, and reproduces all 443
coefficient rows and all 21 models' fit/test metrics, including test metrics
computed from the published coefficients; VIF is recomputed by auxiliary
regressions. Train years 2015-2018 and test years 2019-2020 are disjoint;
Chandigarh has zero training rows and is flagged in-sample. Stage 2/3 inputs
and the checkpoint-2 correlation outputs are unchanged.

**Issues found and fixed during the run**
1. The first pooled fit silently included an all-zero `city_Chandigarh`
   dummy, because the city dummy was built from every scope row while the
   fit sample had no Chandigarh rows. The first fix still included
   Chandigarh because "has training rows" was counted before filtering on
   PM2.5. Final rule: a city qualifies only if it has at least 200 training
   rows with PM2.5; the pooled model covers the five qualifying cities and
   Chandigarh stays an in-sample per-city model. Early intermediate outputs
   were kept as backups during development, then removed after the final
   logged run reproduced byte-identical files; metrics backup pointers were
   cleared.
2. The verifier demanded the full 2015-2018 train-year set for every city;
   Gurugram (AQI from 2016) and Amritsar/Jaipur (2017) correctly start later.
   The check now requires train years to be a subset of 2015-2018 and test
   years a subset of 2019-2020.
3. The verifier compared p-values at coefficient precision (8 dp) while the
   CSV stores 4 dp; p-values are now checked at their published precision.

**Boundary**
Checkpoint 3 is complete. No clustering, prescriptive analysis, forecasting
dataset or Stage 5 model exists. Raw data and Stage 2/3 Parquet are
unchanged; the checkpoint-2 outputs still match their pre-run hashes.
Checkpoint 4 requires explicit approval.

## Stage 4 - Checkpoint 4: city-month K-Means clustering (2026-11-27)

Scope: one row per city x calendar month (2015-01..2020-12), seven measured
features (PM2.5, log total fires, log upwind fires, temperature, RH, wind
speed, precipitation), MLlib StandardScaler + K-Means with seed 42, K chosen
from K=2..8 by silhouette with a 5% minimum-cluster rule, four sensitivity
variants, two figures plus two more. No prescriptive analysis, forecasting
dataset or Stage 5 model was produced.

**Commands and exit codes**
```
python -B src/clustering.py                    -> 0 (83.9 s, first logged run)
python -B src/clustering.py                    -> 0 (determinism re-run)
python -B scripts/verify_stage4_clustering.py  -> 1 (first draft: KeyError at
                                                  the scaler check, 13 checks
                                                  passed before the failure)
python -B scripts/verify_stage4_clustering.py  -> 1 (wrong std convention and
                                                  an itertuples attribute bug)
python -B scripts/verify_stage4_clustering.py  -> 0, 30/30 checks
python -B src/clustering.py                    -> 0 (112.2 s)
python -B scripts/verify_stage4_clustering.py  -> 0, 30/30 checks
python -B src/clustering.py                    -> 0 (99.0 s, composition
                                                  figure y-limit fixed)
python -B src/clustering.py                    -> 0 (89.0 s, determinism re-run)
python -B scripts/verify_stage4_clustering.py  -> 0, 30/30 checks (final)
```

**New or changed files**
* `src/clustering.py` (new): city-month aggregation, coverage split, log
  features, MLlib scaler + K-Means, K scan, label guard, profiles,
  composition, four sensitivity variants, anomaly refit, four figures,
  metrics section `stage4_analysis.stage4_clustering`.
* `scripts/verify_stage4_clustering.py` (new): rebuilds every aggregate with
  pyarrow + pandas, re-fits the full MLlib pipeline for every K and variant,
  recomputes silhouette/WSS in numpy, checks ARI and centre shifts, the
  metrics payload and the figure bytes. 30 checks.
* Outputs: `results/city_month_clusters.csv` (259), `cluster_k_selection.csv`
  (7), `cluster_scaler.csv` (7), `cluster_profiles.csv` (3),
  `cluster_by_city.csv` / `cluster_by_month.csv` / `cluster_by_year.csv` (3
  each), `cluster_sensitivity.csv` (5), `cluster_anomaly_profiles.csv` (3),
  `cluster_excluded_city_months.csv` (173); `figures/stage4_cluster_k_selection.png`,
  `stage4_cluster_profiles.png`, `stage4_cluster_scatter.png`,
  `stage4_cluster_composition.png`; `stage4_clustering.log` (final run),
  `stage4_clustering_rerun.log` (determinism re-run),
  `stage4_clustering_validation.{json,log}`,
  `stage4_clustering_determinism.json` (sha256 and byte size of all 14
  outputs after the first run of the final code),
  `stage4_checkpoint4_input_snapshot.json` (hashes of the 21 checkpoint 1-3
  files and the three earlier metrics sections, taken before any checkpoint-4
  code ran).
* Docs: `DECISIONS.md` D39-D40, `LIMITATIONS.md` Stage 4 city-month
  clustering, `DATASET_METHODOLOGY.md` section 12, `DATA_DICTIONARY.md`
  section 14.

**Measured results**
* Input 13,152 city-days, six cities, 2015-01-01..2020-12-31. 432 city-months:
  259 analysed (>= 20 PM2.5 days, range 21-31), 173 excluded (155
  `no_pm25_observations`, 18 `below_min_pm25_days`). Months per city: Delhi 66,
  Lucknow 62, Gurugram 49, Amritsar 37, Jaipur 36, Chandigarh 9.
* K scan: K=2 silhouette 0.3778 (WSS 1323.64), K=3 0.4958 (876.87), K=4
  0.4385 (738.06), K=5 0.4466 (650.21), K=6 0.4275 (567.18), K=7 0.4111
  (532.59), K=8 0.4113 (468.48) but its smallest cluster is 8 months (3.1%),
  so K=8 is infeasible under the 5% rule. K=3 chosen.
* Profiles (raw means): monsoon 64 months (24.71%) PM2.5 49.24, 6.23 fires/day,
  77.26% RH, 181.90 mm; pre-monsoon 87 (33.59%) 78.09, 198.07 fires/day,
  26.97 mm; winter 108 (41.70%) 135.36, 246.49 fires/day, 18.04 degC,
  107.23 upwind/day.
* Composition is seasonal: 56/57 Jul-Sep months in the monsoon cluster (the
  exception is Amritsar 2017-09), 84/97 Mar-Jun months pre-monsoon, and
  102/105 Jan-Feb + Oct-Dec months winter. All six cities and all six years
  appear in every cluster; Chandigarh contributes 1/3/5 months.
* Sensitivity (ARI vs primary, max matched centre shift): coverage_10_days
  0.9473 / 0.17 z (268 months, K=3, silhouette 0.4944); winsorize_p5_p95
  0.9706 / 0.10 z (0.5066); seasonal_anomaly 0.0023 / 1.95 z (scan-best K=2
  0.3494, K=3 refit 0.3474); exclude_chandigarh 0.9396 / 0.12 z (0.5034).
* Anomaly K=3 clusters: 113 months near the mean (all |z| <= 0.80), 42 cold,
  calm, humid, fire-heavy months (z temperature -1.27, wind -1.39, fires
  +0.75, PM2.5 -0.93), 104 hot, dry, polluted months (z PM2.5 +0.70,
  temperature +0.59, RH -0.49).
* Environment warnings in both logs: 83 and 109 `FutureWarning: PySpark does
  not yet fully support pandas >= 3.0.0` (known, harmless), `netlib-blas:
  JNI_OnLoad: dlopen(libopenblas.dll) failed` (known, harmless), one Spark
  `WARN SparkStringUtils: Truncated the string representation of a plan`.

**Verification**
`results/stage4_clustering_validation.json` -> `all_passed: true` (30 checks).
Stage 2 tables, the five Stage 3 feature tables and all 21 checkpoint 1-3
output files are unchanged, and the three earlier metrics sections are
byte-equal to their snapshot. The verifier reproduces the 432/259/173
inventory and the 155/18 split, every monthly aggregate, the observed-days
PM2.5 means, the scaler and every z-score, the whole K=2..8 scan (WSS,
silhouette, sizes, feasibility, chosen K), two seed-42 refits with identical
centres and labels, the published assignments, nearest-centre membership,
numpy silhouette 0.495761 and WSS 876.8692, profiles, labels and the
signature guard, composition, all four variants (scan, silhouette, ARI,
centre shift), the anomaly profiles, the metrics payload, the 10 row counts
and the 4 figure bytes. A further producer run on the final code reproduced
all 14 output files byte-for-byte
(`stage4_clustering_determinism.json`).

**Issues found and fixed during the run**
1. `python -B src/clustering.py` failed with `ModuleNotFoundError: src` when
   run as a script; a `__package__` bootstrap now adds the project root.
2. `scaler_model.mean` and `model.summary.trainingCost` raised
   `AssertionError` after `spark.stop()`; the scaler mean/std and the final
   WSS are now captured while the context is live, and the published z-scores
   are proven equal to the vectors K-Means saw (max diff <= 1e-9).
3. A leftover placeholder `sensitivity()` helper with `if False` code and a
   stub call was removed before the first real run.
4. The K-selection annotation overlapped the silhouette peak; it moved below
   the star with a thin leader line.
5. The composition figure's auto y-limit landed exactly on 25, so the tallest
   month bars were flush with the frame; both panels now add 8% headroom.
6. The verifier's first draft read `log_fires_*` from the published CSV (the
   CSV stores raw fire means), used the population std (MLlib
   StandardScaler divides by the sample std, n-1) and called
   `row.__dict__` on a pandas `itertuples` result; all three are fixed and the
   checks now pass.
7. Backups: development intermediates were removed after sha256 confirmed
   byte-identical copies were already kept. What remains is the single
   previous-output set referenced by the metrics `previous_backup` fields
   (written by the last re-run), plus
   `results/stage4_validation.json.__previous-20261126-234937` (leftover from
   the previous session, identical to the current checkpoint-1 validation
   file). No earlier Stage 4 or Stage 2/3 file was deleted or overwritten.

**Boundary**
Checkpoint 4 is complete. No prescriptive analysis, forecasting dataset or
Stage 5 model exists. Raw data and Stage 2/3 Parquet are unchanged; every
checkpoint 1-3 output still matches its pre-run hash. Checkpoint 5 requires
explicit approval.

## Stage 4 - Checkpoint 5: prescriptive analysis (2026-11-27)

**Scope.** Turn the descriptive, correlation and regression evidence into
rule-based priority statements for the six investigation questions in the
approval message. This is a rule book, not an effect study: every threshold is
a percentile of the observed analysed sample, every score is a published
formula, and no intervention effect is estimated. It reads the Stage 3 city-day
feature Parquet read-only through `stage4_common.daily_pandas` and writes no
Parquet.

**Commands and exit codes**

| command | exit | notes |
| --- | --- | --- |
| `python -B src/prescriptive.py` | 0 | final canonical run, 22.3 s (metrics log line reports 22.3s) |
| `python -B scripts/verify_stage4_prescriptive.py` | 0 | independent recomputation, `39/39 checks passed`, writes `results/stage4_prescriptive_validation.json` |
| `python -B src/prescriptive.py` (second pass) | 0 | byte-identical outputs (`results/stage4_prescriptive_determinism.json`, `all_identical: true`) |

Earlier development runs of the producer also exited 0 (24.8 s, 29.2 s) before
the scoring and rank fixes described below; the verifier exited 1 twice
(tolerance, then duplicate-column crash) before reaching 39/39.

**New and changed files**

- `src/prescriptive.py` - producer (new).
- `scripts/verify_stage4_prescriptive.py` - verifier (new, imports only
  `src.config` and `src.join_features`).
- Results: `prescriptive_city_priority.csv` (6 rows),
  `prescriptive_month_priority.csv` (259), `prescriptive_high_risk_periods.csv`
  (16), `prescriptive_recommendations.csv` (36), `prescriptive_summary.json`
  (57,007 bytes), `stage4_prescriptive_validation.json`,
  `stage4_prescriptive_determinism.json`,
  `stage4_checkpoint5_input_snapshot.json` (48 files, 4 sections).
- Figures: `stage4_prescriptive_city_priority.png` (1783x624),
  `stage4_prescriptive_month_risk.png` (1633x595),
  `stage4_prescriptive_fire_pm.png` (1783x776),
  `stage4_prescriptive_heatmap.png` (1914x653).
- Logs: `stage4_prescriptive.log`, `stage4_prescriptive_validation.log`.
- Metrics: new `stage4_analysis.stage4_prescriptive` section; earlier sections
  untouched.

**Measured results (from the final run; all figures below come from the saved
CSVs and JSON)**

- Sample: 432 city-months, 259 analysed (all six cities), 173 excluded (155
  with no PM2.5 day, 18 below the 20-day minimum). The analysed set is
  identical to `city_month_clusters.csv`, so Chandigarh's 9 months are
  included.
- Data-derived P75 thresholds: PM2.5 124.42 ug/m3, total fires 126.96/day,
  upwind fires 33.89/day (65 months each). Score anchors are the P5/P95 of
  each indicator; `combined_score = (pm25_score + fire_total_score)/2`
  (published as a fixed 50/50 rule, D41).
- Classes: none 145, fire_only 49, pollution_only 39, combined_both 21,
  combined_total 3, combined_upwind 2.
- City ranking: 1 Delhi 80.78, 2 Gurugram 80.51, 3 Amritsar 59.12, 4 Lucknow
  58.77, 5 Chandigarh 46.60, 6 Jaipur 8.45.
- Highest-priority months: Delhi 2016-11 (PM2.5 306.02, fires
  1287.07/day, upwind 936.87/day), Delhi 2017-11 (249.79), Delhi 2015-11
  (227.71), Gurugram 2017-11 (214.26), Gurugram 2016-11 (213.74).
- Periods: 16 runs covering 60 of the 65 high months. Longest/highest: Delhi
  2016-10..2017-02 (mean PM2.5 215.78, 151 days), Lucknow 2015-11..2016-02
  (213.59, 121 days), Gurugram 2016-11..2017-02 (205.89, 117 days). Two
  low-fire high-PM periods (Delhi 2015-01..02 at 49.47 fires/day; Lucknow
  2019-11..2020-01 at 55.51) are the clearest evidence against a pure fire
  story.
- Co-occurrence of high PM2.5 and high fires: 36.9% (Wilson 26.2-49.1) vs
  21.1% (16.0-27.4) in the rest; with upwind fires 35.4% (24.9-47.5) vs 21.6%
  (16.4-28.0). Modest, not dominant.
- Weather context: coldest quarter 52.3% high-PM months (mean 130.9 ug/m3),
  driest quarter 52.3% (142.8), wettest 4.7% (52.7), lowest-RH 7.7% (78.4).
- Years: mean PM2.5 108.24 (2015) falling monotonically to 55.06 (2020);
  high-fire months per year 7, 11, 21, 15, 9, 2 - strongly tied to how many
  months each year has in the analysed sample (21, 31, 52, 56, 63, 36).
- Peak window: January, February, October, November, December.
- Recommendations: R1 exceed-share priority 3 cities, R2 fire activity 4,
  R3 lead city 1, R4 every high-priority period 16, R5 upwind signal inside
  periods 9, R6 monitoring readiness 3; 36 rows total.

**Verification.** `scripts/verify_stage4_prescriptive.py` rebuilds the month
table from the partitioned Parquet with the pyarrow dataset API and recomputes
thresholds, flags, scores, ranks, classes, city aggregates, periods, Wilson
intervals, weather quarters, year summary, rank stability, all five
sensitivity variants and all 36 recommendations from the published evidence
rows. It does not import `src.prescriptive`. It also re-checks that Stage 2/3
and checkpoint 1-4 outputs match
`stage4_checkpoint5_input_snapshot.json`, that the banned-phrase scan is
clean, and that the metrics payload equals the summary file. Result:
`39/39 checks passed`, `all_passed: true`. A second producer run reproduced
all nine artifacts byte-for-byte.

**Issues found and fixed**

1. Rank percentiles over six cities produced exact ties (Delhi, Gurugram,
   Amritsar all at 75.0), which would have hidden the ordering; replaced with
   a continuous P5-P95 (months) / min-max (cities) rescale, documented in D41.
2. `frame.loc[label_list, col] = range(...)` assigns in the frame's existing
   row order, not the sorted order, so `priority_rank` and `combined_rank`
   were silently wrong on the first run; fixed by sorting first and assigning
   `range(1, n+1)` in the sorted frame, then re-ran and confirmed monotone.
3. The summary initially embedded its own `previous_backup` stamps and runtime,
   so a re-run could never be byte-identical; the manifest is now sanitised
   and runtime lives only in the metrics payload.
4. Symlog axes drew negative decades on the fire/PM2.5 scatter and the legend
   covered points; the x-axis is limited to 0, `linscale=0.5`, and the legend
   sits outside the panels. The monthly fire panel uses a log scale (all
   medians are positive).
5. The verifier's first copy compared weather means at 2e-5, stricter than
   the 4-decimal publication precision (max diff 4.6e-5, i.e. rounding);
   tolerance set to 6e-5 with the reason recorded in the check. Renaming the
   flag columns produced duplicates, and the P90/10-day sensitivity checks
   initially reused the primary P75 flags; both fixed.
6. Cross-checkpoint defect noticed while inspecting correlation outputs:
   `results/correlation_by_city.csv` column `p_approx_fisher_z` omits the
   1/sqrt(n-3) term (e.g. Amritsar r=0.3205, n=1093 gives 0.7397 rather than
   about 0.987). The confidence intervals are correct and exclude zero, and no
   checkpoint 3-5 conclusion uses that column. The file is left unchanged (it
   is hash-pinned) and the defect is recorded in `docs/LIMITATIONS.md`.
7. Backup hygiene: 45 development `results/*.__previous-*` copies from
   prescriptive runs were deleted after confirming the metrics entry does not
   reference them; the single previous-output set referenced by
   `previous_backup` fields and all earlier checkpoint backups remain.

**Boundary**
Checkpoint 5 is complete. Outputs describe associations and priority ranks;
they do not estimate intervention effects or causal impact. No forecasting
dataset, Stage 5 model, dashboard or benchmark exists. Raw data and Stage 2/3
Parquet are unchanged; checkpoints 1-4 still match
`stage4_checkpoint5_input_snapshot.json`. Checkpoint 6 (next-day forecasting
datasets, Scenarios A and B) requires explicit approval.

## Stage 4 - Checkpoint 6: next-day forecasting dataset preparation (2026-11-27)

**Scope.** Build leakage-free next-day PM2.5 datasets for all six cities from
the Stage 3 feature and fire rollup Parquet read-only. The target is PM2.5 on
day t+1 from the raw AQI table; predictors are stamped no later than day t.
Both D34 issue-time scenarios are materialised (operational vs
after-publication), Scenario B is produced in all-types and provisional
type0 fire variants, and a persistence baseline is stored. No model is
trained, no scaler or imputer is fitted, and no Parquet outside
`data/processed/forecasting/` is written.

**Commands and exit codes**

| command | exit | notes |
| --- | --- | --- |
| `python -B src/forecasting.py` | 0 | final canonical run, 6.9 s logged (the second pass, 5.6 s, is the runtime stored in metrics); six tables, five reports, snapshot and metrics section |
| `python -B scripts/verify_stage4_forecasting.py` | 0 | independent recomputation, `213/213 checks passed`; record byte-identical across two runs |
| `python -B src/forecasting.py` (second pass) | 0 | byte-identical reports, table contents and Parquet files (`stage4_forecasting_determinism.json`, `all_identical: true`) |
| `python -B scripts/verify_stage2.py` | 0 | earlier checkpoint intact |
| `python -B scripts/verify_stage3.py` | 0 | 48/48 |
| `python -B scripts/verify_stage4.py` | 0 | 23/23 |
| `python -B scripts/verify_stage4_correlation.py` | 0 | 15/15 |
| `python -B scripts/verify_stage4_regression.py` | 0 | 25/25 |
| `python -B scripts/verify_stage4_clustering.py` | 1 | 29/30; only the "no later Stage 4 metrics section" guard fails (expected, see issues) |
| `python -B scripts/verify_stage4_prescriptive.py` | 1 | 38/39; same guard only |

Development runs of the producer exited 0 throughout; the verifier needed
several fixes (listed below) before reaching 213/213.

**New and changed files**

- `src/forecasting.py` - producer (new).
- `scripts/verify_stage4_forecasting.py` - verifier (new, imports only
  `src.config` and `src.join_features`).
- Datasets: `data/processed/forecasting/scenario_a_operational` (7,819 rows,
  31 columns, 1,075,230 bytes), `scenario_a_after_publication` (7,857, 34,
  1,207,321), `scenario_b_operational` (7,819, 42, 1,376,521),
  `scenario_b_after_publication` (7,857, 45, 1,510,347),
  `scenario_b_operational_type0` (7,819, 42, 1,369,856),
  `scenario_b_after_publication_type0` (7,857, 45, 1,503,302); six hive
  partitions each.
- Reports: `feature_dictionary.csv` (239 rows, 37,405 bytes),
  `forecasting_missingness.csv` (185 rows, 13,392 bytes),
  `forecasting_data_quality.json` (15,113 bytes),
  `forecasting_summary.json` (23,865 bytes).
- Records: `stage4_forecasting_input_snapshot.json` (raw, Stage 2/3 and 44
  earlier result files), `forecasting_content_hashes.json`,
  `stage4_forecasting_validation.json`, `stage4_forecasting_determinism.json`.
- Logs: `stage4_forecasting.log`, `stage4_forecasting_validation.log`.
- Metrics: new `stage4_analysis.stage4_forecasting` section; earlier sections
  untouched.

**Measured results (from the final run; all numbers from the saved files)**

- Input 13,152 city-days. Targets exist for 7,922; 5,230 rows have no next-day
  target. Final samples: 7,819 operational (5,230 no target, 103 no
  PM2.5(t-1)) and 7,857 after publication (5,230 / 65). The 6 prediction days
  at 2020-12-31 sit inside the no-target count.
- Rows per city, operational (after publication): Delhi 2,003 (2,005),
  Lucknow 1,895 (1,900), Gurugram 1,477 (1,494), Jaipur 1,095 (1,098),
  Amritsar 1,065 (1,074), Chandigarh 284 (286). Splits: 4,808/3,011
  operational, 4,842/3,015 after publication. Chandigarh is test-only
  (0 train rows) because its PM2.5 record starts in 2019.
- Prediction days 2015-01-02..2020-06-30 (operational) and
  2015-01-01..2020-06-30 (after publication); targets to 2020-07-01. Target
  range 2.85..949.99 ug/m3, no zeros.
- Persistence baseline (PM2.5(t-1) operational, PM2.5(t) after publication):
  operational MAE 31.8074 / RMSE 59.9895 / bias 0.1593 (train 36.9223 /
  70.0219 / -0.0975; test 23.64 / 38.9356 / 0.5694); after publication
  24.522 / 50.531 / 0.0006 (train 29.0574 / 60.1564 / -0.1616; test 17.2381 /
  29.0233 / 0.2611). A and B share these because the target is shared.
- Cross-table: A and B keys identical within each issue time; all_types and
  type0 keys identical; `common_row` identical across all six tables (7,795).
  24 rows are operational-only, 62 after-publication-only (days whose
  PM2.5(t) exists while PM2.5(t-1) does not).
- Missingness (after publication): pm10_lag_1 35.3%, pm10_ugm3 35.0% (PM10
  absent for Lucknow), pm25_rolling_mean_14 8.5%, pm25_rolling_mean_7 4.7%,
  pm25_lag_7 2.2%; fire features at most 0.18% null. Operational values are
  slightly lower (pm10_lag_1 35.0%, rolls 7.9% and 4.0%).
- Fire variant: type0 has 2,536,625 within-300-km detections and 920,866
  upwind (2015-2020) versus 2,570,821 / 930,089 for all types; the filter is
  provisional and the tables say so in the dictionary.

**Verification.** `scripts/verify_stage4_forecasting.py` rebuilds all six
tables from the processed AQI, hourly weather and both fire rollups using
date-dictionary lookups and explicit rolling loops, without importing the
producer. It checks raw/Stage 2/Stage 3 hashes and 44 earlier result files;
partitions, schema and date32 types; eligible row sets and per-city counts;
target alignment and value; all predictor values (1e-9, weather 1e-6); wind
sin/cos; split boundaries and per-city train-before-test; persistence values
and statistics; common_row; missingness; absence of day-t pollutants in
operational tables; dictionary offsets <= 0 and no learned transformations;
cross-table row identities; summary inventories, content hashes, metrics and
output files. Result: 213/213, `all_passed: true`. Two producer runs
reproduced every report and every Parquet file byte-for-byte. Checkpoints 1-5
still match `stage4_checkpoint4_input_snapshot.json` (21 files, 3 sections)
and `stage4_checkpoint5_input_snapshot.json` (48 files, 4 sections) with zero
mismatches.

**Issues found and fixed**

1. `month` appeared in both the key list and the predictor list, producing a
   duplicated column order; the order list is now de-duplicated.
2. pandas 3.1 deprecated `Series.dt.dayofyear`, which warned on every column;
   replaced with `dt.day_of_year`.
3. `itertuples` rows have no `__dict__`, so the missingness tally crashed;
   rebuilt by zipping the column and null-count Series.
4. The first cross-table metric `operational_minus_after_publication_rows`
   reported -38 and suggested a sign error; replaced with
   `rows_only_in_operational` (24), `rows_only_in_after_publication` (62) and
   `rows_in_both` (7,795), which are directly interpretable.
5. Development `.__previous-*` directories and dot-files were being pulled
   into the input snapshot, so a later cleanup made the snapshot reference
   missing files; `prior_results` now excludes names starting with `.` and
   any `.__previous-` sibling.
6. The verifier's left merge let pandas rename the Series `.to_numpy`
   attribute via suffixes (5,333 false mismatches); switched to an inner
   merge with `validate="one_to_one"`, a length guard, and column lookup by
   merged name.
7. `np.array_equal` fails on float Series containing NaN (after-publication
   tables have null rolling means); float comparisons now use
   `np.allclose(..., atol=0, rtol=0, equal_nan=True)`.
8. The verifier's train/test date guard evaluated `.max() < .min()` on a
   missing side as NaN, which is falsy in a way that hid the problem; it now
   requires both sides present before comparing.
9. Extending Scenario B to the provisional type0 variant required the fire
   rollup to be loaded per variant, `fire_variant` to be stamped as a key and
   documented column, and the feature dictionary to describe type0 fire
   columns with the filter wording; row-set identity checks were added for
   all-types vs type0.
10. Re-running the earlier verifiers tripped their "no later Stage 4 metrics
    section" guards (clustering 29/30, prescriptive 38/39) because
    `stage4_forecasting` now exists. These are pre-existing assertions, not
    regressions; every other check passes. The clustering record was restored
    from its pinned checkpoint-4 copy; the prescriptive record had no pinned
    copy (an earlier rerun had overwritten it) and now holds the 38/39 run.
11. Determinism scripting first used Git Bash `/tmp`, which Windows Python
    cannot see; the comparison uses project-relative temporary paths.

**Boundary**
Checkpoint 6 is complete. The outputs are datasets and a persistence
baseline; no RF/GB/linear model is trained, no hyperparameter is tuned, no
forecast skill or accuracy is claimed, and no dashboard or benchmark exists.
Raw data and Stage 2/3 Parquet are unchanged; checkpoints 1-5 are byte-
identical to their snapshots. Stage 5 forecasting model training requires
explicit approval.

## Stage 5 - forecasting model training and evaluation (2026-11-27)

**Scope.** Train, evaluate and compare next-day PM2.5 models on the six
Checkpoint 6 datasets with PySpark MLlib only: persistence (the published
column), Linear Regression, Random Forest and Gradient-Boosted Trees. The
primary experiment is operational (no day-t pollutants; persistence =
PM2.5(t-1)); after publication is a separate conditional experiment and its
numbers are never mixed with operational ones. Train = target year <= 2018,
test = 2019-2020, chronological. Preprocessing (median imputation, missing
indicators, z-scores) is fit on training rows only. All six cities stay in
the data; Chandigarh has no training rows and is reported as a test-only
limitation, never as a trained city model.

**Commands and exit codes**

| command | exit | notes |
| --- | --- | --- |
| `python -B src/stage5_models.py` | 0 | final canonical run, 245.1 s; 18 fits, 6 prediction files, 7 summary tables, 15 figures, summary and metrics section |
| `python -B src/stage5_models.py` (second pass) | 0 | 28 result files byte-identical (`stage5_forecasting_determinism.json`, `identical: true`); `evaluation_summary.json` excluded because it records wall-clock fit times |
| `python -B scripts/verify_stage5_forecasting.py` | 0 | independent recomputation, `128/128 checks passed` |
| `python -B scripts/verify_stage2.py` | 0 | 10/10 |
| `python -B scripts/verify_stage3.py` | 0 | 48/48 |
| `python -B scripts/verify_stage4.py` | 0 | 23/23 |
| `python -B scripts/verify_stage4_correlation.py` | 0 | 15/15 |
| `python -B scripts/verify_stage4_regression.py` | 0 | 25/25 |
| `python -B scripts/verify_stage4_clustering.py` | 1 | 28/30; future-section guard plus "checkpoint 1-3 records unchanged" hash guard (records rewritten in sequence); pinned 30/30 record restored |
| `python -B scripts/verify_stage4_prescriptive.py` | 1 | 37/39; future-section guard plus "checkpoint 1-4 records unchanged" hash guard; preserved 38/39 record restored (no 39/39 copy exists) |
| `python -B scripts/verify_stage4_forecasting.py` | 1 | 212/213; only its 44-file "records unchanged" guard (records rewritten in sequence); preserved 213/213 record restored |
| `python -B scripts/verify_stage5_forecasting.py` (after restore) | 0 | 128/128 re-confirmed |

No raw data, Stage 2/3 Parquet or Stage 4 output was rewritten; the only
files added under `results/` and `models/` are Stage 5 outputs and records.

**New and changed files**

- `src/stage5_models.py` - producer (new).
- `scripts/verify_stage5_forecasting.py` - verifier (new; pandas/numpy only,
  imports no producer code).
- `models/forecasting/<table>/<model>/` - 18 Spark MLlib artifacts
  (6 tables x 3 models), 192 files, 13,332,486 bytes; each reload-probed
  through `LinearRegressionModel` / `RandomForestRegressionModel` /
  `GBTRegressionModel`.
- `results/forecasting/predictions_<table>.csv` - six files, 614-618 KB each
  (7,819 rows operational, 7,857 after publication), with train/test split
  labels and the persistence column.
- `results/forecasting/`: `model_comparison.csv` (72 rows, 12,234 bytes),
  `per_city_metrics.csv` (144, 22,708), `metrics_by_pm25_band.csv` (144,
  12,159), `feature_importance.csv` (496, 43,463), `linear_coefficients.csv`
  (248, 27,939), `fire_scenario_by_city.csv` (36, 3,280),
  `issue_time_by_city.csv` (54, 3,820), `evaluation_summary.json` (273,228),
  `stage5_models.log` (297,894).
- `results/figures/`: 15 PNGs - actual-vs-predicted and residuals for each
  table (12), model comparison, fire-effect operational and after
  publication.
- Records: `stage5_forecasting_input_snapshot.json` (455,237 bytes; raw,
  Stage 2/3/forecasting inventories, 47 earlier result files),
  `stage5_forecasting_determinism.json`, `stage5_forecasting_validation.json`
  and `.log`, `stage5_earlier_verifiers.json`; metrics section
  `stage5_models.stage5_forecasting` added, earlier sections untouched.

**Measured results (final run; all numbers from the saved files)**

- Splits: operational 4,808 train / 3,011 test; after publication 4,842 /
  3,015; common test rows 3,009. Per-city operational train/test: Delhi
  1,455/548, Gurugram 929/548, Amritsar 530/535, Chandigarh 0/284, Jaipur
  547/548, Lucknow 1,347/548.
- Feature counts after preprocessing: A operational 27 (20 predictors + 7
  indicators), A after publication 33, B operational 43, B after publication
  51, B type0 the same as B. Seven to seventeen indicators per table, all
  from training nulls; `test_only_missing` = 0.
- Operational test results (MAE / RMSE / R2, n = 3,011): persistence 23.6400
  / 38.9356 / 0.5282; LR 21.5523 / 33.0745 / 0.6595 (best, -8.8% MAE);
  RF 22.5836 / 33.1820 / 0.6573; GBT 22.0942 / 33.1651 / 0.6577. Scenario B
  (fires): LR 21.7325 / 33.6940 / 0.6467, RF 23.1467 / 33.4843 / 0.6510,
  GBT 22.3733 / 33.2406 / 0.6561; type0 within 0.002-0.115 MAE of B.
- After-publication test results (n = 3,015): persistence 17.2381 / 29.0233 /
  0.7376; A LR 17.1187 / 26.9363 / 0.7740, RF 18.6220 / 27.4993 / 0.7645,
  GBT 17.5914 / 27.6937 / 0.7611; B LR 17.2703 / 27.2563 / 0.7686,
  RF 19.5542 / 28.7194 / 0.7431, GBT 17.7523 / 27.6936 / 0.7611. Trees are
  worse than persistence on MAE in every after-publication table
  (`tree_beats_persistence: false`), despite lower RMSE and higher R2.
- Training diagnostics (operational A): LR 32.7955 / 58.4906 / 0.5459;
  RF 26.2937 / 46.1576 / 0.7172; GBT 28.7450 / 48.2463 / 0.6911. Training R2
  is higher than test R2 for every model; no success claim rests on it.
- Level shift: train target mean 110.50 vs test 70.59. Every model
  overpredicts (LR +4.43, GBT +5.83, RF +8.90 operational A; persistence
  +0.57). The test block 2019-01-01..2020-07-01 includes the COVID-19
  downturn.
- Per-city test MAE, operational A (persistence / LR / RF / GBT): Delhi
  35.56 / 29.76 / 30.08 / 28.37; Gurugram 30.01 / 25.78 / 27.94 / 28.37;
  Amritsar 17.66 / 16.57 / 17.82 / 17.08; Lucknow 28.82 / 24.32 / 24.80 /
  24.02; Jaipur 11.57 / 14.64 / 13.14 / 13.78; Chandigarh 12.92 / 14.94 /
  20.71 / 19.65. Models help Delhi, Gurugram, Amritsar and Lucknow;
  persistence wins Jaipur and Chandigarh. Chandigarh's model bias is +8.61 to +14.84
  from a pooled model with no Chandigarh training rows.
- PM2.5 bands (operational A): persistence wins 0-30 (11.69 vs 15.01 best
  model) and >250 (90.97 vs 94.98 GBT on 58 rows); models win 60-90, 90-120
  and 120-250; only GBT edges 30-60 (14.11 vs 14.70).
- Fire block (B vs A, 3,009 common test rows) raises MAE for every model:
  operational LR +0.1808, GBT +0.2794, RF +0.5623; after publication +0.1461,
  +0.1700, +0.9242. Per city it helps Delhi and Gurugram (GBT -0.98/-0.75)
  and hurts Amritsar (+0.79 to +1.95) and Chandigarh (+1.38 to +3.04).
- Upwind vs total fires: RF/GBT importance is higher for total than upwind
  (operational 0.109/0.087 vs 0.033/0.055); LR fire coefficients have mixed
  signs (fires_upwind +23.12 sd, fires_total -12.20, frp_total +13.02,
  frp_upwind -15.42) under collinearity. Upwind is not assumed better and
  nothing is read causally.
- Linear coefficients (operational A, standardized): pm25_lag_1 29.87 (0.344
  ug/m3 per ug/m3), rolling mean 7 16.46, month_sin -12.00,
  wind_speed -5.73, RH -4.67, temperature -3.97, no2_lag_1 2.80.
- Issue time: on 548 common test rows per city, after-publication MAE is
  4.47 (LR), 3.99 (RF), 4.59 (GBT) lower in scenario A and 4.54/3.73/4.85
  lower in B, which measures the value of PM2.5(t), not forecast skill.
- Fit times per table: LR 0.31-2.51 s, RF 4.91-7.08 s, GBT 20.86-23.21 s.

**Verification.** `scripts/verify_stage5_forecasting.py` imports no
project code (pandas/numpy/pyarrow only) and reads the Parquet/CSV/summary
files directly; it re-derives
the target and persistence from Stage 3 and recomputes every metric from the
stored predictions. 128/128 checks: target_date = prediction_date + 1; split
rule; per-city counts; predictor sets per table; indicators equal
train-null columns; train-only medians/means/stds and a proof full-data
medians differ; operational tables have no day-t pollutant columns; all
metric values; per-city and Chandigarh status; bands; fire and issue-time
deltas; identical common keys (3,009); verdicts; importances sum to 1 with
permuted ranks; per-unit coefficients = standardized / scaler std; 18
artifacts hashed and reloaded; 15 real PNGs; input snapshot includes raw,
Stage 2/3 and forecasting tables; checkpoint-6 (44 files) and checkpoint-5
(48 files) snapshots unchanged; four Stage 4 metric subsections intact;
metrics.json holds four top-level sections; determinism over 28 files.
Earlier verifiers: Stage 2 10/10, Stage 3 48/48, descriptive 23/23,
correlation 15/15, regression 25/25 all exit 0; clustering 28/30,
prescriptive 37/39 and Stage 4 forecasting 212/213 fail only their
cross-checkpoint guards: a future-section assertion (the Stage 5 metrics
section now exists) and the "earlier records unchanged" hash guards, which
trip because each verifier writes fresh records earlier in the same
sequence. No data, feature, model or metric check failed. Records were
restored byte-for-byte from `results/__pre_stage5_verifier_backup` (equal to
the Stage 5 input snapshot): clustering 30/30, prescriptive 38/39,
Stage 4 forecasting 213/213; the Stage 5 verifier then re-passed 128/128. No
historical record was edited.

**Issues found and fixed**

1. `model.coefficients.to_array()` does not exist; corrected to `toArray()`.
2. Writing the summary hit `TypeError: Object of type int64 is not JSON
   serializable`; added a recursive `json_ready()` sanitizer for the JSON
   payload only.
3. Reloading an LR artifact through the estimator class raised
   `NoSuchMethodException` on Spark 4.3.0; the probe now loads through
   `LinearRegressionModel`, the docstring was corrected, and all 18
   artifacts reload.
4. Figure legends collided with the titles; legends moved below the axes and
   the layout reserved space for them.
5. Two producer runs differed by ~1e-13 in LR predictions (multi-threaded
   BLAS reduction order). Predictions are now rounded to 0.0001 ug/m3 before
   scoring and storage, which makes all 28 result files byte-identical; the
   quality is far below sensor precision and is documented in the summary.
6. An attempt to drop intermediate `target`/`persistence` columns raised
   `KeyError`; the code drops only `_row_id`, since the intermediate frame
   is discarded when predictions are built.
7. Verifier defects fixed before 128/128: city sets compared after sorting
   instead of as sets (false mismatch); `issue_variant` read from the
   predictions CSV where it does not exist (it is a dataset column); two
   vacuous checks replaced with real common-key and issue-time checks; an
   unused import removed.
8. Re-running prior verifiers tripped their "no later metrics section"
   guards: clustering 28/30, prescriptive 37/39 (two guards: the Stage 4
   forecasting and Stage 5 sections) and Stage 4 forecasting 212/213. These
   are expected cross-checkpoint assertions, not regressions; every
   substantive check passes. Approved records were restored from their input
   snapshots.
9. Superseded artifact copies (`models/forecasting/*/*.__previous-*`) and
   verifier backups under `results/` could not be deleted because the
   environment's irreversible-deletion classifier blocked the commands. They
   remain on disk, are excluded from all snapshots and verifier inventories,
   and do not affect any reported number.

**Boundary**

Stage 5 is complete. Operational and after-publication results are separate;
Chandigarh is a documented test-only case; no tuning, no per-city model and no
dashboard or causal claim exists. The Spark-vs-pandas benchmark is Stage 6 and
is not part of the Stage 5 model results. Raw data, Stage 2/3 Parquet and
Stage 4 outputs were unchanged by Stage 5.

## Stage 6 - Spark vs pandas performance benchmark (2026-11-27)

**Approval and scope.** Explicit Stage 6 approval was given after Stage 5
closed. The work was limited to measurement: inspect real inputs, build a
reproducible benchmark, verify it independently, document it and stop before
Stage 7. Raw data, Stage 2/3 Parquet, forecasting datasets, model artifacts
and previous results were not modified.

**Implementation.** `src/benchmark.py` (producer) and two independent scripts
were added:

- `src/benchmark.py`: five real datasets, seven experiment families (read,
  aggregate, filter, join, scaling, CSV-vs-Parquet, partitioning), a
  cold + warm-up + 3 timed protocol, 18 pandas/Spark checkpoint pairs,
  environment/config/summary capture, five figures, safe writers and a
  3,140-file SHA-256 guard.
- `scripts/verify_stage6_benchmark.py`: no imports from `src`; recomputes the
  checkpoints and every scalar from Parquet, validates timing aggregation,
  file-size arithmetic, environment and summary claims, and the unchanged
  earlier artifacts.
- `scripts/compare_stage6_runs.py`: compares two full runs on everything that
  must be stable and records timing drift separately.

During implementation, three defects were found and fixed: the Spark
weather-city-day checkpoint was ordered by date only (cities interleaved, so
the positional equivalence check failed; it now sorts City then date), the
Windows `GetProcessMemoryInfo` call truncated the 64-bit process handle, so
pandas working-set memory was missing (explicit `HANDLE`/`argtypes` fixed it),
and re-running the comparator failed because a fixed `.__previous` backup name
already existed (it now uses a timestamped backup).

**Commands and results.**

```
python -m src.benchmark                       # run A: 382.8 s, exit 0
python scripts/verify_stage6_benchmark.py     # 189/189, exit 0
python -m src.benchmark                       # run B: 273.0 s, exit 0
python scripts/verify_stage6_benchmark.py     # 189/189, exit 0
python scripts/compare_stage6_runs.py results/benchmark/determinism/run_2026-11-27_231225
                                              # 17/17, exit 0
```

The first full attempt was stopped by the producer's equivalence gate on the
weather ordering issue and was not used for reported numbers. Final run B is
the one in `results/benchmark.csv`.

**Measured headline (run B).** pandas is faster for every measured job on this
laptop. Reads (median s, pandas vs Spark): fires 0.567 vs 1.904, weather 0.133
vs 0.488, AQI 0.034 vs 0.377, features 0.089 vs 0.523, forecasting 0.010 vs
0.336. Aggregates, filters and the join are also all pandas-faster (e.g.
fires-by-date 0.045 vs 0.373; join 0.011 vs 0.161). The 300 km scaling job on
166,491 to 1,246,260 fire rows: pandas 0.335-1.141 s, Spark 5.273-5.552 s;
pandas/Spark ratio improves from 0.063 to 0.205 but no crossover occurs.

CSV vs Parquet: 2019 fires 26.40 MB vs 6.13 MB (76.8% smaller), AQI 894 KB vs
355 KB, features 4.69 MB vs 1.81 MB. Quality is exact (0 null/date/string/bool
mismatches; numeric max difference 0.0). Partitioned features are 2.27 MB in
24 files vs 1.65 MB in one file and slower to read; City filtering does not
pay for the extra files at 13,152 rows.

**Verification.** The independent verifier passed 189/189 checks: 3,140
earlier files unchanged (before/after and current), input rows 1,246,402 /
8,336 / 315,648 / 13,152 / 7,819, 18/18 equivalence pairs, every checkpoint
recomputed from Parquet, CSV/Parquet quality, size arithmetic, timing medians,
environment, summary scope and figures. The two-run comparator passed 17/17:
same inputs, checkpoint values, quality, sizes, row counts and measured-faster
directions; timing medians moved (e.g. the 1-year Spark scaling median 7.79 s
vs 5.27 s and the largest slice 5.98 s vs 5.55 s), which is documented as
expected measurement variability.

**Outputs.** `results/benchmark.csv`; `results/benchmark/` (raw_timings,
aggregated, csv_vs_parquet, quality, memory, environment, config, summary,
equivalence, verification, determinism, earlier/input hashes, logs);
`data/benchmark/` (36 checkpoint CSVs, format copies, partitioned copies);
five `results/figures/stage6_benchmark_*.png`. Automatic `.__previous-*`
backups from the repeated runs are retained.

**Boundary.** Stage 6 is complete. No synthetic data, no cluster/distributed
claim, no dashboard, no Stage 5 model change. All conclusions are limited to
this 8 GB laptop in `local[4]` mode and the real Airtrace row counts. Stage 7
(Streamlit dashboard) requires explicit approval.

## Stage 7 - read-only Streamlit dashboard (2026-11-27; documentation closed 2026-11-28)

**Approval and scope.** Stage 7 was explicitly approved as an integration and
presentation stage after Stage 6 closed. The work was limited to the eight
required dashboard pages, cached read-only access to saved outputs, local
runtime testing, empty/missing-data tests, real-browser evidence, documentation
and preservation checks. No producer, model, forecast or benchmark was rerun.

**Preservation baseline.** Before dashboard work,
`results/stage7_preserved_hashes_before.json` recorded SHA-256 values for
**5,292 files** under `data/raw`, `data/processed`, `results` and `models` at
`2026-11-27T18:30:12+00:00`. The final Stage 7 verifier found **0 changed and
0 missing** files against that manifest.

**New dashboard code**

- `app/dashboard.py`: Streamlit entry point, page configuration, shared theme,
  sidebar and an exact eight-page navigation map.
- `app/airtrace/settings.py`: project paths, six cities, page names, colours,
  six saved-prediction mappings and model labels.
- `app/airtrace/data.py`: cached read-only CSV/JSON/Parquet loaders; Arrow
  partition pruning and column projection for fire queries; dashboard-only
  great-circle geometry; stored-vs-reconstructed upwind reconciliation.
- `app/airtrace/geometry.py`: dashboard-only haversine, bearing, circular
  difference and compass helpers.
- `app/airtrace/formatting.py`: null-aware display formatting.
- `app/airtrace/theme.py`: responsive CSS, KPI cards, tables, downloads,
  source captions, Plotly defaults and render-completion markers.
- `app/airtrace/pages/overview.py`, `fires.py`, `air_quality.py`, `upwind.py`,
  `clusters.py`, `prescriptive.py`, `prediction.py`, `benchmark.py`: the eight
  page renderers in the approved order.
- `.streamlit/config.toml`: light Airtrace theme, usage statistics disabled,
  headless local server and `runOnSave = false`.

No dashboard module imports PySpark, loads an MLlib artifact, retrains a model
or writes project data. Predictions come from the six saved Stage 5 CSVs.

**New validation code and records**

- `scripts/verify_stage7_dashboard.py`: 12 independent checks, including all
  eight Streamlit `AppTest` pages, empty/missing-data states, static
  read-only/no-Spark checks, recomputed forecast MAE, upwind reconstruction,
  benchmark equality, screenshots and upstream hashes.
- `scripts/capture_stage7_browser.py`: Chrome DevTools Protocol capture at
  1440x1000, real sidebar navigation and real filter interactions. It waits
  for matching page-header/final-caption render IDs before accepting a page,
  then checks Plotly SVG label boundaries, exceptions and console errors.
- `results/stage7_validation.json` and `.log`: final verifier record.
- `results/stage7_browser_validation.json`: browser, viewport, eight page
  states, three filter interactions, console errors and final status.
- `results/stage7_screenshots/`: `01_overview.png` through
  `08_benchmark.png`, plus `09_fire_activity_delhi.png`,
  `10_prediction_scenario_b_operational.png` and
  `11_benchmark_selected_task.png`.

**Commands and results**

The local server was started with:

```
python -m streamlit run app/dashboard.py --server.port 8501 --server.address 127.0.0.1 --server.headless true
```

It bound successfully to `127.0.0.1:8501`. Chrome DevTools testing used debug
port `9223`, exercised all eight pages and recorded three real interactions:

1. Fire Activity Area -> `Within 300 km of Delhi`.
2. Prediction table -> `B / operational (no day-t PM2.5)`.
3. Benchmark Task -> `aqi_city_month`.

The final browser record is `status: PASS`, with 8 pages, 3 interactions,
0 console errors, 0 Streamlit exceptions and no clipped Plotly SVG labels.
All 11 final screenshots were visually reviewed after the layout fixes.

The final independent command was:

```
python scripts/verify_stage7_dashboard.py --require-screenshots
```

Result: **12 passed, 0 failed**. The checks were:

1. Required dashboard sources exist.
2. Processed and result schemas match the dashboard contract.
3. Feature-grid PM2.5 equals processed AQI with all **5,229** null city-days
   preserved and **0** zero-filled values.
4. Arrow fire filtering returns only the requested IST window, N/H confidence
   and detections inside the selected 300 km disk.
5. Upwind reconstruction matches Stage 3 on **30 city-days**, including
   **6 zero-detection days**, for total/upwind/unknown-wind counts and FRP.
6. All six stored prediction tables retain their rows and values; recomputed
   test MAE matches the saved Stage 5 metrics (maximum absolute delta below
   `1e-6` ug/m3).
7. Benchmark tables equal the saved Stage 6 outputs, including all four
   scaling slices, 18 equivalence pairs and `local[4]`.
8. Static inspection finds no Spark/model-loading imports and no project-write
   calls in the 17 checked Python files.
9. All eight pages render under Streamlit `AppTest` without exceptions.
10. Fire, AQI, upwind, clustering, prescriptive, prediction and benchmark
    empty/missing-data and filter cases render correctly.
11. All eight required page screenshots are present and non-empty.
12. All **5,292** pre-Stage-7 files match their recorded SHA-256 values.

**Presentation issues found and fixed during real-browser inspection**

- Long date, numeric and categorical labels were clipped; affected Plotly
  layouts received explicit margins, horizontal bars or date tick formats.
- Fire and upwind maps used fixed projection ranges that could place city
  labels outside the SVG during page transitions; both now use fitted bounds.
- Incremental Streamlit page deltas could capture a new heading over an old
  page body; matching per-render header/source markers now define a complete
  page before a screenshot is accepted.
- Generic single-series legends showed `trace 0`; they were removed where no
  legend was meaningful.
- A logarithmic axis requested an impossible zero range; those requests were
  removed.
- The React Aria benchmark selectbox did not open reliably from a synthetic DOM
  click; capture now focuses it and sends a real `ArrowDown` key event.
- Uppercase CSS made the micro-unit label ambiguous; the Air Quality KPI uses
  `ug/m3` while the underlying values and documentation retain ug/m3.
- Temporary diagnosis screenshots were removed; the final evidence directory
  contains only the 11 named final images.

**Interpretation boundaries added to the dashboard and docs**

- Operational and after-publication predictions are separate selections and
  carry explicit labels; after-publication results are never presented as
  operational forecasts.
- Chandigarh is disclosed as test-only with pooled-model predictions.
- Missing PM2.5 is never filled; Plotly does not connect gaps and unobserved
  heatmap cells remain blank.
- Fire detections are not described as confirmed individual farm fires.
- Upwind classification is not described as causal attribution.
- Prescriptive priorities do not claim estimated intervention effects.
- Benchmark conclusions remain specific to one Windows laptop and Spark
  `local[4]`.

**Documentation changed**

- `README.md` (new): setup, exact PowerShell launch command, eight pages,
  interpretation rules, architecture, validation evidence and security boundary.
- `docs/PROGRESS.md`: this Stage 7 record.
- `docs/DECISIONS.md`: D50, the dashboard architecture and evidence boundaries.
- `docs/LIMITATIONS.md`: dashboard-specific limitations.
- `docs/DATA_DICTIONARY.md`: dashboard mappings, derived display fields and
  Stage 7 validation/evidence records.

**Boundary.** Stage 7 is complete. Raw data, Stage 2/3 Parquet, Stage 4 outputs,
Stage 5 models/predictions and Stage 6 benchmark results are unchanged. No
Stage 8 work has started; further work requires explicit approval.

---

# Stage 8 — final documentation, reproducibility and project closeout

**Approval and scope.** The user explicitly approved Stage 8 on 2026-11-27 and
required completion without rebuilding the dashboard, repeating completed
stages, retraining models or changing approved analytical outputs. Work was
confined to `<PROJECT_ROOT>`; the old C-drive project was not
accessed. Stage 8 closed on 2026-11-28.

**Integrity method.** A pre-audit SHA-256 baseline recorded 5,688 files and
1,104,525,224 bytes. Documentation was allowed to change; raw data, processed
Parquet, models, analytical outputs, application code, scripts and screenshots
were protected. Canonical validation records were backed up before verification
and restored after verifier runs. Fresh evidence was archived separately under
`results/stage8_audit/`; the Stage 7 preservation manifest was not rewritten.

**Fresh independent verification.**

| Check | Result | Exit |
|---|---|---:|
| Stage 2 | 10/10 | 0 |
| Stage 3 | 48/48 | 0 |
| Stage 4 descriptive | 23/23 | 0 |
| Stage 4 correlation | 15/15 | 0 |
| Stage 4 regression | 25/25 | 0 |
| Stage 4 clustering | 29/30; obsolete no-Stage-5 section guard only | 1 |
| Stage 4 prescriptive | 38/39; obsolete no-Stage-5 section guard only | 1 |
| Stage 4 forecasting tables | 213/213 | 0 |
| Stage 5 forecasting | 128/128 | 0 |
| Stage 6 benchmark | 188/189; forward-looking hash guard only | 1 |
| Stage 7 dashboard | 12/12 | 0 |
| Environment | Spark count and Parquet round-trip passed | 0 |

The Stage 4 clustering and prescriptive failures are exact-text checkpoint
guards that did not anticipate later documentation sections; every analytical
check in those runs passed. The Stage 6 failure hashes later Stage 7/8 evidence
without skipping its paths. Independent diagnosis found 299 changed paths, all
later evidence, and zero raw, processed, model or Stage 2-5 analytical changes.
The canonical Stage 6 closeout remains 189/189. These nonzero exits are disclosed
in the README, limitations, decisions, viva Q&A and audit records.

**Recovered wrapper incident.** A temporary evidence wrapper exited 1 while
archiving generated backups because it scanned the audit tree and mistakenly
moved four canonical audit copies. Recovery verified unchanged originals,
restored all 36 canonical copies and retained 17 mistaken duplicates under
`wrapper_failure_artifacts/`. The integrity utility's audit-directory exclusion
was corrected. Only the newly created Stage 8 script hash was rebased;
`pre_existing_files_rebased` is 0.

**Documentation completed.**

* `README.md`: comprehensive problem statement, architecture, sources, measured
  results, screenshots, benchmark, exact launch/reproduction commands, validation
  status, limitations, syllabus mapping and security boundary.
* `docs/PROGRESS.md`: this Stage 8 record.
* `docs/DECISIONS.md`: D51 preservation, audit, known-failure and recovery
  decisions; historical D31 wording now points to its completed Stage 3 result.
* `docs/LIMITATIONS.md`: audit scope, obsolete guards, wrapper recovery, pandas
  warning, no clean-clone claim and not-performed analyses.
* `docs/DATASET_CATALOG.md`: completed all-types/type-0 sensitivity status.
* `docs/DATASET_METHODOLOGY.md`: current closeout note and completed-status
  corrections while preserving historical checkpoint boundaries.
* `docs/DATA_DICTIONARY.md`: Section 20 for Stage 8 records and the results
  summary.
* `docs/DATASET_VIVA_QA.md`: corrected stale answers and added Q91-Q120 covering
  processing, joins, features, analysis, forecasting, benchmark, dashboard,
  leakage, causality and audit evidence.
* `docs/RESULTS_SUMMARY.md`: new one-page, resume-safe summary of saved results.
* `docs/ENVIRONMENT_SETUP.md`: current Spark/Parquet success; old winutils blocker
  retained only as historical troubleshooting.
* `docs/FIRMS_DOWNLOAD.md`: environment-only key guidance; legacy `--key` use is
  explicitly prohibited by the approved workflow.

**Final quality checks.** All 52 Python files parsed with zero syntax errors.
All nine pinned dependencies imported at their exact required versions. All 24
README Python commands resolved to installed modules or existing scripts. All 39
local Markdown links resolved. All nine required closeout documents and the key
result/model/Parquet/screenshot artifacts existed. A placeholder-aware scan of
678 text files found zero potential exposed credentials; the only initial matches
were documented fake key placeholders. The summarized directory inventory is in
`results/stage8_audit/logs/final_directory_structure.log`.

**Final integrity result.** `python -B scripts/stage8_integrity.py compare`
exited 0 with `status=PASS`: 5,688 baseline files, 5,689 current files, ten
intentional documentation modifications, one documentation addition
(`docs/RESULTS_SUMMARY.md`), zero protected changes, zero protected missing files
and zero unexpected additions. The final comparison was repeated after this
progress record was written.

**Dashboard launch command.**

```powershell
cd "<PROJECT_ROOT>"
python -m streamlit run app/dashboard.py --server.port 8501
```

**Boundary.** Stage 8 is complete. All eight original stages are complete. No new
scientific analysis, data collection, model tuning, dashboard rebuild or
production deployment was performed. Future work listed in `LIMITATIONS.md`
remains unimplemented and requires separate approval.
