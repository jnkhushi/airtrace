# Design decisions

Every choice below is defended with the reason it was made, so it can be
explained in the viva. Numbers quoted here were produced by the scripts in
`scripts/` or `src/` on the real data.

## D1 - Project location and path handling
The authoritative project root is referred to as `<PROJECT_ROOT>` in portable
instructions. An earlier copy on another drive is no longer on disk: it was
moved to the Recycle Bin at 12:51 local on 2026-11-26, before this checkpoint.
Per instruction it was **not** restored and is not modified; the authoritative
copy is the preserved closeout.
Project data paths are built in `src/config.py` from `Path(__file__)`. Java and
Hadoop locations come from `JAVA_HOME`/`HADOOP_HOME`, with `JAVA_HOME` derived
from `java` on `PATH` when needed. All commands run from the project root.

## D2 - Analysis window
* AQI data: 2015-01-01 .. 2020-07-01 (what the Kaggle dataset actually contains).
* Fires and weather: 2015-01-01 .. 2020-12-31.
Reason: AQI defines the usable modelling window; fires/weather cover the full
2020 calendar year for descriptive fire trends. Using a single consistent span
would otherwise silently drop 2020 fires.

## D3 - City selection and retention (from real coverage, see docs/data_audit.md)
Six cities: Delhi, Gurugram, Amritsar, Chandigarh, Jaipur, Lucknow.
* Delhi is the main receptor and has the best coverage (2,009 daily rows,
  0.1% PM2.5 missing).
* Gurugram is adjacent to Delhi in the NCR (1,679 rows from 2015-11-27,
  9.2% PM2.5 missing).
* Amritsar is inside the Punjab source region (1,221 rows from 2017-02-27,
  10.5% missing).
* Chandigarh is the regional capital, but only 304 rows (2019-09-02 onward,
  4.9% missing).
* Jaipur (1,114 rows from 2017-06-14, 1.1% missing) and Lucknow (2,009 rows,
  5.1% missing; PM10 100% missing) are comparison cities: they let us test
  whether the upwind effect is specific to the belt.
Cities such as Mumbai (61% PM2.5 missing) or Jorapokhar (67.6% missing) were
rejected on data quality; southern cities are not in the smoke belt.

**Retention rule (2026-11-26):** all six are retained for descriptive and
exploratory analysis wherever data exists. No city is dropped. For predictive
modelling the time-based split (D7) is applied to actual PM2.5 availability:
Delhi 1,459/548 (train/test PM2.5), Gurugram 977/548, Amritsar 553/540,
Chandigarh 0/289 (**test only**), Jaipur 554/548, Lucknow 1,359/548.
Chandigarh is excluded only from training, explicitly and visibly, because it
has zero 2015-2018 rows - not because its test data was discarded. The
eligibility table is reproduced in `docs/data_audit.md` 2.8 and 4.

## D4 - Fire product: VIIRS S-NPP 375 m standard processing (`VIIRS_SNPP_SP`)
* 375 m pixels resolve agricultural burns better than MODIS 1 km.
* "Standard Processing" is the final reprocessed archive (better geolocation
  and calibration than the near-real-time stream, plus an extra P.I. QC layer).
* VIIRS confidence is **categorical** (low / nominal / high; L/N/H). The
  numeric 0-100 confidence convention belongs to MODIS. An earlier version of
  this decision said the opposite; it was corrected on 2026-11-26 after reading
  the FIRMS attribute table and the VIIRS 375 m User Guide 1.2, and the code
  was changed rather than leaving a claim that cannot be implemented.
Only one sensor is used to avoid double-counting the same fire across sensors.
Correction note: the lowercase `type` field (0 vegetation, 1 volcano, 2 other
static land source, 3 offshore) had a v1/v2 mislabelling bug, fixed in May 2025
and reprocessed to v3. The downloaded CSV reports `version=2` in every row,
which does not establish the within-collection product version; v3 is expected
from the November-2026 download date but is **NOT VERIFIED**, so the type labels
are not confirmed correct (see D5).

## D5 - Fire quality filter (Stage 2, counts filled in after download)
Keep detections with `confidence` in {N, H}
(`config.FIRE_CONFIDENCE_CLASSES`). The downloaded 15-column CSV contains a
lowercase `type` column, and the candidate filter is `type == 0` (presumed
vegetation fire) (`config.FIRE_TYPE_VEGETATION`). Stage 2 does **not** apply it
(D31). That filter is **provisional**:
every row reports `version=2`, which does not establish the within-collection
product version. v3 is expected from the November-2026 download date but is
**NOT VERIFIED** from the CSV, and User Guide 1.2 section 6.1 records that
product versions 1 and 2 mislabelled many type-2 hotspots as type-0, fixed in
v3 in May 2025. The with/without `type == 0` comparison was originally assigned
to Stage 2 but is **deferred to Stage 3** by the dated decision in D31
(2026-11-26); that comparison was subsequently completed in Stage 3. The project
must not claim that all type classifications, or the type-0 filter itself, are
correct.

Low-confidence pixels are associated with sun glint/water and a
brightness-temperature anomaly below 15 K (User Guide 1.2; FIRMS FAQ).
Volcano/static-source/offshore types are not stubble burns. Any hot-soil or
industrial-heat explanation is an inference, not a User Guide statement. The
retained per-type counts are in `results/metrics.json`
(`type_counts_all_values_kept`); D31 defines the deferred comparison.

## D6 - Parquet partitioned by year and month
* Columnar + compressed: much faster scans of a few columns (needed by every
  stage, and measured in the Stage 6 CSV-vs-Parquet comparison).
* Partition pruning by `year/month` means monthly or seasonal queries do not
  read the whole dataset.
* All processed tables live under `data/processed/<table>/year=YYYY/month=MM/`.
* Measured Stage 2 layout: fires 7 year / 73 month folders, AQI 6 / 67,
  weather 6 / 72. The fires count is one higher because the IST shift moves
  142 detections to 2021-01-01 (see D26).

## D7 - Time-based train/test split (never random)
Train on 2015-2018, test on 2019-2020. A random split would leak future
information into training (the model could learn the test years' pollution
levels), which is invalid for a forecasting task. The test window is the two
most recent years. Consequence: Chandigarh (2019-09+) has test rows only, and
the 2020 COVID lockdown falls inside the test period (documented limitation).

## D8 - Upwind geometry
For each city and day:
1. Haversine distance to every fire; keep fires within `RADIUS_KM = 300`.
   A bounding box pre-filter in Spark avoids a full cross join.
2. Initial great-circle bearing from city to fire:
   `θ = atan2(sin Δλ · cos φ_fire, cos φ_city · sin φ_fire − sin φ_city · cos φ_fire · cos Δλ)`,
   converted to compass degrees (0 = north, 90 = east).
3. Meteorological wind direction is the direction the wind blows **from**.
   A fire is upwind when the circular difference between its bearing and the
   wind-from direction is at most `UPWIND_HALF_ANGLE_DEG = 45`.
4. Features: count of upwind fires, sum of their FRP, and a distance-weighted
   score `sum(FRP / distance_km_max(1))`. The wind-blind
   `fires_total_300km` is kept so the two can be compared honestly.

## D9 - Hourly wind -> daily wind direction (vector mean)
Wind direction is circular: 350° and 10° are 20° apart, not 340°. A plain
average would be wrong. The ETL converts each hourly direction `d` into a unit
vector (east, north) = (sin d, cos d) — this vector points toward the
direction the wind comes from — averages the components over the day, and takes
`wind_dir = atan2(mean_east, mean_north)` back in compass degrees.
Wind speed is the daily mean of the hourly 10 m speed; temperature and
relative humidity are daily means; precipitation is the daily sum.
Caveat: on days with rapidly rotating winds the vector mean can be small and
poorly defined; that is documented in LIMITATIONS.md.

## D10 - Spark local mode
`local[4]` with 8 shuffle partitions: the machine has 4+ cores and the data
(~a few hundred thousand fire detections, ~13k city-days) fits comfortably.
The code uses only Spark SQL/DataFrame operations (no driver-side loops over
rows), so the same scripts run unchanged on a cluster by changing the master
URL. Partitioned Parquet is exactly what an HDFS-backed warehouse would use.

## D11 - Environment: Windows + Java 25 + PySpark 4.3
Java 25 is newer than Spark's officially tested JDKs (17/21) but the smoke test
and Spark SQL jobs run; this is recorded in LIMITATIONS.md. Windows requires
Hadoop `winutils.exe` for local file I/O (see docs/ENVIRONMENT_SETUP.md); this
is an environment prerequisite, not a code workaround.

## D12 - pandas 3.1 + PySpark 4.3
PySpark 4.3 prints a warning that pandas >= 3.0 is not fully supported. A
round-trip test (`createDataFrame`/`toPandas` on a small frame) succeeded, so
pandas is used only for small aggregates and plotting; all heavy processing is
Spark. The pinned requirements match the versions actually installed.

## D13 - Target variable is PM2.5, not AQI
PM2.5 is measured by CPCB instruments and has the best coverage in the selected
cities (Delhi 0.1% missing). The dataset's `AQI` column contains 93 values above
1000, which are physically implausible; AQI is therefore not used as the
target. PM10 is kept as an optional feature but is 100% missing for Lucknow and
55.9% missing for Gurugram, so it cannot be a required model input.

## D14 - Invalid AQI readings
Rows with AQI > 500 are outside the CPCB index scale. The audit found **543**
such rows, of which **93** exceed 1000; 412 are in Ahmedabad and the six study
cities contribute 89. Stage 2 sets `AQI` to null where `AQI > 500`
(`config.AQI_INVALID_ABOVE = 500`) and keeps the row, because its PM2.5/PM10
readings can still be valid. Negative concentrations do not occur (verified).
Zero values in NOx/CO/Benzene/Toluene/Xylene are plausible sub-detection
readings and are kept; PM2.5 and PM10 have no zeros.
Executed 2026-11-26: 89 six-city rows nulled; `AQI_Bucket` was nulled with
`AQI` (D27); `max(AQI)` after cleaning is 498.

## D15 - Benchmark design (Stage 6)
The job benchmarked is the wind-aware fire-to-city aggregation, run on 1, 3, 5
and all 6 years in both pandas and Spark on the same machine. Both CSV and
partitioned Parquet read times and sizes are measured. Peak memory is read from
`tracemalloc` for pandas and from Spark's JVM metrics where available; if a
pandas run fails on a large slice, that failure is recorded as a result.

## D16 - Windows native helper: winutils 3.3.6 from cdarlint/winutils (pinned)
Spark 4.3 bundles a Hadoop 3.5.0 client, which on Windows refuses all local
file I/O without `winutils.exe` (first `HADOOP_HOME ... unset`, then
`Could not locate Hadoop executable ...\winutils.exe` once HADOOP_HOME was set).
Options considered:
1. WSL/Linux - no winutils needed, but WSL is not installed (separate system
   install, outside this project).
2. Official Apache/Microsoft Windows binaries - do not exist.
3. `steveloughran/winutils` (Apache Hadoop committer, signed releases) - stops
   at Hadoop 3.0.0, too old for the 3.5.0 client.
4. GlobalMentor "bare naked local FS" JAR - replaces Hadoop's local FS classes;
   larger behavioural change for the pipeline.
5. `cdarlint/winutils` 3.3.6 - explicitly named by the steveloughran repo as its
   successor for current artifacts; closest available native build.
Decision: install option 5, pinned to commit
`7386986d5d8a079b5cd4464f4599766dd27e7d13`; downloaded files were checked
against the commit's git blobs and their SHA-256 values were recorded in
PROGRESS.md. Installed under `<HADOOP_HOME>\bin`.
Environment changes: user-scope `HADOOP_HOME` and a user-PATH append to
`<HADOOP_HOME>\bin` only; machine PATH, JAVA_HOME and unrelated variables were
untouched.
Compatibility: a 3.3.6 helper with a 3.5.0 client is not an ASF-supported
pairing. The local-FS entry points Spark uses are stable across Hadoop 3.x and
were verified empirically (Parquet round-trip, partitioned write/read/overwrite,
real CSV read). If a future upgrade breaks it, the fallback is WSL.
Security caveat: unsigned community build. Windows Defender is disabled on this
machine (McAfee active), so no Defender scan was possible; trust rests on the
Apache-committer hand-off, commit pinning and git-blob/SHA-256 verification.

## D17 - Dataset provenance is recorded, not assumed
The Kaggle identity (Vopani/`rohanrao`, id 630055, version 12, `dateModified`
2020-07-28T12:33:10Z, licence CC0 1.0) was read from the dataset page's
embedded JSON-LD on 2026-11-26, because the v1 metadata API returns 404. Every
raw file's size, mtime and SHA-256 is written to
`results/data_audit_summary.json`; the no-key FIRMS downloader exits 2 instead
of writing a placeholder. This is deliberate: a viva question about provenance
must be answerable from the repo, not from memory.

## D18 - Weather defaults: Best Match, CC-BY 4.0, full 2015-2020
The archive request uses Open-Meteo's default Best Match blend
(IFS HRES + ERA5 + ERA5-Land) rather than a single named model, because the
per-hour model is not exposed and a single ERA5 series would be 0.25 deg.
Data are CC-BY 4.0 and Open-Meteo is credited in the report. The request spans
2015-2020 even though PM2.5 stops in July 2020, so 2020 H2 weather exists for
descriptive fire analysis (D2). Downloaded 2026-11-26; 0 nulls.

## D19 - Fire timestamps: UTC -> IST before daily aggregation
`acq_date`/`acq_time` are UTC. Stage 2 shifts them +05:30 and assigns the local
(IST) day, so a 23:00 UTC detection is counted on the next IST day instead of
the previous one. This keeps fires on the same clock as AQI dates (IST by CPCB
convention) and weather (explicit IST). The shift's effect (fires whose date
changes) will be counted and reported, not hidden.
Executed 2026-11-26: **261,498** detections change day - all 261,498 night
rows, 0 of 984,904 daytime rows - and 142 fall on 2021-01-01 (D26).
`acq_ts_utc` is the true instant, `acq_ts_ist` is the IST wall-clock label and
`date_ist` is the join key (D30). Because the request window is UTC, the IST
2015-01-01 night overpass (2014-12-31 UTC) is not in the archive.

## D20 - Fire duplicate policy
After downloading overlapping 5-day chunks, rows are deduplicated exactly and
then on `(latitude, longitude, acquisition timestamp, satellite)`. Overlapping
orbits can report the same detection twice; collapsing on that key is the
documented policy. The removed count is written to `results/metrics.json`. A
duplicate detection is not the same as two fires and must not inflate counts.
Executed 2026-11-26: 0 exact and 0 key duplicates removed from 1,427,538 rows.

## D21 - No imputation across joins; zero fires only for real absences
PM2.5 is never interpolated or filled; rows without it are excluded from
supervised fitting only. Weather is complete (0 nulls), so it never forces a
drop. Fire features are 0 when no detection exists inside the sector, but a
missing fire file fails the pipeline instead of becoming 0. Lags are built from
actual previous calendar days; a lag crossing a missing value is null.
Rationale: filling a missing PM2.5 would manufacture the target, and filling a
missing fire file would manufacture the main explanatory variable.

## D22 - All six cities retained; predictive exclusion is explicit
The user's retention rule is implemented as: every city appears in descriptive
and exploratory outputs where data exists; predictive eligibility is computed
from real coverage and shown in `docs/data_audit.md` 2.8. Chandigarh has zero
training rows (2019-09 onward) and is therefore test-only; it is not removed
from maps, seasonal plots or test metrics. No city is silently discarded and
no missing observation is fabricated to make a city "eligible".

## D23 - Fire acquisition integrity: validate, then write atomically
A raw fire file is accepted only after the response passes all of:
documented 14-column web schema (or the 29-field ML schema), constant field
count per row, confidence in {L,N,H}, and - for the web schema - satellite `N`
and instrument `VIIRS`. HTML/error bodies are rejected. A schema failure stops
the run (exit 4) instead of saving data that might be the wrong product; HTTP
and connection failures are recorded and the run continues (exit 1).
Files are written to `.part` and atomically renamed, and a resumed chunk is
skipped only if the existing file passes the same validation. Without this, a
truncated file or an HTML error page could enter `data/raw/` and be counted as
detections, which would violate the no-fake-data rule even if no number was
invented by hand. The manifest records every attempt with a redacted detail;
the MAP_KEY is never written to it or printed, and exceptions are redacted
because requests error strings can embed the request URL containing the key.

## D24 - Fire schema contract: 15 columns, lowercase confidence, trailing `type`
The live area API returned the documented 14 web columns **plus `type`**, and
stores confidence as lowercase `l`/`n`/`h`. The downloader's subset check
accepted this because the 14 documented columns were present and every row had
constant width; it uppercase-normalises only for the class check. The ETL
contract is therefore: uppercase `confidence`, zero-pad `acq_time` to HHMM,
parse `acq_date` as UTC, and treat `type` as available (0 vegetation,
1 volcano, 2 other static, 3 offshore). Earlier documentation assumed the
web form might lack `type`; that assumption is now superseded by measurement.
Availability is not correctness: the CSV reports `version=2` in every row,
which does not establish the within-collection product version, so `type`
filtering remains provisional (D5).
Rationale: renaming or inventing a 14-column view would throw away a field the
publisher actually provides, and silently accepting lowercase without
documenting it would make the filter behaviour ambiguous during the viva.
Executed 2026-11-26: the processed fire table keeps every observed `type`
value - 0: 1,208,117; 2: 38,028; 3: 257. Type 1 does not occur anywhere in the
raw corpus, so its absence is not a result of the confidence filter. The
with/without comparison was originally deferred to Stage 3 (D31) and was completed
there; see D51 for the closeout status.

## D25 - No state attribution and no imputation of zero-detection days
The FIRMS CSV has coordinates but no state/district field. The project reports
radial (300 km) and latitude-band counts, and explicitly does not claim Punjab
or Haryana totals, because that would require a boundary layer that is not in
the raw data. Likewise, the two calendar days with zero detections
(2019-07-27, 2019-08-01) are kept as observed zeros in the fire layer; no
detection is invented and no day is dropped. Rationale: administrative totals
and filled days would both look more precise than the data allows, which is
exactly the kind of unearned claim the project rules forbid.

## D26 - Partition grain is the local (IST) day
Fires and weather are partitioned by `year=YYYY/month=MM` of their **local
IST day** (`date_ist`, `date_local`); AQI uses its `Date`, which is IST by
CPCB convention. The alternative - partitioning fires by the UTC date - would
put an evening burn in the wrong partition for a Stage 3 city-day join.
Consequence measured in Stage 2: the 142 detections from 2020-12-31 UTC
evening land on 2021-01-01 IST and form a small `year=2021/month=1`
partition (40 KB-scale). Stage 3 must join on `date_ist`, never on the
partition folder alone, and must not assume the fire table ends in 2020.

## D27 - AQI_Bucket is invalidated together with AQI
`AQI_Bucket` is a category derived from AQI, so nulling an impossible AQI
while keeping its bucket would leave a contradiction in the row. Stage 2 sets
both to null for AQI > 500 (89 six-city rows) and keeps every other field,
including PM2.5, untouched. Pollutant concentrations are never clipped by
this rule.

## D28 - Metadata carried into the processed tables
* AQI rows carry `city_lat`/`city_lon` joined from `src/config.py`. This is a
  documented lookup, not a measurement, and lets Stage 3 join fires without
  re-hardcoding coordinates.
* Weather rows carry both the returned **model** coordinates/elevation and
  the **requested** city coordinates, plus `utc_offset_seconds`, so the
  grid-cell vs city-point distinction remains visible downstream.
* Fires keep every source field's information: the 13 unchanged columns plus
  `acq_time_utc` (the zero-padded HHMM string). The literal `acq_date` and
  integer `acq_time` are not duplicated because `date_utc` and `acq_time_utc`
  carry them losslessly. Both clocks (`acq_ts_utc` instant, `acq_ts_ist`
  wall-clock label) and both dates (`date_utc`, `date_ist`) are kept (D30).
Rationale: every downstream join and every viva answer can be traced to a
column instead of to memory or a comment.

## D29 - Output safety and read-back verification
`src/etl_common.write_partitioned` writes to a sibling `.__tmp` directory,
requires Spark's `_SUCCESS` marker, and only then swaps it into place. An
existing output is never deleted: the script refuses unless `--replace` is
passed, and with `--replace` the old directory is renamed to
`<name>.__previous-<timestamp>`. Each ETL then re-reads its own Parquet and
compares the row count before reporting success. `scripts/verify_stage2.py`
additionally re-hashes every Stage 1 raw file plus the 439-file fire corpus,
re-checks the three tables (counts, per-city counts, nulls, AQI ceiling,
coverage) and writes `results/stage2_validation.json`.
The one leftover backup, `data/processed/weather.__previous-20261126-213523`,
is the first weather write from this run; its coverage line rendered
timestamps through Python's system timezone, the calculation was fixed to
format inside Spark, and the table was rewritten. The current `weather/`
output is the verified one.

## D30 - Processed timestamps: UTC instants vs wall-clock labels (2026-11-26)
Spark's `TimestampType` carries no timezone: a stored timestamp is an instant.
The processed tables use two conventions, and they are not interchangeable.

* **True UTC instants:** `acq_ts_utc` (fires) and `ts_utc` (weather).
* **Local wall-clock labels:** `acq_ts_ist` (fires) and `time_local` (weather).
  These store the IST wall clock as `instant + 05:30` in a timestamp, so they
  display the intended local clock only when formatted under a session whose
  `spark.sql.session.timeZone` is `UTC`. They are labels, not a second instant.
  Measured in Stage 2: `acq_ts_ist - acq_ts_utc` = +19,800 s on every fire row
  and `ts_utc - time_local` = -19,800 s on every weather row.
* **Local dates:** `date_ist` (fires), `Date` (AQI, IST by CPCB convention) and
  `date_local` (weather). These are plain dates and are the Stage 3 join keys.
  `year`/`month` partitions are derived from them (D26).

Rules:
1. Never treat `acq_ts_ist`/`time_local` as instants or as interchangeable with
   `acq_ts_utc`/`ts_utc`.
2. The Spark session timezone must remain UTC. `etl_common.get_spark` now
   asserts this after session creation and refuses to run otherwise.
3. Stage 3 joins fires on `date_ist`, AQI on `Date` and weather on
   `date_local`.
4. Do not derive local hours from timestamps collected into Python or pandas:
   PySpark `collect()` converts through the OS timezone (on this machine IST,
   so an 08:00 wall-clock label was returned as 13:30). Format or extract the
   hour inside Spark (`date_format`, `hour`) or use the date columns.

## D31 - FIRMS `type` sensitivity deferred to Stage 3 (2026-11-26)
The `type == 0` (presumed vegetation fire) filter remains **provisional**. The
download reports `version=2` in every row, which does not establish the
within-collection product version. The v3 type-2/type-0 mislabelling fix
recorded in User Guide 1.2 section 6.1 remains **NOT VERIFIED** for these
files, so the project does not claim that the type-0 filter is correct.

Stage 2 therefore keeps every observed type in `data/processed/fires/`:
0 = 1,208,117, 2 = 38,028, 3 = 257 detections (type 1 does not occur in the
raw corpus). No rows are filtered now and the existing Parquet is unchanged.

Stage 3 built two parallel city-day feature variants from the same
retained N/H detections:
* **Variant A - all types:** every retained detection (the current dataset).
* **Variant B - vegetation only:** detections with `type == 0`.
Both variants were compared using city-level fire counts and FRP features
(wind-blind and upwind). Their effects on downstream analysis and prediction
were evaluated; the measured comparison is in `results/metrics.json`,
`results/type_filter_sensitivity.csv` and the Stage 3 report. Type 0 reduced
within-radius pairs by 1.3302% and upwind pairs by 0.9916% across all six cities.

## D32 - Hourly wind matching at the detection hour (2026-11-26)

Each detection is matched to the weather hour that contains it, not to a
daily average. Approved at Stage 3 Checkpoint 1.

* Join: `date_ist = date_local` AND `hour(acq_ts_ist) = hour(time_local)`.
  Both hours are extracted inside Spark from the wall-clock labels (D30). The
  match is therefore to the top-of-hour record covering the acquisition
  minute, i.e. less than 60 minutes before the detection.
* One weather row exists per (city, hour); `scripts/verify_stage3.py` confirms
  0 duplicate hourly records, and every one of the 2,570,821 in-window
  city-detection pairs has a wind direction (0 unmatched).
* Wind direction is the direction the wind comes FROM. `upwind` is true when
  the circular difference between the city->fire bearing and the wind-from
  direction is <= 45 deg (inclusive), measured with `pmod`-based short-arc
  arithmetic, never absolute subtraction.
* If the direction were missing, `upwind` would be null and the pair would be
  counted in `fires_wind_unknown_300km`, never as 0. In this window no such
  pair exists because Open-Meteo returned 0 nulls in 315,648 hours.
* The daily circular mean (D9) is still computed for the daily tables, with
  vector strength R. It is context, not the matching rule.

## D33 - Fire variants, lags and the zero/unknown distinction (2026-11-26)

Stage 3 writes both fire variants side by side from one pipeline run:

* `fire_city_daily_all_types` / `city_daily_features_all_types` - Variant A,
  every retained N/H detection.
* `fire_city_daily_type0` / `city_daily_features_type0` - Variant B, only
  `type == 0`. The filter is still provisional (D31); the comparison is in
  `results/type_filter_sensitivity.csv` and `docs/TYPE_FILTER_SENSITIVITY.md`,
  and no scientific superiority is claimed.

Daily grain and window:

* Every city has all 2,192 days from 2015-01-01 to 2020-12-31: 13,152 rows per
  table (6 x 2,192). The 92 pairs (80 in Variant B) on IST 2021-01-01 have no
  weather row and are outside the window; they are counted in the metrics and
  excluded from the tables, not silently dropped.
* A city-day with no detection is a **true zero** (`fires_total_300km = 0`,
  FRP sums 0), because the fire archive covers the whole window. `frp_mean`
  and `frp_max` are null on those days: there is no value to average, and
  zero would be a fabricated FRP.
* A city-day with detections but no matched wind would have
  `fires_upwind_300km = null` (unknown); it does not occur in this window.
* `fire_coverage_complete` is false only for 2015-01-01, whose UTC morning is
  inside the request window but whose previous UTC evening was not (Stage 2
  limitation).

Lags (all over the complete grid, ordered by `Date` within `City`):

* Fire/FRP lags 1, 2, 3 for `fires_total_300km`, `fires_upwind_300km`,
  `frp_total_300km_sum`, `frp_upwind_300km_sum`.
* PM2.5 lags 1 and 7, plus `pm25_ugm3_roll7_mean_lag1`, a strict trailing mean
  that is null unless all seven previous days have a PM2.5 value.
* `lag()` only looks backwards, and `scripts/verify_stage3.py` recomputes every
  lag column and finds 0 mismatching cells, so no future value can leak.
  City-days without an AQI row (before a city's coverage starts, or after the
  dataset ends on 2020-07-01) keep a null PM2.5 and null lags, never 0.

## D34 - Two forecasting scenarios; day-t PM2.5 is not assumed operational (2026-11-26)

Approved before Stage 4 implementation, after a mandatory correction to the
Stage 4 plan. The dataset has no publication timestamps, so nothing in it
proves that a city's PM2.5 for day t is known before a forecast for day t+1 is
issued. Instead of assuming either way, Stage 4 keeps two scenarios apart and
evaluates each on its own terms:

* **Scenario A - operational.** Every PM2.5 predictor is lagged: PM2.5(t-1),
  PM2.5(t-7) and the trailing 7-day mean ending at t-1. AQI(t), PM2.5(t) and
  any other day-t pollutant measurement are excluded. The persistence baseline
  predicts `pm25(t-1)`. This is the scenario a same-evening forecast can stand
  on with the data we hold.
* **Scenario B - after publication.** PM2.5(t) is a predictor and persistence
  is `pm25(t)`. It is labelled "conditional on day-t AQI being available
  before prediction issuance" and is not described as a verified operational
  forecast.
* Same target (next-calendar-day PM2.5), same chronological test boundary
  (train target dates 2015-2018, test 2019-2020), same rows wherever the
  predictor requirements allow. Within one scenario every model is scored on
  the identical test rows; the two scenarios are compared only on a row set
  that is eligible for both, never silently on different rows.
* Row counts are reported per scenario. Scenario A can only lose rows where a
  required lag is null (for example the first day of a city's PM2.5 record);
  the exact difference is measured in Checkpoint 6, not assumed.

Implementation is deferred to Checkpoint 6 (forecasting datasets). Checkpoint 1
computes no model and no lag-correlation table.

## D35 - Descriptive windows, exceedance rule and pooling (2026-11-26)

Checkpoint 1 reports descriptive climatology only; it makes no causal claim.

* **Fire climatology** uses the full feature window 2015-01-01..2020-12-31.
  The FIRMS request covered every day of that window in 439 chunks (one final
  2-day chunk at the end), and `scripts/verify_stage4.py` reconciles all
  1,427,538 downloaded rows through Stage 2 (181,136 low-confidence dropped)
  to the 1,246,402 rows Stage 3 used. A zero detection count is therefore a
  measured zero, not a missing month.
* **PM2.5 monthly climatology** uses the full years 2015-2019 only. The AQI
  record ends 2020-07-01, so a 2020-inclusive calendar-month average would
  contain summer-only months for 2020 and exaggerate the seasonal cycle. The
  monthly time series figure still shows 2020 up to its end, and 2020 is
  never pooled with complete years.
* **Exceedance** means PM2.5 strictly greater than 60 ug/m3, the CPCB National
  Ambient Air Quality Standard for the 24-hour average
  (`PM25_STANDARD_24H_UGM3`). The standard is external to the dataset; the
  strict comparison is not cosmetic: exactly two measured values equal 60.0,
  so `>=` would report 4,574 exceedance city-days and `>` reports 4,572, and
  verification confirms the published tables use `>`.
* **Pooled mean** is the unweighted mean of the six city means, not a
  population-weighted exposure and not a row-weighted mean. City coverage
  differs (Chandigarh 289 PM2.5 days, Delhi 2,007 over the full record), so a
  row-weighted average would quietly let the best-covered city dominate. The
  fair comparison window is 2019-09-02..2020-07-01, the span in which all six
  cities have data.
* **Means are accompanied by medians** in every PM2.5 table. Means and medians
  diverge sharply in a few city-months because of extreme readings (Gurugram
  July 2017: mean 236.9, median 103.6, max 858.7). The anomaly is logged in
  `docs/LIMITATIONS.md`; nothing is removed.
* Results are written through a helper that copies any existing file to a
  `.__previous-<timestamp>` sibling before overwriting, and the metrics section
  is merged with `etl_common.update_metrics`, which preserves all other
  sections (the same mechanism as Stage 2/3).

## D36 - Correlation lags: direction, completeness and the pooled variant (2026-11-26)

Checkpoint 2 follows SPEC Stage 4 ("Pearson correlation between PM2.5 and
total / upwind fires at lags 0 to 5 per city") and adds what the SPEC leaves
open:

* **Lag direction.** Lag k pairs PM2.5 on date t with the fire count on date
  t-k: positive k means the fires precede the PM2.5 reading. The producer
  builds lags by a row shift on a complete daily grid (one row per city-day,
  asserted), and first replays the Stage 3 `_lag1..3` columns; the verifier
  rebuilds every pair with an explicit date join and includes a negative
  control showing the published value is not the future-fire (t+k)
  correlation. Correlating PM2.5 with fires that have not happened yet would
  be a leak even in a descriptive analysis, so it is tested, not assumed.
* **Completeness.** Correlations use pairwise-complete observations per cell.
  PM2.5 missing values are never filled, imputed or zeroed; a cell's n is the
  number of city-days where both PM2.5 and the lagged fire count exist
  (Delhi 2,007 at k=0 down to 2,002 at k=5; Chandigarh 289 throughout).
* **Uncertainty.** The 95% interval and p-value use the Fisher z transform,
  atanh(r) * sqrt(n-3). This assumes independent observations. Daily PM2.5 and
  fire counts are autocorrelated and share a strong seasonal cycle, so these
  intervals are optimistic; they are labelled `ci_*` / `p_approx_fisher_z`
  and no decision is based on a p-value threshold. No multiple-comparison
  correction is applied to the 72 per-city cells.
* **Pooled correlation is secondary and explicitly demeaned.** Both variables
  are centred within each city on the same rows used for that lag, then
  stacked (7,923 city-days at k=0). This removes between-city level
  differences (full-record mean PM2.5 117.20 in Delhi vs 55.47 in Amritsar) so
  the pooled number is not just a restatement of which city is dirtiest. It is
  not a mixed model, it does not remove seasonality, and every row of
  `correlation_pooled.csv` is labelled accordingly.
* **Honest comparison.** No assumption that upwind beats total. The result
  (total fires correlate at least as strongly as upwind fires in Delhi,
  Gurugram and Amritsar; upwind is higher in Jaipur at every lag and in
  Lucknow, and roughly tied in Chandigarh) is reported as measured in
  `docs/DATASET_METHODOLOGY.md` section 10.3. Differences between two
  correlations on the same series are not tested for significance here, and
  with r about 0.25-0.4 the practical gap is small.
* **Scope.** Descriptive association only: no causal claim, no feature
  selection, no model. Scenario A/B from D34 apply to Checkpoint 6, not to
  this table.

## D37 - Regression: same-day association, feature availability and specification (2026-11-27)

Checkpoint 3 follows SPEC Stage 4 ("simple linear regression of PM2.5 on
upwind fire features, wind and weather, with R2 and RMSE") and makes the
choices the SPEC leaves open explicit:

* **Outcome and leakage.** The outcome is PM2.5 on the target date. Every
  predictor is a same-day weather value or a fire count from the same day or
  one to three days earlier, so nothing later than day t enters a model.
  PM2.5, AQI and their lags are never predictors: using PM2.5(t) or PM2.5(t-1)
  would convert this association exercise into a persistence model, which is
  Stage 5 territory under D34. The design is built from an explicit predictor
  list, so an AQI-shaped column cannot enter, and the verifier replays every
  fire lag through an explicit date join against the Stage 3 `_lag1..3`
  columns (0 mismatches).
* **This is not a forecast.** A same-day regression answers "how much does
  PM2.5 move with fires and weather on the same day", not "what will tomorrow
  be". It is reported as a descriptive association; the two operational
  scenarios stay in Stage 5.
* **Feature set and reason for each term.**
  * `fires_total_300km` lag 0-3: SPEC's total-fire measure. Lag 0 is the
    same-day detection count; lags 1-3 allow a transport delay of up to three
    days. The four lags are used as a block because neighbouring daily counts
    are strongly correlated (pooled VIF 4.6-7.4 for total, 2.0-2.6 for
    upwind); individual lag coefficients are not interpreted, the block's
    incremental R2 is.
  * `fires_upwind_300km` lag 0-3: the wind-relative variant built in D32.
    Fitted in a separate specification on identical rows, never together with
    total fires, so the two measures can be compared without splitting one
    collinear signal between them.
  * `wind_speed_mean_kmh`: ventilation/dilution; the expected sign is
    negative.
  * `temperature_mean_c`: a coarse boundary-layer/inversion proxy.
  * `rh_mean_pct`: hygroscopic growth and moisture regime.
  * `precip_sum_mm`: wet deposition.
  * `wind_sin` / `wind_cos`: the daily vector-mean direction is circular; a
    linear compass angle in degrees is not interpretable (350 and 10 are 20
    degrees apart, not 340), so the direction enters as its sine and cosine.
    It is a control, not a variable we interpret.
  * 11 calendar-month dummies (January reference), in every specification
    including the weather-only one. Without them the fire coefficient largely
    measures "November"; with them it identifies within-month variation, which
    is the honest test of whether fires add information beyond the seasonal
    cycle. The cost is that temperature is collinear with the month dummies
    (max VIF 11.6-18.4); that is reported per term rather than avoided by
    dropping a term.
  * Excluded: PM10 (100% missing in Lucknow, 55.9% in Gurugram), NO2 (not in
    the SPEC regression request), PM2.5 lags (Stage 5), FRP (kept in the
    Parquet, not part of this specification).
* **Three specifications, identical rows.** `weather` = weather terms + month
  effects; `total` and `upwind` add one fire block each. The complete-case
  mask is the union of their requirements, so delta R2 is measured on the same
  city-days within a scope.
* **Levels, not logs.** Fire counts are zero-inflated and heavy-tailed and
  PM2.5 is right-skewed. A log or log1p model would change the estimand and
  the SPEC asks for a linear regression, so levels OLS is used and the
  resulting skew, heteroscedasticity and influential points are reported
  (D38, LIMITATIONS) instead of being transformed away.
* **Split and completeness.** Target-date years 2015-2018 fit, 2019-2020
  evaluate, the same boundary Stage 5 will use. Rows are complete cases for
  the outcome, weather, wind and fire lag 0-3; PM2.5 is never imputed and
  there is no row weighting. Per-city fit samples start when that city's AQI
  record starts (Gurugram 2016, Amritsar/Jaipur 2017), which is why their
  train-year set is a subset of 2015-2018.
* **Estimation.** OLS by least squares; classical and HC1
  (heteroscedasticity-robust) standard errors; 95% intervals from the normal
  approximation (fit samples exceed 250 rows); VIF from the inverse predictor
  correlation matrix; no regularisation. Coefficients are conditional
  associations, not causal effects.

## D38 - Chandigarh coverage, the pooled model and residual uncertainty (2026-11-27)

* **Chandigarh has no training period.** Its AQI record starts 2019-09-02, so
  it contributes zero rows to 2015-2018. Its three models are fitted and
  scored in-sample on the 289 available days, labelled `split =
  in_sample_only`, `eval_sample = fit`, with empty test metrics. Its R2 is not
  comparable with the held-out values of the other cities and is marked with
  an asterisk in the figure.
* **The pooled model covers the five cities with a training period** (Delhi,
  Gurugram, Amritsar, Jaipur, Lucknow): 7,631 complete rows, 4,899 fit and
  2,732 test. City dummies are estimated on the fit sample, so a city with no
  training rows cannot enter; giving Chandigarh the Delhi intercept would
  silently misstate the pooled comparison. The model has common slopes and
  additive city intercepts, unweighted rows, no interactions and no
  city-specific slopes - a comparison summary, not a multilevel model.
* **Residual behaviour is reported, not assumed away.** Held-out residuals
  have lag-1 autocorrelation 0.60-0.76 (pooled upwind 0.74) and
  corr(|residual|, fitted) 0.44-0.63, with skew 1.0-2.1 for most cities. HC1
  corrects heteroscedasticity only, not autocorrelation, so the coefficient
  intervals are optimistic; no HAC estimator is added (that would be a new
  dependency or a bespoke implementation beyond this checkpoint). The
  intervals are used to describe precision, not to declare significance
  thresholds.
* **Negative held-out R2 is published as measured.** The 2019-2020 level is
  lower than the 2015-2018 fit (mean test residual -10.9 to -49.9 ug/m3, all
  negative), so Gurugram, Amritsar and Jaipur score below zero out of sample
  even though their fit R2 is positive. RMSE can fall from fit to test while
  R2 turns negative because the test variance is smaller. This is evidence of
  a level shift between the periods, and the reason a levels association model
  must not be presented as an operational forecaster; Stage 5 needs its own
  baselines and evaluation.

## D39 - City-month clustering: unit, coverage rule, features and K choice (2026-11-27)

Checkpoint 4 clusters the months themselves, not the days; the measured
profiles are reported as descriptive similarity, nothing more.

* **Unit.** One row per city x calendar month over 2015-01..2020-12: 432
  city-months from 13,152 city-days. A month is analysed when PM2.5 was
  observed on at least 20 of its days (259 months); the other 173 are excluded
  and published with a reason (155 had no PM2.5 observation at all, 18 had
  too few days). Twenty days follows Checkpoint 1's "a monthly mean needs most
  of its days" and keeps every analysed month at 21-31 observed days.
* **Aggregation.** Fire and weather are averaged (or summed, for
  precipitation) over every day of the month, because those archives are
  complete: a zero fire count is a measured zero, and the weather grid has a
  value for every day. PM2.5 is averaged over the observed days only. A
  missing PM2.5 reading never contributes a zero and nothing is interpolated;
  the verifier rebuilds every monthly mean from the daily table and compares
  the observed-day counts.
* **Features (seven, all measured).** Monthly mean PM2.5; log1p of mean daily
  total detections within 300 km; log1p of mean daily upwind detections
  (+/-45 deg); mean temperature, relative humidity and wind speed; monthly
  precipitation total. The two fire features are log-transformed because the
  daily counts are zero-inflated and span two orders of magnitude
  (monsoon-cluster months mean 6.2 detections/day, winter-cluster months
  246.5), and untransformed z-scores would let a few months dictate the
  partition.
* **Scaling.** Spark MLlib `StandardScaler(withMean=True, withStd=True)`
  fitted on the analysed city-months. MLlib divides by the sample standard
  deviation (n-1); the verifier checks the recorded means and sample stds and
  reproduces every published z-score from them.
* **K is chosen by a stated rule, not by preference.** K=2..8 are fitted with
  seed 42 (`k-means||` init, maxIter 100, tol 1e-6). The chosen K is the one
  with the highest mean silhouette (ClusteringEvaluator, squared Euclidean)
  among K whose smallest cluster holds at least 5% of the months, so a
  partition cannot win by shedding a handful of months. K=8 fails that test
  (smallest cluster 8/259 = 3.1%); K=3 wins with silhouette 0.4958 (K=2
  0.3778, K=4 0.4385, K=5 0.4466). WSS is published alongside as the elbow
  evidence.
* **Labels come after the centres.** Clusters are ordered by measured mean
  PM2.5 and labelled monsoon / pre-monsoon / winter only after inspecting the
  fitted centres. A signature guard aborts the run if the lowest-PM cluster
  no longer has the highest precipitation and humidity and the lowest fire
  count, or the highest-PM cluster the lowest temperature and the highest fire
  count, so a changed input cannot keep a stale label.

## D40 - Clustering sensitivity, the seasonal partition and what it does not say (2026-11-27)

* **The partition is essentially seasonal, and four variants test that.**
  Re-running the pipeline under a 10-day coverage rule (268 months), 5th/95th
  percentile winsorising, and with Chandigarh dropped (250 months) keeps K=3
  and agrees almost completely with the primary assignment: adjusted Rand
  index 0.9473, 0.9706 and 0.9396; the largest matched centre shift is 0.17 z
  units or less, and silhouette stays in 0.494-0.507. Those conclusions do not
  depend on the coverage threshold, on extreme months, or on Chandigarh.
* **The season-free variant is a different partition, and that is the
  informative result.** Subtracting the all-city calendar-month mean from
  every feature removes the seasonal cycle; the scan then prefers K=2 (0.3494)
  and the K=3 refit (silhouette 0.3474) agrees with the primary partition at
  ARI 0.0023 with a 1.95-z centre shift. Within-season variation in these seven
  features does not reproduce the seasonal split, so the clusters describe the
  seasonal regime rather than a finer structure. The anomaly clusters are
  published (K=3: 42-113 months) but are not given descriptive season labels.
* **Chandigarh contributes nine months only** (2019-10..2020-06) and no
  training period, as in D38. It is kept because the SPEC's city set includes
  it, and `exclude_chandigarh` shows its removal does not change the
  partition; its own cluster frequencies are too small to interpret.
* **Pooled z-scores compare months across cities.** Standardising on the pooled
  distribution means a clean month in a high-pollution city can sit in a
  higher cluster than a dirty month in a clean city; the clustering groups
  measured profile similarity, not city-specific anomaly. The seasonal-anomaly
  variant is the explicit check on that choice.
* **Similarity is not cause.** These clusters group months with similar
  measured PM2.5, fire and weather; they do not show that fires or weather
  caused the levels, and they are not used for forecasting. The CPCB
  60 ug/m3 standard is drawn on the scatter figure as an external reference
  only.

## D41 - Prescriptive unit, thresholds, scores and priority classes (2026-11-27)

* **The unit and the coverage rule are the checkpoint-4 ones, deliberately.**
  Priorities are city x calendar month from `city_daily_features_all_types`:
  432 city-months, 259 analysed (PM2.5 observed on >= 20 days), 173 excluded
  (155 with no PM2.5 at all, 18 below 20 days). A month's PM2.5 mean uses
  observed days only; missing values are never treated as zero and nothing is
  imputed. Fire and weather aggregates use every day of the month because those
  archives are complete. Because the analysed set equals the checkpoint-4 set,
  city burden and fire exposure can be compared with the clustering profiles
  without re-selecting rows.
* **Thresholds come from the analysed months, separately for each indicator.**
  "High" is the 75th percentile of the 259 monthly values: PM2.5 124.4173
  ug/m3, total fires 126.9581 detections/day, upwind fires 33.8887/day
  (numpy linear quantile; 65 months per indicator by construction). P75 is the
  smallest round upper-quartile cut and leaves enough months per city to rank
  periods; P90 and the pooled median are kept as sensitivity, not as primary
  definitions. The only external threshold is the CPCB 24-hour standard
  (60 ug/m3, from config), used only to count exceedance days - it plays no
  part in the high/low flags.
* **Scores are 0-100 rescalings, not ranks.** Each month's PM2.5, total-fire
  and upwind-fire indicator is rescaled linearly between the 5th and 95th
  percentiles of the analysed months and clipped; a city's aggregates are
  rescaled between the smallest and largest observed city value. Rank
  percentiles were tried first and abandoned because six cities collapse to
  ties (Delhi, Gurugram and Amritsar all scored exactly 75.0); the rescaled
  versions keep the same order but resolve differences. combined_score is the
  mean of the PM2.5 and total-fire scores; combined_score_upwind repeats the
  calculation with the upwind-fire score. Both are published, and the
  PM2.5/fire split is 50/50 by choice, documented so a reader can re-weight.
* **Upwind is not assumed to be the better indicator.** High-total-fire months
  contain high PM2.5 36.9% of the time versus 21.1% for other months; the
  upwind version gives 35.4% versus 21.6%. The two fire sets agree on 55 months
  (Jaccard 0.73), disagree on 10 months each way, and rank cities differently
  (Spearman 0.657). Every table publishes total and upwind separately.
* **Priority class fixes the flags first.** combined_both (21 months) >
  combined_total (3) > combined_upwind (2) > pollution_only (39) > fire_only
  (49) > none (145). Combined classes total 26 of 259 months.
* **A high-risk period is a run, not a list.** At least two consecutive
  analysed months flagged high-PM; an excluded month breaks the run, so no
  period bridges a missing PM2.5 record. 16 periods cover 60 of the 65 high
  months; 5 isolated high months are intentionally not turned into periods.
* **The peak window is derived, not assumed.** Calendar months whose pooled
  day-weighted PM2.5 is at or above the pooled analysed mean: January,
  February, October, November, December. This is what R6 uses for pre-season
  readiness timing, not a hardcoded Oct-Feb window.

## D42 - Prescriptive sensitivity, year stability and integrity limits (2026-11-27)

* **The priority classes survive P90, winsorising, the 10-day rule and
  dropping Chandigarh, but the ranking between cities is only partly stable.**
  At P90, 26 months are high (all inside the P75 set, Jaccard 0.40, 7 periods)
  and the city ordering by high-PM share is similar (Spearman 0.893).
  Winsorising monthly values at P5/P95 leaves city order at 0.886; the 10-day
  coverage rule (268 months, 67 high) keeps 96.9% of the primary flags and
  ranks cities the same way; removing Chandigarh gives 0.90 with Delhi still
  first. What does move is the year-wise picture: 2016 has three rankable
  cities (Spearman 0.50 vs overall), 2017 has five (0.90, Gurugram first),
  2018 has five (0.50, Lucknow first), and 2019-2020 with full coverage give
  0.77 and 0.89 with Delhi first. Early-year rankings rest on Delhi, Gurugram
  and at most three other cities, so the burden order is a full-coverage
  result rather than a stable 2015-2020 fact.
* **Co-occurrence is real but modest, and the mismatch is the useful part.**
  24 of 65 high-total-fire months are high-PM; 41 are not. 39 months are
  high-PM with low fires (the monsoon cluster and winter inversion months),
  and 145 months are neither. The coldest quarter (10.2-18.4 C) carries a
  52.3% high-PM share and the driest quarter (0-5.4 mm) the same, while the
  driest-air quarter by RH (24.6-50.0%) carries only 7.7% - weather quartiles
  are marginal descriptions, heavily confounded with season, not interactions
  and not controls.
* **Periods with almost no high-fire months are evidence against a pure
  fire story.** Delhi 2015-01..2015-02 (mean 165.4 ug/m3) and Lucknow
  2019-11..2020-01 (154.2) contain zero or one high-fire month; Lucknow's
  five periods average 79-92 total detections/day, far below the 126.96
  threshold, yet rank 2-6 on PM2.5. Traffic, industry, residential combustion,
  meteorology and regional transport are named as alternative contributors
  because the data cannot separate them; the dataset has no source
  apportionment.
* **Recommendations are monitoring and planning steps, not effect claims.**
  R1-R6 repeat measured values and derive their targets from the published
  thresholds and city ranking; no row states an expected reduction, a
  percentage improvement or an experimental result. The verifier scans the
  wording for reduction/causal phrases and fails if any appear. Whether these
  actions would lower PM2.5 is untested by this project and is not claimed.

## D43 - Next-day forecasting datasets: target, feature sets and issue time (2026-11-27)

* **The target is observed PM2.5 on calendar day t+1, from the raw AQI
  column.** `target_pm25_ugm3` is the AQI table's `PM2.5` value dated t+1
  (shifted one row within each city on the complete daily grid), not the
  Stage 3 `pm25_ugm3` column. The two differ where Stage 3 masks an
  implausible value: the target therefore retains extreme observations (max
  949.99 ug/m3) that the feature table nulls, and no one-day shift can pull a
  target value into a predictor. Prediction day t, target day t+1 and
  `split` are stored on every row so the alignment is auditable.
* **D34's issue-time correction is materialised as two table families.**
  `operational` tables carry no day-t PM2.5/PM10/NO2  measurement and the
  persistence baseline is PM2.5(t-1); `after_publication` tables additionally
  keep PM2.5(t), PM10(t), NO2(t) and use PM2.5(t) as the persistence column,
  and are labelled conditional on day-t AQI being available before the
  forecast is issued. Both families use the same target definition and the
  same target-date split; a `common_row` flag marks the 7,795 rows eligible
  under both, so comparisons need not silently change the sample.
* **Six tables = informational basis x issue time x fire variant.** A
  (environmental) and B (environmental + fires) in both issue times, plus B
  repeated with the provisional `type == 0` fire filter (`_type0`). Within an
  issue time A and B have identical keys, and all_types and type0 have
  identical keys, so Stage 5 can attribute a difference to the predictors
  rather than to a different sample. Fire totals and upwind counts remain
  separate columns throughout; neither is treated as the better indicator.
* **Feature offsets are fixed and one-sided.** Day-0 predictors are weather
  (temperature, RH, wind speed, precipitation, wind vector strength, wind
  sin/cos), fires (total/upwind counts, FRP), calendar terms and, only in
  after-publication tables, the three day-t pollutants. Pollutant history is
  t-1, t-2, t-3, t-7 and PM10/NO2 at t-1; fire history is t-1 and t-3.
  Rolling means are strict and backward: `pm25_rolling_mean_7/14` cover
  t-7..t-1 and t-14..t-1 and are null unless every day in the window is
  observed; fire rolls 7/14 and upwind roll 7 follow the same rule. Wind
  direction is sin/cos of the day's vector mean, never a raw angle.
* **Eligibility is target availability plus a persistence value.** A row is
  kept only when the target is observed and the issue-time-appropriate
  PM2.5 history exists; nothing is imputed, interpolated or zero-filled, and
  warm-up rows that remain have null rolling features for the model layer to
  handle. 13,152 city-days yield 7,819 operational rows (5,230 no target,
  103 no PM2.5(t-1); the 6 prediction days at 2020-12-31 are inside the
  no-target count) and 7,857 after-publication rows (5,230 / 65, with the
  same 6). The extra 62 after-publication rows are days whose PM2.5(t) exists
  while PM2.5(t-1) does not.
* **The split follows the target year, not the row order.** Train is target
  year <= 2018, test 2019-2020; prediction day 2018-12-31 predicts
  2019-01-01 and is test. No row-wise sampling, no scaling or imputation is
  fitted anywhere, so there is nothing to leak through preprocessing.
* **The persistence baseline is a rule, not a fitted model.** Predicted
  PM2.5(t+1) = the issue-time PM2.5 value; every table stores the column and
  the summary stores n/MAE/RMSE/bias for all/train/test. Training a model is
  Checkpoint 7+ work and is not done here.

## D44 - Forecasting dataset sensitivity and integrity limits (2026-11-27)

* **The fire-type filter changes volume, not sample.** The provisional
  `type == 0` variant has 2,536,625 within-300-km detections and 920,866
  upwind against 2,570,821 / 930,089 for all types (1.3% and 1.0% fewer;
  summed FRP 15.32M vs 15.37M). Row sets are identical, so a future
  sensitivity run can isolate the filter's effect. The filter remains
  provisional (D5/D24) and is never described as verified.
* **Issue-time families differ only through PM2.5 history.** 7,795 rows are
  common (24 operational-only, 62 after-publication-only). Both tables keep
  the same target dates per row; the difference is which historical PM2.5
  value the persistence baseline may use.
* **Coverage is unequal by city and by month.** Operational rows: Delhi 2,003,
  Lucknow 1,895, Gurugram 1,477, Jaipur 1,095, Amritsar 1,065, Chandigarh 284.
  Chandigarh contributes test rows only (PM2.5 begins in 2019), and Lucknow
  and Delhi have the largest 2015 gaps, so the training sample is not a
  random subset of the calendar. Missing values stay null; PM10 is absent for
  Lucknow entirely (35.3% null lag after publication), and the 14-day PM2.5
  mean is null for 8.5% of after-publication rows by construction.
* **Persistence error is descriptive.** Operational MAE 31.8074 / RMSE
  59.9895 (train 36.9223 / 70.0219; test 23.64 / 38.9356); after publication
  24.522 / 50.531 (train 29.0574 / 60.1564; test 17.2381 / 29.0233). These
  numbers describe the baseline on the saved rows; they are not model
  performance and no model is trained in this checkpoint.
* **Earlier checkpoints are hash-pinned and the extra metrics section trips
  two verifier guards.** Checkpoints 1-5 match the checkpoint-4/5 snapshots
  (21 and 48 files, 3 and 4 metrics sections; zero mismatches). The clustering
  and prescriptive verifiers additionally assert that no later Stage 4
  metrics section exists; that guard now fails by design (29/30 and 38/39),
  every other check passes, and the clustering record was restored from its
  pinned checkpoint-4 copy. The prescriptive record has no pinned copy (an
  earlier rerun overwrote it) and now holds a fresh 38/39 run whose only
  failure is the same guard. This is a guard written before Checkpoint 6
  existed, not a regression in the earlier results.

## D45 - Stage 5 protocol: MLlib-only models, train-only preprocessing, fixed hyperparameters (2026-11-27)

* **Only PySpark MLlib is used.** `requirements.txt` has no scikit-learn and
  SPEC fixes PySpark as the stack, so persistence, Linear Regression,
  Random Forest and Gradient-Boosted Trees are all trained in MLlib on the
  six saved forecasting tables. No dependency was added, and no model reads
  raw data: every fit uses
  `data/processed/forecasting/<table>/City=<c>/data.parquet` exactly as
  written in Checkpoint 6.
* **Persistence is the published column, not a re-computation.** The
  `persistence_pred_pm25` column stored in each table (PM2.5(t-1) operational,
  PM2.5(t) after publication) is scored like any model, and the verifier
  re-derives it from the Stage 3 feature table and matches both the Checkpoint
  6 summary and the Stage 5 comparison table. This keeps D44's baseline
  numbers and Stage 5 on one definition.
* **Preprocessing is fit on the training rows only and is never refit.**
  For every predictor with nulls in train, the null is filled with that
  predictor's **training-row median** and a 0/1 `<name>__missing` companion
  is added; predictors that are null only in test would be rejected by an
  assertion, and none exist. Fire and FRP counts of zero stay zero (measured
  zero is preserved), PM2.5 nulls stay null until imputation, and the
  persistence-vs-model comparison always uses the same rows (`test_common`).
  Linear Regression consumes z-scores built from training mean and standard
  deviation (population sd; sd < 1e-12 replaced by 1); trees consume the
  imputed but unscaled columns, so no scaler can leak test information.
  There is no feature selection, no random split, no target or persistence
  column among the features, and the seed is fixed at 42.
* **Hyperparameters are fixed, not tuned on test.** LR: regParam 0, elasticNet
  0, intercept, normal-equation solver. RF: 150 trees, depth 8, minimum 5
  instances per node, sqrt feature subset, full subsampling. GBT: 100
  iterations, depth 3, step 0.05, minimum 5 instances per node, squared loss.
  Because nothing is tuned, a chronological validation split inside train
  would add numbers without changing a decision; it is documented as the
  step a tuning run would need (never the test years).
* **Predictions are stored at 0.0001 ug/m3.** The LR normal-equation solver
  differed in the last bits between two runs (~1e-13, multi-threaded BLAS
  reduction order). Rounding to four decimals is far below sensor or model
  precision, makes every stored metric and CSV byte-reproducible, and is
  applied before scoring, not only before writing.
* **Eighteen artifacts are saved and reload-probed.** Per table and model
  (`linear_regression`, `random_forest`, `gradient_boosting`) the MLlib writer
  output is kept under `models/forecasting/<table>/<model>/` and each is
  loaded back through its model class; all 18 reload. Model directories are
  not byte-comparable across runs (Spark embeds timestamps and UUIDs), so the
  determinism record covers the 28 result files instead, and the verifier
  checks the artifact inventory and hashes of the current run.

## D46 - Stage 5 measured results: what the models actually did (2026-11-27)

* **Operational primary results (test 2019-2020, 3,011 rows).** Persistence
  MAE 23.6400 / RMSE 38.9356 / R2 0.5282. Linear Regression 21.5523 / 33.0745
  / 0.6595 is the best operational model (8.8% lower MAE than persistence);
  Gradient-Boosted Trees 22.0942 / 33.1651 / 0.6577 and Random Forest 22.5836
  / 33.1820 / 0.6573 also beat persistence but by less. R2 is positive for
  every operational model, and the PM2.5 history that drives it is
  admissible at issue time t-1.
* **After publication is a conditional result and is reported apart.** With
  PM2.5(t) available, persistence is much stronger (MAE 17.2381): in
  scenario A Linear Regression edges it by 0.7% (17.1187), while in scenario
  B it is 0.2% worse (17.2703) and Random Forest (19.5542) and GBT (17.7523)
  are clearly worse on MAE while having lower RMSE (28.7/27.7 vs 29.0) and
  higher R2 (0.743/0.761 vs 0.738). MAE and RMSE disagree because the trees
  avoid the largest misses but add small errors on ordinary days. Neither
  table's numbers are compared with the operational table; the
  after-publication verdict `tree_beats_persistence` is false.
* **Training performance overstates test performance.** GBT trains to R2
  0.691 and RF to 0.717 (operational A) but tests at 0.658/0.657; the drop is
  modest in R2 but the training MAE (28.75 GBT, 26.29 RF) comes from rows the
  models were fit on, and the test MAE only looks lower (22.09/22.58) because
  the target level fell. Training metrics are kept as diagnostics and no
  model is called successful because its training fit is high.
* **The test period is a different pollution regime.** Train target mean
  110.50 ug/m3 against test 70.59, so every model carries a positive test
  bias (LR +4.43, GBT +5.83, RF +8.90 operational A): trained on a dirtier
  era, they overpredict a cleaner one. Persistence wins the 0-30 band (MAE
  11.69 against 15.01 LR / 18.54 GBT / 21.84 RF) and the >250 band (90.97
  against 94.98 GBT / 97.67 RF / 113.40 LR on only 58 rows, where the level
  shift hurts most and the linear model amplifies its bias); every model wins
  60-90, 90-120 and 120-250, and only GBT edges 30-60 (14.11 vs 14.70), with
  LR and RF worse there. The 2020 test tail includes the COVID-19 downturn,
  which the models cannot know from features alone.
* **Fire features did not improve next-day PM2.5 overall.** On the same
  3,009 common test rows, adding the fire block (B vs A) raised MAE for every
  model: operational LR +0.18, GBT +0.28, RF +0.56; after publication +0.15,
  +0.17, +0.92. Type-0 filtering changes almost nothing (B vs B0 differs by
  0.002-0.12 MAE). Per city the fire block helps Delhi and Gurugram (GBT
  -0.98/-0.75, LR -0.07/+0.08) and Jaipur for LR (-0.68), and hurts Amritsar
  (+0.79 to +1.95) and Chandigarh (+1.38 to +3.04); the pooled result is what
  is reported.
* **Total fires dominate upwind fires in the learned models.** RF/GBT
  importance sums are higher for total than upwind fires (operational RF
  0.109 vs 0.033, GBT 0.087 vs 0.055). LR signs are mixed and unstable
  (fires_upwind +23.1 sd, fires_total -12.2 sd, frp_upwind -15.4 sd), which is
  collinearity between the fire aggregates, not evidence of an effect
  direction. Upwind features are not assumed to be better and are not
  interpreted causally; a low next-day importance is also expected because
  smoke transport and PM2.5 response lag longer than one day.
* **City-level validity is unequal.** Delhi, Gurugram, Lucknow and Amritsar
  improve under the trained models (e.g. LR 29.76/25.78/24.32/16.57 against
  persistence 35.56/30.01/28.82/17.66); Jaipur stays better under persistence
  (11.57 vs 13.14 best model). Chandigarh has 284 test rows and zero training
  rows, so its only "model" numbers come from a pooled model that never saw
  the city (bias +8.61 LR to +14.84 RF against persistence MAE 12.92).
  Chandigarh is reported as a limitation, never as a Chandigarh-specific
  trained model.
* **Issue time moves the baseline, not the comparison.** On the 548 rows per
  city that both issue times share, after-publication MAE is 4.5-4.9 lower
  for every model, but that is the value of knowing today's PM2.5, not a
  forecast improvement; operational numbers remain the headline.
* **Verification.** The independent verifier (no producer imports) passes
  128/128: split boundaries, target alignment, predictor sets, train-only
  preprocessing and medians, leakage checks, all metrics recomputed from the
  stored predictions, persistence vs the published column, per-city counts
  and Chandigarh status, artifacts and hashes, and unchanged earlier input
  hashes. The earlier Stage 2-4 verifiers were re-run for information:
  Stage 2 10/10, Stage 3 48/48, descriptive 23/23, correlation 15/15,
  regression 25/25, clustering 28/30, prescriptive 37/39, Stage 4 forecasting
  212/213. The clustering failures are the future-section guard plus its
  "checkpoint 1-3 records unchanged" hash guard; prescriptive fails the same
  future-section guard plus its "checkpoint 1-4 records unchanged" hash guard;
  Stage 4 forecasting fails only its 44-file records-unchanged guard. The
  hash guards trip because the verifier writes fresh validation records
  earlier in the same sequence; no data, feature, model or metric check
  failed. Records were restored byte-for-byte from
  `results/__pre_stage5_verifier_backup` (which matches the Stage 5 input
  snapshot): clustering 30/30, prescriptive 38/39 (the checkpoint-6 run; no
  39/39 copy exists), Stage 4 forecasting 213/213. The Stage 5 verifier was
  re-run to 128/128 afterwards and no historical record was edited to look
  green.

## D47 - Stage 6 protocol: a fair Spark-vs-pandas experiment on real Airtrace data (2026-11-27)

**Why this benchmark exists.** The project uses Spark for the ETL and modelling
stages because the brief asks for a big-data architecture, not because the
selected Airtrace extract is too large for one machine. Stage 6 therefore
measures the actual trade-off instead of asserting one. All inputs are the
real Stage 2/3/4 Parquet tables; no synthetic rows, no generated data and no
cluster were used. This benchmark runs in **local[4]** Spark mode on one
Windows 11 laptop, so every conclusion is a single-node conclusion.

**Fixed environment (measured, `results/benchmark/environment.json`).**
Windows 11 10.0.26300, Intel i3-1125G4 (8 logical CPUs), 8,316,030,976 bytes
(7.75 GiB) RAM, Python 3.14.6, pandas 3.1.1, NumPy 2.5.4, pyarrow 26.0.1,
PySpark 4.3.0, OpenJDK 25.0.5, Spark master `local[4]`,
`spark.driver.memory=4g`, `spark.sql.shuffle.partitions=8`, UTC session
timezone, Spark UI disabled. `psutil` is not installed; memory is read with
pandas/ctypes and JVM runtime counters.

**Real inputs (all rows used; `results/benchmark/summary.json`).**

| dataset | rows | what it is |
|---|---:|---|
| fires_all | 1,246,402 | Stage 2 FIRMS detections, 2015-2020 |
| aqi_all | 8,336 | Stage 2 city-day AQI, six cities |
| weather_all | 315,648 | Stage 2 city-hour weather |
| features_all | 13,152 | Stage 3 city-day feature table |
| forecasting_a_operational | 7,819 | Stage 4 operational forecasting dataset |

**Protocol.** Five experiment families: (1) full-column Parquet read of each
table; (2) four aggregations (fires by date, AQI city-month, weather
city-day, features city-month); (3) two filters (2019 fires with FRP >= 1;
winter PM2.5 exceedance days with wind < 10 km/h); (4) an inner join of
weather city-day and AQI city-day; (5) the scaling job: read a 2015-onward
fire slice, keep detections within 300 km of the six cities with the IUGG
mean-Earth-radius haversine, and aggregate city-day counts and FRP. Slices are
1, 3, 5 and 6 years (166,491 to 1,246,260 rows).

Every task is executed by both frameworks on the same rows, columns and
dtypes. Each task gets one untimed cold run, one untimed warm-up, then three
timed runs; medians, minima and maxima are saved. Spark transformations are
always ended by an action (count, aggregation, `toPandas`, or a coalesced
write) **inside** the timed region, because a Spark DataFrame is lazy. Read
and scaling tasks read Parquet in both frameworks on every repetition; only
pure-compute and write tasks use in-memory inputs, and then both frameworks
are memory-resident (pandas tables loaded, Spark `.cache()`/`persist()`).
Spark is never compared warm-cached against an uncached pandas run.

**Correctness before speed.** 18 checkpoint pairs are written as real CSVs
(`data/benchmark/checkpoints/`): four scaling slices, four aggregations, two
filters, the join, six CSV/Parquet scalars and the Delhi partition read. The
producer compares the pandas and Spark checkpoint rows, columns, null
positions, dates, strings and numbers (absolute tolerance 1e-6, relative
1e-9) and refuses to continue on a mismatch. All 18 pairs passed with
`numeric_max_abs_diff = 0.0`.

**CSV vs Parquet.** Derived copies are written to the dedicated
`data/benchmark/formats/` and `formats_spark/` trees; no Stage 2/3 Parquet is
overwritten. Three real tables are compared: 2019 fires (202,466 rows x 18
columns), AQI (8,336 x 18) and features (13,152 x 45). Pandas writes both
formats; Spark writes coalesced single-file outputs. CSV read-back uses an
explicit dtype/date schema derived from Parquet, because CSV alone stores no
types. Parquet copies use microsecond timestamps because Spark 4.3 cannot read
`TIMESTAMP(NANOS)`; the source timestamps have whole-second resolution, so no
value is truncated. Read quality checks row/column counts, null positions,
numbers, dates, booleans and strings.

**Partitioning.** The features table is written a second time as
`partitionBy("City")` (24 part files, 6 City folders) and once unpartitioned
(1 file), then read with no filter and with `City == Delhi` by both
frameworks. CSV cannot prune and is read in full then filtered.

**Memory.** pandas memory is `memory_usage(deep=True)` plus the Python process
working set; Spark memory is JVM heap after persist plus the `java.exe`
working set. These are snapshots/lifetime peaks, not sampled peaks, and are
reported as such.

**Safety and reproducibility.** 3,140 earlier raw/processed/model/result files
are SHA-256 hashed before and after; the run aborts if any changed, and none
did. Two complete benchmark runs were executed; the independent comparator
(`scripts/compare_stage6_runs.py`) confirms identical inputs, checkpoint
values, equivalence/quality results, file sizes, row counts and
measured-faster directions (17/17), while timing medians legitimately moved.
The independent verifier (`scripts/verify_stage6_benchmark.py`) imports nothing
from `src` and passed 189/189 checks on the final run.

## D48 - Stage 6 measured results: pandas was faster on this laptop and data (2026-11-27)

The complete tables are `results/benchmark.csv`,
`results/benchmark/benchmark_scaling.csv`,
`results/benchmark/csv_vs_parquet.csv`,
`results/benchmark/csv_vs_parquet_quality.csv` and
`results/benchmark/memory.csv`. The values below are the final run; the
previous full run is retained in
`results/benchmark/determinism/run_2026-11-27_231225/`.

**Reads (median of 3 timed runs, seconds).** pandas is faster for every table:

| dataset | pandas | Spark | pandas/Spark |
|---|---:|---:|---:|
| fires_all (1,246,402 rows) | 0.567 | 1.904 | 0.298 |
| weather_all (315,648) | 0.133 | 0.488 | 0.273 |
| aqi_all (8,336) | 0.034 | 0.377 | 0.089 |
| features_all (13,152) | 0.089 | 0.523 | 0.170 |
| forecasting_a_operational (7,819) | 0.010 | 0.336 | 0.030 |

**Compute (median, seconds; both inputs resident).** pandas 0.045 vs Spark
0.373 for fires-by-date, 0.009 vs 0.186 for AQI city-month, 0.054 vs 0.256 for
weather city-day, 0.009 vs 0.266 for features city-month. Filters: 0.043 vs
0.185 (fires) and 0.002 vs 0.130 (winter exceedance). The inner join is 0.011
vs 0.161. No measured compute task was faster in Spark.

**Scaling job (the SPEC's headline experiment).**

| slice | fire rows | pandas median | Spark median | output rows | pandas/Spark |
|---|---:|---:|---:|---:|---:|
| 2015 | 166,491 | 0.335 s | 5.273 s | 2,002 | 0.063 |
| 2015-2017 | 638,216 | 0.649 s | 5.319 s | 6,056 | 0.122 |
| 2015-2019 | 1,057,316 | 0.919 s | 5.462 s | 10,038 | 0.168 |
| 2015-2020 | 1,246,260 | 1.141 s | 5.552 s | 12,042 | 0.205 |

pandas grows with the slice (0.335 to 1.141 s); Spark stays near a 5.3-5.6 s
floor. The ratio therefore improves toward pandas' disadvantage, but **no
crossover occurred**: pandas was still 4.9x faster at the largest real slice.
The flat Spark curve is the signature of fixed overhead (planning, task
scheduling, JVM, `toPandas`), not of parallel speed-up.
`results/figures/stage6_benchmark_time_vs_size.png` plots these medians with
min-max bars.

**CSV vs Parquet (real files).**

| table | CSV bytes | Parquet bytes (pandas writer) | reduction |
|---|---:|---:|---:|
| fires_2019 | 26,396,763 | 6,128,974 | 76.8% |
| aqi_all | 894,395 | 355,392 | 60.3% |
| features_all | 4,688,941 | 1,810,634 | 61.4% |

Spark's coalesced Parquet files are slightly smaller again (5,756,338;
344,414; 1,652,934 bytes), while the CSV byte counts match the pandas writer
except for a 7-byte difference on features. Read and write times are mixed,
so no blanket "Parquet is always faster" claim is made:

- fires 2019: pandas CSV write 2.433 s vs Parquet 0.270 s; pandas CSV read
  0.302 s vs Parquet 0.052 s. Spark CSV write 1.533 s vs Parquet 1.109 s;
  Spark CSV read 0.348 s vs Parquet 0.157 s.
- AQI: pandas CSV/Parquet write 0.088/0.018 s and read 0.014/0.010 s; Spark
  write 0.348/0.354 s and read 0.107/0.142 s (the tiny CSV is not slower to
  read in Spark here).
- features: pandas write 0.326/0.055 s and read 0.055/0.013 s; Spark write
  0.447/0.497 s and read 0.140/0.142 s.

Quality is exact: all three tables have equal CSV/Parquet row and column
counts, zero null-position mismatches, zero date/string/boolean mismatches,
and `numeric_max_abs_diff = 0.0`. An earlier run showed a 3e-13 sum
difference between a Spark CSV read and the pandas-written Parquet, which is
floating-point addition order, not data loss.

**Partitioning at this size is a cost, not a win.** The partitioned features
copy is 2,266,071 bytes in 24 files versus 1,652,934 bytes in one file (CSV:
4,688,941). pandas reads all rows in 0.0126 s (partitioned) vs 0.0053 s
(unpartitioned) and Delhi-only in 0.0085 vs 0.0058 s; Spark reads 0.222 vs
0.190 s (all) and 0.201 vs 0.126 s (Delhi). With 13,152 rows and six cities,
the per-file overhead and the extra files dominate; a City filter cannot pay
for 37% more bytes at this scale.

**Memory is reported but not used to rank the frameworks.** For the fires
read, pandas deep bytes are 266.7 MB and the Python process working set is
841.9 MB; Spark's JVM heap after persist is 187.3 MB and `java.exe` working
set 1.186 GB (lifetime peak 1.355 GB, heap max 4 GiB). The Spark heap
snapshot is GC-dependent: the same fires read reported 187 MB after persist in
the final run and 430 MB in the previous run; the final read snapshots span
187-596 MB. The pandas process peak is a lifetime peak that also includes
earlier reads. These are therefore bounds/indicators, not controlled
peak-memory measurements.

**Conclusion supported by the data.** On this 8 GB, 8-thread laptop, with
these real extracts and local[4] Spark, pandas is faster for every measured
operation, Parquet is 2.5-4.3x smaller than CSV, and partitioning costs more
than it saves at 13k rows. The benchmark does **not** show that Spark is
generally slower, and it does not measure cluster, distributed-memory or
larger-than-RAM behaviour. It does show the fixed-overhead regime where a
single-node Spark session is the wrong tool.

## D49 - Viva-ready explanation of the Stage 6 concepts (2026-11-27)

- **Why use Spark at all if pandas wins here?** The project is a big-data
  architecture exercise; Stage 2/3 use Spark so the same code can run on a
  cluster and on files larger than one machine's RAM. Stage 6 measures the
  price of that choice on the actual small extract. Both statements are true:
  Spark is the architecture, pandas is faster at this size.
- **Spark vs pandas.** pandas is eager, single-process, in-memory and uses
  vectorized C/NumPy kernels. Spark is lazy and distributed: a DataFrame is a
  plan over partitions; an action triggers Catalyst optimization, scheduling
  and JVM execution.
- **Distributed processing.** Spark splits data into partitions and runs tasks
  on executors. Here `local[4]` runs four task slots inside one JVM on one
  machine - thread-level parallelism, not a cluster and not distributed
  memory. No HDFS, no network shuffle across hosts.
- **Lazy evaluation.** `read`, `filter`, `groupBy` and `join` only build a
  lineage graph. `count`, `agg`, `toPandas` and `write` are actions. Timed
  Spark regions include the action, otherwise they would time planning only.
- **Spark DataFrame.** A schema-aware table (names and types) optimized by
  Catalyst and executed by Tungsten; it is not a pandas DataFrame and moving
  results to Python (`toPandas`) costs serialization.
- **Why Parquet?** Columnar storage, compression, embedded schema and
  statistics. CSV must store every value as text and loses dtypes; the
  benchmark re-read CSV with an explicit schema derived from Parquet. Measured
  size reductions: 76.8% (fires), 60.3% (AQI), 61.4% (features).
- **Why partitioning?** `partitionBy("City")` gives one folder per city so a
  selective filter can skip files (partition pruning). At 13,152 rows the 24
  small files and their metadata cost more than the pruning saves; at much
  larger scale the trade-off can reverse.
- **Why is Spark slower on small data?** Fixed costs dominate: JVM start and
  JIT, Catalyst planning, DAG scheduling, task launch, shuffle setup and
  Python/JVM serialization. A trivial Spark job still costs roughly 0.1-0.5 s
  here, and the scaling job about 5.3 s, while the whole 1.25M-row pandas job
  is about 1.1 s. The data already fits in RAM, so Spark's scale-out design
  has nothing to exploit.
- **Hardware and caching.** The OS page cache was not purged (no admin), so
  "cold" means first-in-process, not disk-cold. Warm runs benefit both
  frameworks. The laptop has 8 GB RAM and background applications; run-to-run
  medians moved (for example the 1-year Spark scaling median was 7.79 s in one
  run and 5.27 s in the next; the largest slice was 5.98 s vs 5.55 s), so
  direction and order of magnitude are more robust than exact ratios.
- **What the benchmark proves.** For these real tables on this machine:
  pandas is faster for read/aggregate/filter/join/scaling, Parquet is much
  smaller than CSV, CSV round-trips need an explicit schema, and partitioning
  is overhead at 13k rows.
- **What it does not prove.** That Spark is slower in general; cluster or
  distributed speed-up; behaviour beyond 1.25M fire rows or 8 GB RAM; fault
  tolerance; production latency; or any causal air-quality claim. It is not a
  TPC benchmark and has no confidence intervals.
- **Boundary.** Stage 6 measured performance only. It did not modify raw
  data, Stage 2/3 Parquet, forecasting datasets, model artifacts or previous
  results. Stage 7 (dashboard) requires explicit approval.

## D50 - Stage 7 read-only dashboard architecture and evidence boundaries (2026-11-27)

**Decision.** Stage 7 is a presentation/integration layer over the approved
Stage 2-6 outputs, not a new analysis stage. `app/dashboard.py` exposes exactly
the eight approved pages through sidebar radio navigation. Shared settings,
formatting, geometry, cached loaders and theme code live under
`app/airtrace/`; each page has one renderer under `app/airtrace/pages/`.

**Why this architecture**

- **The saved artifacts remain the source of truth.** Recomputing a producer or
  loading a Spark MLlib model in the browser path would make ordinary page
  loads slow, introduce new runtime failures and weaken the Stage 1-6
  preservation guarantee. The dashboard therefore reads the saved Parquet,
  CSV and JSON outputs only.
- **Streamlit caching is appropriate because those outputs are immutable during
  Stage 7.** `st.cache_data` avoids repeated CSV/JSON/Parquet decoding while
  preserving values and nulls. Fire queries use the Arrow dataset API with
  partition pruning and column projection instead of a Spark session.
- **A single entry point with eight renderers is enough.** It gives the viva a
  deterministic navigation order and keeps page-specific filters and charts
  isolated without adding a web framework, database or backend service.
- **Shared geometry prevents silent divergence from Stage 3.** The dashboard
  uses the same 6371.0088 km mean Earth radius, 300 km city disk, initial
  city-to-fire bearing, circular angular difference and +/-45 degree tolerance.
  Production classification uses wind at the detection hour. The daily
  vector-mean cone is labelled illustrative and is not used for the stored
  reconciliation.
- **Responsive Plotly charts need explicit layout budgets.** Long Indian place
  names, dates and benchmark case labels do not fit default margins. The
  approved layouts use fitted map bounds, horizontal bars for long categories,
  configured margins and bounded log axes rather than shrinking labels to
  unreadable sizes.

**Missing data and interpretation**

- PM2.5 nulls remain null: no zero-fill, interpolation or connected gap.
  Heatmap blanks mean no observation, not clean air.
- FIRMS rows are called detections throughout; they are not confirmed
  individual farm fires. Upwind classification is a geometric screen, not
  proof that a detection caused a city's PM2.5.
- Scenario A (no fire predictors) and Scenario B (fire predictors) remain
  distinct. Operational and after-publication issue times are separate saved
  tables and separate labels; day-t PM2.5 is never silently used in an
  operational view.
- Chandigarh has no training rows, so the prediction page discloses that its
  values come from the pooled model. The type-0 fire variant remains
  provisional.
- Prescriptive outputs retain their rule-based priority meaning and make no
  intervention-effect claim. Benchmark conclusions remain specific to one
  laptop using Spark `local[4]`.

**Empty states and verification**

Every filter-dependent page must handle a legitimate empty result without a
traceback, fabricated value or implied zero. In particular, a real
zero-detection day displays all count categories as zero while missing PM2.5
remains missing. The dashboard's verifier exercises these states in memory;
it does not alter source files to manufacture an empty project.

Browser evidence is accepted only after a complete Streamlit render. The page
header and final source caption carry the same render ID, the expected source
caption is present, Plotly SVG labels are within their chart bounds, no
exception is visible and the running indicator has cleared. This avoids
capturing a new page heading above the previous page's body during Streamlit's
incremental update.

The independent final verifier passed **12/12 checks** and the real-browser run
passed all eight pages plus three filter interactions at 1440x1000. The
pre-Stage-7 manifest covers **5,292 files**; the final check found none changed
or missing. Evidence is in `results/stage7_validation.json`,
`results/stage7_browser_validation.json` and `results/stage7_screenshots/`.

**Boundary.** Stage 7 does not add analysis, retraining, tuning, deployment,
live data ingestion or a Stage 8 workflow. Those require separate approval.

---

## Stage 8 — final documentation, reproducibility and closeout

**D51 — Preserve the approved evidence; make documentation match it.** The user
approved Stage 8 on 2026-11-27 and asked for closeout without rebuilding the
dashboard, retraining models or repeating completed stages. The decision was to
treat Stages 1-7 as immutable analytical evidence, update documentation only,
run existing independent verifiers, and archive fresh evidence separately.

* A pre-audit SHA-256 inventory recorded 5,688 project files. Documentation was
  allowed to change; raw data, processed Parquet, models, analytical outputs,
  application code, scripts and screenshots were protected.
* Canonical validation records were backed up before verifier execution and
  restored after it. Fresh runs were archived in `results/stage8_audit/` rather
  than overwriting closeout records. The Stage 7 preservation manifest was not
  rewritten.
* Fresh verifier results are reported exactly: Stage 2 10/10, Stage 3 48/48,
  Stage 4 descriptive 23/23, correlation 15/15, regression 25/25, forecasting
  213/213, Stage 5 128/128, Stage 7 12/12 and environment count/Parquet tests all
  exited 0. Stage 4 clustering exited 1 at 29/30 and prescriptive exited 1 at
  38/39 because their exact-section guards still forbid later-stage sections;
  all analytical checks in those runs passed. Stage 6 exited 1 at 188/189 because
  its earlier-hash guard did not skip later Stage 7/8 paths. Independent
  diagnosis found 299 changed paths, all later evidence, and zero protected
  analytical changes. These failures are disclosed, not silently waived.
* A temporary evidence wrapper mistakenly moved four canonical audit copies
  while moving generated backups because it did not exclude the audit tree.
  Recovery used unchanged originals after hash verification, restored all 36
  canonical copies and retained the 17 mistaken duplicates under
  `wrapper_failure_artifacts/`. The audit script's directory exclusion was
  corrected; only the newly created Stage 8 script hash was rebased, with zero
  pre-existing files rebased.
* Documentation uses measured CSV/JSON/Parquet results and explicitly labels
  descriptive, interpreted, pooled-model and not-performed statements. The old
  Windows Hadoop blocker is retained as history because Spark file I/O now
  passes. `RESULTS_SUMMARY.md` is a one-page, resume-safe summary of saved
  results, not a new analysis.

**Boundary.** Stage 8 does not create new scientific evidence or approve future
analysis. Any new data collection, radius/angle sensitivity study,
station-level robustness analysis, model tuning, model replacement or live
service remains outside this closeout and requires separate work.
