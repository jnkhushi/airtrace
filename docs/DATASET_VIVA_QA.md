# Dataset viva Q&A

Project-specific answers, with the numbers used in this project. "I don't
know" is stated where the source does not say. Tags: **VERIFIED** (read from
the source's own documentation or measured on disk), **INTERPRETED**
(reasoned from the data or convention), **UNKNOWN** (not documented anywhere
we could find).

## Provenance and licensing

**Q1. Where did the air-quality data come from?**
Kaggle dataset "Air Quality Data in India (2015-2020)", dataset id 630055,
version 12, compiled by Kaggle user Vopani (profile `rohanrao`). The
underlying measurements are published by the Central Pollution Control Board
(CPCB), Government of India. **VERIFIED** from the dataset page.

**Q2. How do you know the version and publication date?**
The dataset page carries embedded JSON-LD: `dateModified`
`2020-07-28T12:33:10Z`, version 12. The zip members carry the same build date
(2020-07-28 12:33-12:34), which is consistent. **VERIFIED**.

**Q3. What licence applies, and can you prove it?**
CC0 1.0 Public Domain, read from the same JSON-LD (`license` field) on
2026-11-26. CC0 means no attribution is legally required, but this project
still credits CPCB, Kaggle and Vopani in the report. **VERIFIED**.

**Q4. When and how was it downloaded, and how do you know it is intact?**
2026-11-26 12:29 IST from the public endpoint
`https://www.kaggle.com/api/v1/datasets/download/rohanrao/air-quality-data-in-india`.
The zip is 76,469,579 bytes, SHA-256
`4ce4e048e6698b277b6d8f14d830c1f7434769416302dcdbab4f0826ee750ff9`, passes
`testzip()`, and all five extracted CSVs match their zip members by size and
CRC-32 (`EXTRACTED_MATCHES_ZIP=True`). Hashes are in
`results/data_audit_summary.json`. **VERIFIED**.

**Q5. Is the zip the original download or something you rebuilt?**
Original, untouched. It was never rewritten; extraction only reads it.
**VERIFIED**.

**Q6. What weather source and licence?**
Open-Meteo Historical Weather API
(`https://archive-api.open-meteo.com/v1/archive`), data CC-BY 4.0, free
endpoint for non-commercial use. Download 2026-11-26 12:35-12:36 IST.
**VERIFIED** from the Open-Meteo site/terms.

**Q7. What fire source and licence?**
NASA FIRMS, product VIIRS S-NPP 375 m standard processing
(`VIIRS_SNPP_SP`). NASA-led Earth science data are open (CC0-style); FIRMS
asks for citation. **VERIFIED** from NASA's data policy page.

**Q8. Did you fabricate or fill any data?**
No. There is no synthetic, random, dummy or hardcoded data anywhere. Missing
values stay null, and every expected dataset is now present and measured. The
downloader exits non-zero instead of writing placeholders, and the audit script
recomputes every published number from the files on disk. **VERIFIED** by
re-running `scripts/audit_data.py`.

## The AQI tables

**Q9. What are the five CSVs and their sizes?**
`city_day.csv` 2,574,056 B; `city_hour.csv` 65,648,581 B; `station_day.csv`
8,634,105 B; `station_hour.csv` 219,675,434 B; `stations.csv` 14,467 B. All
inside the 76.5 MB zip. **VERIFIED**.

**Q10. Why are there four time-series tables instead of one?**
They are the same station measurements at two spatial grains and two time
steps: station-hour (2,589,083 rows), station-day (108,035), city-hour
(707,875), city-day (29,531). The city tables are aggregates of the station
tables. Having all four lets you choose the grain you need. **VERIFIED**
(row counts); the aggregation rule is **UNKNOWN**.

**Q11. What is the difference between `city_day` and `station_day`?**
`station_day` is one CPCB station per row (`StationId`, `Date`); 110 stations
appear in the time series. `city_day` is one city per row (`City`, `Date`);
26 cities. A city row summarises several stations, but the dataset does not
say how (mean of stations? which stations? minimum valid hours?). **UNKNOWN**
for the rule; **VERIFIED** for counts.

**Q12. Which table does the pipeline use, and why?**
`city_day`, because the study unit is a city-day (smoke arrives over a city,
not at one instrument), it has the best temporal coverage, and the target
PM2.5 is already aggregated. Hourly tables are audited but not used.
`station_day` was **NOT PERFORMED** as a robustness analysis; the station files
are retained, but changing station mix and the unknown city aggregation remain
limitations.

**Q13. How many cities and what is the full time range?**
26 cities, 2015-01-01 to 2020-07-01, 29,531 city-day rows, 0 duplicate
(city, date) keys. **VERIFIED**.

**Q14. Are all cities present for all six years?**
No, and that matters. Delhi starts 2015-01-01; Gurugram 2015-11-27;
Lucknow 2015-01-01; Amritsar 2017-02-27; Jaipur 2017-06-14; Chandigarh
2019-09-02. The 26-city table in `docs/data_audit.md` shows the same spread
for every city (e.g. Aizawl only 113 rows). **VERIFIED**.

**Q15. What are the 16 columns?**
`City`, `Date`, `PM2.5`, `PM10`, `NO`, `NO2`, `NOx`, `NH3`, `CO`, `SO2`,
`O3`, `Benzene`, `Toluene`, `Xylene`, `AQI`, `AQI_Bucket`. Full definitions
are in `docs/DATA_DICTIONARY.md`.

**Q16. What units are the pollutants in?**
The CSVs do not state units. By CPCB reporting convention they are
micrograms per cubic metre (ug/m3) except CO, which is milligrams per cubic
metre. Range checks support this: PM2.5 max 949.99, PM10 max 1000.0, CO max
175.81. **INTERPRETED**; flagged as such in the dictionary.

**Q17. What is the difference between AQI and the pollutant columns?**
AQI is a unitless index; by CPCB methodology it is computed from pollutant
sub-indices with a maximum rule, while the pollutant columns are the raw
concentrations. That rule is **INTERPRETED** from the CPCB standard - the CSV
does not state how its AQI was computed. AQI_Bucket is the category label
derived from AQI. Neither AQI nor the bucket enters the model as a target or
feature.

**Q18. What are the AQI bucket counts?**
Moderate 8,829; Satisfactory 8,224; Poor 2,781; Very Poor 2,337; Good 1,341;
Severe 1,338 (non-null rows only, 4,681 rows have no AQI). **VERIFIED**.

**Q19. How much is missing in `city_day`?**
PM2.5 15.57%, PM10 37.72%, NO 12.13%, NO2 12.14%, NOx 14.17%, NH3 34.97%,
CO 6.97%, SO2 13.05%, O3 13.62%, Benzene 19.04%, Toluene 27.23%, Xylene
61.32%, AQI 15.85%. **VERIFIED**.

**Q20. Are there negative or impossible values?**
No negative concentrations. 543 rows have AQI > 500 (93 above 1000); AQI
outside the CPCB scale is treated as invalid. Zeros occur in NOx (740), CO
(2,328), Benzene (3,802), Toluene (2,861), Xylene (1,747) and are kept as
plausible sub-detection readings. PM2.5 and PM10 have no zeros.
**VERIFIED**.

**Q21. Why not use AQI as the target since it is precomputed?**
Because 543 of its values are outside the index scale and it has even more
missing values than PM2.5 (AQI 15.85% vs PM2.5 15.57%), so it adds no coverage.
PM2.5 is the physical quantity that smoke affects and is needed for the health
narrative. AQI is also a nonlinear transform of the pollutants, which would
distort a regression. **INTERPRETED**, decision D13.

**Q22. Where are the 543 implausible AQI rows concentrated?**
412 are in Ahmedabad; the six study cities contribute 89. This is one reason
Ahmedabad was not selected. **VERIFIED**.

**Q23. Why is 2020-07-01 the end of the data?**
That is where the compiler's dataset ends. It means the 2020 October-November
stubble season has fire data but no PM2.5 target in this dataset. This is a
real gap, documented in LIMITATIONS.md, not something filled. **VERIFIED**.

## Cities and coverage

**Q24. Why these six cities?**
Delhi (main receptor, best coverage), Gurugram (NCR, next to Delhi),
Amritsar (inside the Punjab source belt), Chandigarh (source-region capital,
limited coverage), Jaipur (comparison ~250 km SW of Delhi), Lucknow (eastern
comparison). The six sit on a west-to-east transect across the belt and give
two receptor cities, two source-region cities and two comparisons.

**Q25. Why were the other 20 cities rejected?**
Not all rejected as unusable: they were rejected as study sites. Mumbai
(61.0% PM2.5 missing), Jorapokhar (67.6%), Bengaluru (7.3% but far south) and
the rest are either far from the stubble belt or heavily gapped. They remain
in the audit table; none of their data is deleted.

**Q26. Is Chandigarh in the analysis?**
Yes, everywhere data exists (maps, seasonal cycles, test evaluation), but it
has no 2015-2018 rows, so it cannot contribute training rows. It has 304 daily
rows, 289 with PM2.5, all in 2019-2020. It is therefore "test only" for
predictive modelling; it is never silently dropped.

**Q27. What are the six-city totals?**
8,336 daily rows, 7,923 with PM2.5. Train (2015-2018): Delhi 1,461/1,459,
Gurugram 1,131/977, Amritsar 673/553, Chandigarh 0/0, Jaipur 566/554,
Lucknow 1,461/1,359. Test (2019-2020): Delhi 548/548, Gurugram 548/548,
Amritsar 548/540, Chandigarh 304/289, Jaipur 548/548, Lucknow 548/548.
**VERIFIED** from `docs/data_audit.md` 2.8.

**Q28. Which city has the worst coverage among the six?**
Chandigarh (304 rows, starts 2019-09-02). Among trainable cities, Amritsar
starts 2017-02-27 and has 553 train PM2.5 values. Gurugram's 2015 portion is
empty (35 rows, 0 PM2.5), which is why its train count is 977, not 1,131.

**Q29. How many stations back the six cities?**
Delhi 38, Gurugram 4, Amritsar 1, Chandigarh 1, Jaipur 3, Lucknow 5 = 52
listed in `stations.csv`. Their `station_day` rows total 58,904, of which
49,037 have PM2.5. **VERIFIED**.

**Q30. Does every station-day row match the station registry?**
Yes: 0 rows have a `StationId` missing from `stations.csv`. The registry has
230 rows, 127 cities, 21 states; 110 stations appear in the time series.
**VERIFIED**.

**Q31. What is the station-mix caveat?**
CPCB adds, closes and replaces stations. A city aggregate is therefore not a
single fixed instrument, and a level shift can come from a station change
rather than a real pollution change. This is a documented limitation; the
station-level tables are retained so it can be checked.

**Q32. Why keep a city with no training rows?**
The user requirement is to retain all six for descriptive analysis. Dropping
Chandigarh would also hide the fact that the source-region capital has only
recent data - a fact the viva should hear. It is excluded only from fitting,
and its test rows are reported as test-only evidence.

## Weather

**Q33. Which model produced the weather data?**
Open-Meteo's default **Best Match**, which combines IFS HRES (~9 km), ERA5
(0.25 deg) and ERA5-Land (0.1 deg) seamlessly. The exact model for a given
hour is not exposed in the JSON. **VERIFIED** for the combination;
**UNKNOWN** per hour.

**Q34. Why do the returned coordinates differ from the city coordinates?**
The API returns the nearest model grid cell. Delhi requested 28.6139, 77.2090
returns 28.576448, 77.18678 (elevation 214 m). The offsets are at most about
0.05 deg. Both requested and returned values are recorded in
`docs/data_audit.md` 3.1. **VERIFIED**.

**Q35. What variables, units and timezone?**
`temperature_2m` (deg C), `relative_humidity_2m` (%), `wind_speed_10m`
(km/h; requested in km/h), `wind_direction_10m` (degrees), `precipitation`
(mm), timezone `Asia/Kolkata`. **VERIFIED**.

**Q36. How many weather records and any nulls?**
52,608 hourly timestamps per city (2,192 days x 24 h, 2015-01-01 00:00 to
2020-12-31 23:00 IST), six cities, 315,648 hourly records, 0 nulls, 0
duplicate timestamps. **VERIFIED**.

**Q37. What does wind direction 270 mean?**
Wind **from** the west, blowing toward the east. This follows the meteorological
convention used by Open-Meteo and matters for the upwind test: if the wind is
from 270 and a fire is east of the city, the fire is downwind and excluded.
**INTERPRETED** from the provider's meteorological convention; the raw numeric
value alone cannot establish the from/to convention.

**Q38. How did you turn hourly wind direction into a daily value?**
Circular vector mean: each hour becomes (sin d, cos d), average the
components, then `atan2`. Arithmetic averaging is wrong for angles (350 and
10 deg differ by 20 deg, not 340). **INTERPRETED**, decision D9.

**Q39. Is 10 m wind the right wind?**
It is a proxy. Smoke travels in the boundary layer, often 100-1000 m up, where
wind can differ in speed and direction. Better data (ERA5 pressure-level
winds) would be an upgrade; the limitation is explicit.

**Q40. What if a day's vector mean is near zero?**
The direction is then ill-defined (opposing winds cancel). Stage 3 stores the
mean vector magnitude as `wind_resultant` / vector strength alongside the daily
mean direction. No direction is invented for a zero vector; the production
upwind classification uses detection-hour wind rather than this daily value.

## Fires (downloaded and measured)

**Q41. Which FIRMS product and why?**
`VIIRS_SNPP_SP`: VIIRS on Suomi-NPP, 375 m nominal pixel, standard
processing. 375 m resolves small agricultural burns better than MODIS 1 km,
and standard processing is the final reprocessed archive with better
geolocation/calibration than near-real-time. One sensor only, to avoid
counting the same fire twice. **VERIFIED**.

**Q42. What does a "fire detection" actually represent?**
The centre of a 375 m pixel in which one or more fires or thermal anomalies
were detected during an overpass. It is not one fire, not an area, and not a
measurement of burned hectares. A large burn can yield several detections; a
small or short burn can be missed. **VERIFIED** (FIRMS FAQ/User Guide).

**Q43. How often does VIIRS see a given place?**
A few times per day at this latitude (typically 3-4 looks), around 13:30 local
for the daytime overpass. Fires that start and end between overpasses are
invisible, and cloud blocks detection. Many stubble fires are lit in the
afternoon/evening, so detection timing can lag the actual burn.

**Q44. What is FRP and its unit?**
Fire Radiative Power, the radiant power emitted by the fire at the time of
overpass, in megawatts (MW). It is a proxy for combustion intensity, not a
measure of area or emissions; it is instantaneous, not integrated over the
day.

**Q45. What does confidence mean for VIIRS?**
A categorical quality class: low, nominal, high (L/N/H). It is not a 0-100
score; that numeric convention belongs to MODIS. The project keeps N and H.
**VERIFIED** (FIRMS attribute table), and it corrects an earlier assumption
in DECISIONS D4.

**Q46. What is the `type` field, and can it be relied on?**
The downloaded 15-column CSV contains a lowercase `type` column: 0 = presumed
vegetation fire, 1 = active volcano, 2 = other static land source, 3 =
offshore/water. Those definitions are **VERIFIED** (User Guide 1.2, section
3.2.2). Every row reports `version=2`, which is consistent with Collection 2
but does not establish the within-collection product version. User Guide 1.2
section 6.1 records that product versions 1 and 2 mislabelled many type-2
hotspots as type-0, fixed in v3 in May 2025. Because the files were downloaded
in November 2026, v3 is expected, but this is **INFERRED, not VERIFIED** from
the CSV. The `type == 0` filter is therefore **provisional**, and Stage 2
keeps every type. Stage 3 completed the all-types and type-0-only comparison
(D31): type 0 reduces within-radius pairs by 1.3302% and upwind pairs by 0.9916%
across all six cities, with larger relative differences for Jaipur. The project
does not claim that all type classifications, or the type-0 filter itself, are
correct.

**Q47. Why standard processing when it lags 2-3 months?**
The lag is irrelevant for a 2015-2020 historical study, and standard
processing includes granules missing from NRT, final calibration and an extra
quality-control layer. **VERIFIED** (FIRMS FAQ).

**Q48. How did the download work?**
Area API `/api/area/csv/<KEY>/VIIRS_SNPP_SP/70.0,24.0,84.0,34.5/<days>/<start>`,
at most 5 days per request, 439 requests for 2,192 days, 1.5 s apart. The
limit is 5,000 transactions per 10 minutes. Output: one CSV per chunk plus a
manifest, resumable. Each response is validated before saving (documented
header, constant field count, confidence L/N/H, satellite N, instrument
VIIRS); invalid files are re-downloaded on resume and writes are atomic. The
key is never stored in the repo.

**Q49. How were duplicates handled?**
Exact row dedupe, then dedupe on `(latitude, longitude, acquisition time,
satellite)`. Overlapping orbits can repeat a detection. The number removed is
written to `results/metrics.json`. Collapsing is a documented policy, not a
silent drop.

**Q50. How are UTC and IST reconciled?**
`acq_date`/`acq_time` are UTC. The ETL stores the true instant as
`acq_ts_utc`, the IST wall clock as `acq_ts_ist` (+05:30, a label under the UTC
session, not a second instant) and the IST day as `date_ist`. Stage 3 joins on
`date_ist`, so a 23:00 UTC burn becomes 04:30 IST the next day rather than being
counted a day early; 261,498 night detections shift to the next IST day, and
142 land on 2021-01-01. Because the request window starts at UTC 2015-01-01,
the preceding UTC evening overpass is not in the archive, so IST 2015-01-01 has
daytime detections only (D30).

## Alignment and modelling

**Q51. How are fires linked to a city?**
Haversine distance <= 300 km; initial great-circle bearing from city to fire;
a fire is upwind when the circular angular difference between that bearing and
the wind-from direction is <= 45 deg. Production uses the wind at the detection
hour, not a daily average. The dashboard's daily vector-mean cone is illustrative
only. Wind-blind within-radius counts are retained alongside upwind counts so
the wind filter's contribution can be measured.

**Q52. Why 300 km and 45 deg?**
They are modelling choices, not physics: far enough to include Punjab/Haryana
sources for Delhi, tight enough to exclude distant regions; 45 deg is a generous
screening half-angle. **No radius/angle sensitivity study was performed**, so the
project does not claim these values are optimal. The rule is a screen, not a
plume trajectory or source-apportionment model.

**Q53. Why lag features?**
Smoke needs time to travel and PM2.5 responds the next day. Fire lags of 1-3
days and PM2.5 lags of 1 and 7 days are configured; all lags are built from
actual observations with no imputation. Lags also let the model use yesterday's
pollution, which is the strongest short-term predictor.

**Q54. How is leakage prevented?**
Time-based split only: train 2015-2018, test 2019-2020. No random split, no
scaling or feature selection fitted on test data, no target-derived feature.
Fire features use only detections available by the issue time (plus lags), and
weather is restricted to the same availability boundary. The test window is
never used to choose hyperparameters. **No Stage 5 hyperparameter tuning was
performed**; fixed recorded configurations were used.

**Q55. Why not a random split?**
It would put 2019 and 2020 days into training and let the model learn the
test years' pollution regime, inflating scores. For a forecasting-style claim,
the split must follow time.

**Q56. What is the target and what is excluded?**
Target: next-day `PM2.5` in ug/m3. AQI and AQI_Bucket are excluded because they
are derived and AQI contains invalid values. Operational Scenario A/B excludes
day-t PM2.5, PM10 and NO2 but includes `pm25_lag_1`, `pm10_lag_1` and
`no2_lag_1` when available. The after-publication variants additionally use
day-t PM2.5, PM10 and NO2. Those variants are conditional on same-day
publication, not evidence of operational availability. Weather and fire
features are the non-pollution inputs.

**Q57. What does zero upwind fires mean - zero or missing?**
Zero detections inside the upwind sector is a real zero. A missing fire file
is a pipeline failure, not a zero: the ETL will fail loudly instead of
treating absence of data as absence of fires.

**Q58. What could invalidate the results?**
A fire archive that is the wrong product, truncated or mis-timed (now guarded
by schema validation, atomic writes and an audited manifest); an aggregation rule in
`city_day` that changes station membership sharply; a wrong timezone shift;
using a wind direction convention backwards (from vs to); COVID-19 in the
test window (2020 lockdown cuts emissions, so a model trained on 2015-2018 may
over-predict); and mistaking correlation for causation, since vehicles,
industry, construction and Diwali also drive PM2.5.

**Q59. Is the 2020 lockdown a problem?**
Yes, it is inside the test years and is an unprecedented emissions drop. It
is reported as a known limitation rather than removed, because removing it
would hide a real regime the model must face.

**Q60. How can a viva examiner check your numbers?**
Run `python scripts/audit_data.py`; it regenerates `docs/data_audit.md` and
`results/data_audit_summary.json` from the files on disk. Hashes, row counts,
null percentages and date ranges are all recomputed, not typed in.

**Q61. Is the fire archive complete now?**
Yes. 439 chunk files are on disk (110,596,331 bytes) holding 1,427,538
detections from 2015-01-01 to 2020-12-31; the manifest has 439 attempts, all
`ok`. A free text export of the same product would have been one large file;
the scripted path was used so every chunk is validated and hashed. Stage 2
subsequently completed fire processing: 1,246,402 N/H rows retained from
1,427,538 raw detections, with every type kept and IST days constructed.

**Q62. What can you not tell me about this data?**
The exact station aggregation rule used for `city_day`; the model behind each
Open-Meteo hour; whether the AQI timestamps were IST (assumed by convention);
instrument-level QA flags (not in the CSV); and the exact burned area behind
each detection. We say so rather than guessing.

**Q63. How do you know a downloaded fire file is the right product and not a
partial or error response?**
The downloader validates before saving: the header must contain the 14
documented FIRMS web columns (the real response added a 15th, `type`), every
row must match the header width, confidence must be L/N/H (case-insensitive;
the API stores lowercase), and the web schema must say satellite `N` /
instrument `VIIRS`. HTML and error bodies are rejected. Files
are written to `.part` and atomically renamed. A resumed chunk is skipped only
if it passes the same validation, so a truncated file is re-downloaded rather
than trusted. A schema failure stops the run with exit 4.

**Q64. Where is the MAP_KEY kept during a run?**
Only in the `FIRMS_MAP_KEY` environment variable of the user's shell. The
approved workflow must not pass a key on the command line. The script does not
print it, write it to the manifest or expose it in normal errors; it is cleared
after download. No key belongs in source, configuration, logs or chat.

## Fires - measured archive details

**Q65. What exactly is a VIIRS active-fire detection?**
It is a 375 m pixel whose thermal signature passed the VIIRS fire algorithm, not
a mapped fire perimeter. The row carries the pixel centre, brightness
temperatures, a confidence class and FRP; one large burn can produce several
rows and small or brief burns can produce none.

**Q66. Which satellite, sensor, product and resolution did you use?**
Suomi-NPP (S-NPP), sensor VIIRS, FIRMS source `VIIRS_SNPP_SP` (standard
processing), 375 m nominal at nadir. Every downloaded row has `satellite=N`
and `instrument=VIIRS`; the audit confirms 1,427,538 of 1,427,538 rows.

**Q67. How was the archive acquired?**
Through the FIRMS area CSV API in 439 requests: 438 five-day chunks plus one
two-day chunk (2020-12-30..2020-12-31), 1.5 s apart, bbox
`70.0,24.0,84.0,34.5`. The manifest records 439 attempts, all `ok`.

**Q68. What is on disk and how is it verified?**
439 `firms_VIIRS_SNPP_SP_*.csv` files plus `_download_manifest.csv`:
110,596,331 bytes of data (110.60 MB), 1,427,538 rows, 0 zero-byte files. Each
file and the whole corpus are hashed; the corpus SHA-256 is
`4a501c24f7ee1e974b3ebf84fb3bf46be6eda035520d6c54bd1d39960863a851`. Per-file
hashes are in `results/fire_file_hashes.csv`.

**Q69. What schema did the API return?**
One 15-column header, identical in all 439 files: the documented 14 web
columns (latitude, longitude, bright_ti4, scan, track, acq_date, acq_time,
satellite, instrument, confidence, version, bright_ti5, frp, daynight) plus a
trailing `type`. It was not the 29-field ML form. `version` is `2` in every row.

**Q70. Why is confidence lowercase, and how is it handled?**
The API stores `l`, `n`, `h`; the counts are n 1,203,708, l 181,136, h 42,694.
The downloader uppercases before checking the L/N/H class, and the audit reports
normalised classes while recording the raw values. Stage 2 completed that
uppercasing and filtering; 1,246,402 N/H rows remain and 181,136 low-confidence
rows were excluded. No other confidence-dependent transformation is applied.

**Q71. What is the confidence distribution?**
Nominal 1,203,708 (84.32%), low 181,136 (12.69%), high 42,694 (2.99%);
0 missing and 0 values outside L/N/H.

**Q72. What does "low" confidence mean and why is it excluded?**
It is the algorithm's weakest class. The User Guide and FIRMS FAQ associate
low-confidence daytime pixels with sun glint/water and a brightness-temperature
anomaly below 15 K. Stage 2 keeps N and H (`config.FIRE_CONFIDENCE_CLASSES`),
which discards 12.69% of the raw corpus by design; that choice is documented,
not hidden. Any claim that low-confidence rows are specifically hot soil or
industrial heat is an inference, not a User Guide statement.

**Q73. What is FRP and what did you measure?**
Fire Radiative Power is the pixel-integrated radiative energy release rate in
megawatts: it describes intensity, not area or fire count. Measured across all
1,427,538 rows: min 0.04, p25 2.36, median 4.02, mean 5.728, p75 6.80,
p95 15.76, p99 31.44, max 569.58 MW; sum 8,176,771.13 MW; 0 missing, 0 zero,
0 negative.

**Q74. What does 375 m mean, and why do scan/track differ?**
375 m is the nominal pixel size at nadir after onboard aggregation. Toward the
swath edge the pixel stretches: measured `scan` 0.32-0.80 km and `track`
0.36-0.78 km (medians 0.43 and 0.44). Geolocation is the pixel centre, so a
detection marks a hot area inside a pixel that can be larger than 375 m.

**Q75. What is the day/night split?**
Day 1,166,040 (81.68%), night 261,498 (18.32%). The archive is dominated by
daytime looks; this is the observed composition and matters because detection
sensitivity and background temperature differ between day and night.

**Q76. What does the `type` field contain?**
0 presumed vegetation fire 1,388,616 (97.27%); 2 other static land source
38,643 (2.71%); 3 offshore 279 (0.02%); type 1 (active volcano) does not occur
anywhere in the raw corpus, so its absence is not from the confidence filter. A
`type == 0` filter is **provisional and not applied in Stage 2**: every row
reports `version=2`, which does not establish the within-collection product
version. v3 is expected from the November-2026 download date but is **NOT
VERIFIED** from the CSV. Stage 3 completed the with/without comparison (D31):
type 0 reduced within-radius pairs by 1.3302% and upwind pairs by 0.9916% across
all six cities. The project must not claim that all type classifications, or the
type-0 filter itself, are correct. Code 0 is a broad class - it still includes
forest, grassland and waste fires, so it is not a crop-residue label.

**Q77. What is the temporal coverage and yearly distribution?**
2015-01-01 to 2020-12-31 (UTC acquisition dates), 2,190 distinct dates.
Detections per year: 2015 189,732; 2016 312,051; 2017 223,191; 2018 246,966;
2019 237,512; 2020 218,086.

**Q78. What is the seasonal pattern?**
Bimodal: April 213,227 and May 330,002 (together 543,229, 38.05%), and October
238,822 plus November 368,866 (607,688, 42.57%). In Oct-Nov specifically:
2015 94,257; 2016 134,345; 2017 97,552; 2018 92,971; 2019 71,471; 2020
117,092. Busiest days include 2016-11-07 (9,887) and 2020-11-07 (7,308).

**Q79. May is the largest month - does that contradict a stubble-burning
story?**
No, because the project never claims all detections are stubble burning. The
April-May peak is consistent with wheat-residue burning and other spring
burning, but the archive alone cannot separate causes. It is evidence of a
second burning season that any honest model must account for.

**Q80. Which days had no detections, and what does that mean?**
2019-07-27 and 2019-08-01 have zero detections in this bbox. That means no
hot pixel passed the algorithm on those days; cloud, overpass timing or a
genuine absence of fire could all explain it. It is not evidence that no fire
burned.

**Q81. What is the geographic coverage?**
Latitude 24.0000-34.49998 N, longitude 70.00001-83.99997 E; 0 points outside
the requested bbox. Detections within 300 km of each city: Delhi 495,434;
Gurugram 471,068; Amritsar 800,043; Chandigarh 766,689; Jaipur 114,571;
Lucknow 263,594. The circles overlap, so they do not sum to the corpus.

**Q82. Can you report totals for Punjab and Haryana?**
Not from this file. It has latitude/longitude only - no state or district
field - so any state total would need an administrative boundary layer that is
not part of the downloaded data. The project reports geometric summaries
(radius, latitude band) instead of inventing an attribution.

**Q83. How did you test for duplicates and what did you find?**
Two definitions: fully identical rows, and the detection key
`(latitude, longitude, acq_date, acq_time, satellite)`. Both return 0 on the
raw corpus, so deduplication removes nothing now. The rule stays in the
pipeline because overlapping orbits can repeat detections on future refreshes.

**Q84. What missing or invalid values were found?**
0 nulls in all 15 columns; 0 rows missing a required field; 0 invalid
acquisition dates; 0 invalid HHMM times; 0 rows dated outside their own chunk;
0 points outside the bbox. All 439 files have the same header.

**Q85. How do you know the download is complete and resumable?**
The manifest has one row per attempt with `rows`, `bytes` and `status`; all 439
are `ok`, and their summed rows and bytes match the files. Coverage is checked
against the expected 439 chunk starts and 2,192 days: 0 missing, 0 overlapping.
A rerun revalidates existing chunks and skips only valid ones.

**Q86. How are UTC detections aligned to IST days?**
`acq_date` and `acq_time` are UTC. Stage 2 added 05:30 and assigned the IST
calendar day, so a 23:00 UTC detection counts on the next local day. The
measured result was **261,498 rows shifted to a different IST calendar day**;
142 land on 2021-01-01. The AQI dates are treated as IST by CPCB convention and
Open-Meteo is explicitly IST.

**Q87. How does the fire window compare with the other datasets?**
Fires and weather cover 2015-01-01..2020-12-31; AQI ends 2020-07-01. The
modelling table can therefore only use fire features through 2020-06-30, while
fire data for 2020 H2 remains available for descriptive seasonal analysis
(including the 2020 Oct-Nov season, which has no PM2.5 target).

**Q88. What are the main limitations of this layer?**
Hot-pixel detections are not fire counts; 375 m pixels grow off-nadir; a few
overpasses per day can miss short burns; cloud, smoke and canopy hide fires;
FRP saturates for large fires; confidence is algorithmic; `type` is broad; and
there is no cause or land-use label. These are documented as limitations, not
corrected by invention.

**Q89. Why must you not describe every detection as a confirmed stubble-burning
event?**
Because the product measures thermal anomalies. A detection could be crop
residue, forest, grassland, a dump, an industrial flare or a static land source
(type 2). The project can show where and when burning occurs and how that
relates to PM2.5; it cannot label cause from this file.

**Q90. How does Stage 2 use the fire layer?**
Stage 2 writes the validated fire table only: confidence N/H, every type kept,
UTC drawn into IST days. Stage 3 completed a city-day count and FRP sum within
300 km, an upwind subset using detection-hour wind-from direction +/-45 deg
(D8), and fire/PM2.5 lags. Because `version=2` does not establish the
within-collection product version, v3 is expected but **NOT VERIFIED**; Stage 3
built both all-types and type-0-only feature variants and compared them (D31),
without claiming that all classifications are correct.

## Completed processing and analysis

**Q91. What did Stage 2 actually retain?**
1,427,538 raw fire detections became 1,246,402 N/H detections after excluding
181,136 low-confidence rows; every type was kept. The six-city AQI table has
8,336 rows and 413 missing PM2.5 values. Open-Meteo has 315,648 hourly rows.
These are measured counts in `results/metrics.json`; no missing PM2.5 was filled.

**Q92. How is the processed data stored?**
Spark writes columnar Parquet, partitioned by year and month, rather than CSV
copies of every derived table. Partitioning supports date-filtered reads and
keeps related time slices together. Parquet preserves types and nulls; it does
not make missing observations real. Stage 2/3 verifiers read the actual Parquet
schemas and values.

**Q93. How were AQI, weather and fires joined?**
Stage 3 builds a complete six-city by 2,192-day grid (13,152 rows), left-joins
AQI on `(city, date)` and weather on `(city, date_local)`, and attaches fire
features by `date_ist`. Missing AQI stays null. AQI contributes 8,336 observed
rows, so the full grid must not be mistaken for 13,152 measured PM2.5 days.

**Q94. Were duplicate observations invented or silently collapsed?**
No. Raw fire full-row and detection-key duplicate checks both found zero.
`city_day` has zero duplicate `(City, Date)` keys in the full table, and weather
has zero duplicate timestamps. The pipeline retains explicit dedupe rules for
safe refreshes, but the measured removal count is zero.

**Q95. What feature engineering was performed?**
Fire counts and FRP are aggregated within 300 km and in the upwind sector, using
detection-hour wind. Fire lags 1, 2 and 3 days and PM2.5 lags 1 and 7 days are
built from observed values without interpolation. Weather contributes daily
temperature, humidity, wind speed/direction, precipitation and calendar
features. Circular vector means handle direction correctly; vector strength is
stored. The canonical feature set keeps all fire types; a type-0 variant supports
sensitivity analysis.

**Q96. What is the strongest seasonal finding?**
In the six-city AQI window, November has the highest mean daily PM2.5, and the
2015-2019 peak month is November. The within-radius fire layer also peaks in
November, with mean daily detections 889.8926. April-May is another strong fire
season, so the data are not a single-season story.

**Q97. Which cities had the highest measured PM2.5?**
Among non-null city-day rows: Delhi mean 117.196 ug/m3 (72.546% above 60),
Gurugram 117.104 (72.590%), Lucknow 109.714 (66.754%), Jaipur 54.501 (33.122%),
Amritsar 55.468 (28.820%) and Chandigarh 41.130 (19.377%). These are descriptive
values over unequal coverage, not like-for-like exposure estimates.

**Q98. Did upwind fires correlate more strongly with PM2.5?**
Not uniformly. Mean across-city Pearson correlations at lag 0 are 0.259623 for
all within-radius detections and 0.263984 for upwind detections; pooled values
are 0.253868 and 0.267488. The upwind advantage is small at lag 0 and shrinks or
reverses at later lags. This is evidence against claiming a uniformly stronger
upwind association.

**Q99. What did the OLS regression show?**
For Delhi test data, R2 is 0.502670 for weather only, 0.544208 adding total fires
and 0.537070 adding upwind fires. Pooled test R2 is 0.212908, 0.233960 and
0.232625 respectively. Several city-level test R2 values are negative. These
are observational specification comparisons, not causal effects or a guarantee
of future performance.

**Q100. What did K-Means discover?**
The selected solution is K=3 over 259 eligible city-months, silhouette 0.495761,
with cluster sizes 64-108. Cluster 0 is monsoon/low pollution (mean PM2.5 49.2357);
cluster 1 is pre-monsoon/warm/dry/high fire (78.0869); cluster 2 is winter/severe
pollution/high fire (135.3638). Cluster labels describe recurring regimes; they
are not administrative categories.

**Q101. How sensitive were the clusters?**
Coverage >=10 days selected K=3 (silhouette 0.494375, ARI 0.9473); p5/p95
Winsorization selected K=3 (0.506567, ARI 0.9706); excluding Chandigarh selected
K=3 (0.503411, ARI 0.9396). Seasonal-anomaly scaling selected K=2, and a forced
K=3 refit had ARI 0.0023 against the primary labels. Thus the primary solution
is stable to several choices but not to that seasonal representation.

**Q102. What does the prescriptive analysis recommend?**
It ranks observational priorities from city-month PM2.5 and fire thresholds. Of
432 city-months, 259 were analysed and 173 excluded (155 no PM2.5, 18 fewer than
20 observed days). P75 thresholds are PM2.5 124.4173, total fires 126.9581/day
and upwind fires 33.8887/day. High PM2.5 plus high total fires occurs in 24
months; high PM2.5 plus high upwind fires in 23. Delhi ranks first for combined
PM2.5/total-fire priority (score 80.7828). These are monitoring priorities, not
estimated effects of an intervention.

**Q103. What forecasting experiments were run?**
Scenario A uses weather, calendar and lagged pollution without fire predictors;
Scenario B adds all-types or type-0 fire features. Each has operational and
after-publication issue variants. Models are persistence, Linear Regression,
Random Forest and Gradient Boosting. Training target years are 2015-2018 and
test years 2019-2020. No synthetic observations or random time split were used.

**Q104. What were the operational Scenario A test results?**
On 3,011 test rows, persistence MAE/RMSE/R2 = 23.640003/38.935586/0.528165;
Linear Regression = 21.552255/33.074474/0.659527; Random Forest =
22.583602/33.181965/0.657310; Gradient Boosting =
22.094175/33.165071/0.657659. Linear Regression has the lowest MAE in this
measured table. This is a historical holdout result, not a live service claim.

**Q105. Why are after-publication scores better?**
Scenario A after-publication uses same-day PM2.5, PM10 and NO2 as well as lagged
pollution. On 3,015 test rows, Linear Regression MAE/RMSE/R2 is
17.118732/26.936332/0.774018 versus operational 21.552255/33.074474/0.659527.
That improvement reflects extra information assumed available after publication;
it must not be advertised as operational skill.

**Q106. Did adding fire predictors improve forecasting?**
No, not on common test rows. Scenario B operational common-row MAE is 21.740315
(LR), 23.155520 (RF) and 22.386560 (GBT), versus Scenario A 21.559468, 22.593226
and 22.107194. After-publication common-row LR MAE changes from 17.087825 to
17.233903, while RF and GBT also worsen. Persistence is identical by design.
The measured conclusion is that fire predictors did not improve holdout MAE in
these fixed models.

**Q107. How is Chandigarh handled in forecasting?**
Chandigarh has zero training target rows because its data begin in 2019. It is
retained in test evaluation and receives pooled-model predictions, explicitly
labelled `test_only_no_city_training`; the project does not imply that a
Chandigarh-specific model was fitted.

**Q108. How was preprocessing kept leakage-safe?**
The split is chronological. Preprocessing statistics are fitted on training data
only, then applied to test data. Feature availability is defined separately for
operational and after-publication issue times. No target-derived contemporaneous
feature enters the operational model, and no test period is used for tuning.

**Q109. What did the Spark-versus-pandas benchmark measure?**
On one Windows laptop with Spark `local[4]`, measured fire filtering/aggregation
took pandas 0.3346165 s versus Spark 5.2733690 s for 2015 (166,491 rows), and
1.1406856 s versus 5.5523821 s for 2015-2020 (1,246,260 rows). Pandas was faster
in every measured period; Spark/pandas time ratios were 0.0634540, 0.1220137,
0.1681971 and 0.2054408. This does not show that pandas scales better on a
cluster.

**Q110. Were benchmark results equivalent and what about storage?**
Yes: 18/18 Spark-versus-pandas result pairs passed the benchmark verifier.
CSV-to-Parquet size reductions were 76.8% for fires, 60.3% for AQI and 61.4% for
features. City partitioning was slower and larger at only 13,152 rows, showing
that partitioning overhead is not automatically beneficial for small tables.

**Q111. What does the dashboard do?**
It provides exactly eight read-only pages: Overview, Fire Activity, Air Quality,
Upwind, Clusters, Prescriptive, Prediction and Benchmark. It reads saved
Parquet/CSV/JSON artifacts, uses cached pandas/Arrow frames, does not start Spark,
does not retrain and does not modify outputs. Eleven screenshots include all
eight default pages and three filter interactions.

**Q112. Why can pandas be faster here?**
The benchmark is a single-node workload of about 0.17-1.25 million rows. Spark
has JVM startup, scheduling, shuffle and conversion overhead; pandas can execute
the same vectorised operations with less fixed overhead. The result is specific
to the recorded tasks and hardware, not a universal distributed-systems claim.

**Q113. Which conclusions are strongest?**
Strongest are measured artifact facts: source hashes and row counts, zero raw
fire duplicates, preserved missingness, Parquet values, benchmark equivalence,
stored model metrics and verifier outcomes. Moderate descriptive evidence
includes seasonal co-occurrence and city-month regimes. Causal attribution,
intervention effects, calibrated plume transport and universal model superiority
are not established.

**Q114. How do operational and after-publication leakage scenarios differ?**
Operational issue time excludes same-day target and same-day PM10/NO2, but may
use lagged pollution and fire/weather only if actually available then.
After-publication explicitly assumes same-day measurements are available. The
project has no real publication-latency log, so even the operational label is
conditional on its stated inputs, not a verified end-to-end feed.

**Q115. Can the project prove stubble burning caused high PM2.5?**
No. It establishes spatial/temporal association under a screening geometry.
Traffic, industry, construction, weather, Diwali, changing station mix and
unobserved fires remain confounders. FIRMS has no crop-residue cause label, and
neither correlation nor OLS nor K-Means supplies causal identification.

**Q116. What did Stage 8 verify freshly?**
Existing independent checks passed: Stage 2 10/10, Stage 3 48/48, Stage 4
descriptive 23/23, correlation 15/15, regression 25/25 and forecasting 213/213,
Stage 5 128/128, Stage 7 12/12, plus environment Spark count and Parquet
round-trip. Evidence is archived under `results/stage8_audit/`; canonical
validation records were restored after the runs.

**Q117. Why did three verifiers exit nonzero?**
Stage 4 clustering (29/30) and prescriptive (38/39) failed obsolete exact-text
guards that expected no Stage 5 section; all analytical checks passed. Stage 6
(188/189) failed a forward-looking hash guard that did not skip later Stage 7/8
paths. Diagnosis found 299 changed paths, all later evidence, and no protected
data/model/result/app/code changes. The failures are disclosed rather than
hidden or relabelled as passes.

**Q118. What happened to the audit wrapper incident?**
The wrapper exited 1 after mistakenly moving four canonical audit copies while
archiving generated backups. Recovery verified unchanged originals, restored all
36 canonical copies and retained 17 mistaken duplicates as evidence. The
integrity script's audit-directory exclusion was fixed; only its own new hash
was rebased and zero pre-existing files were rebased.

**Q119. How can someone reproduce or inspect the project?**
Use `python -m pip install -r requirements.txt`, then
`python -B scripts/verify_env.py`. The README lists producer commands in stage
order for a clean reconstruction environment. For routine inspection, run the
independent verifier scripts and launch `python -m streamlit run
app/dashboard.py --server.port 8501`. Do not overwrite the preserved closeout
artifacts just to view them.

**Q120. What is the honest one-sentence viva conclusion?**
Airtrace provides a traceable six-city, leakage-aware analysis of historical
fire detections, meteorology and PM2.5, with measured seasonal and predictive
results, but it does not prove crop-residue causation, demonstrate distributed
Spark superiority or establish a production forecasting service.
