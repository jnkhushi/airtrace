# Limitations

This file records real data and method limitations. It is updated as each
stage produces evidence.

## Data coverage
* The Kaggle AQI dataset ends on **2020-07-01**. PM2.5 for the 2020
  October-November burning season does not exist in it, so the 2020 stubble
  season contributes fire data but no air-quality target.
* **Chandigarh** only has 304 daily rows (from 2019-09-02), so it is absent from
  the 2015-2018 training set and contributes only test rows.
* **PM10** is 100% missing for Lucknow and 55.9% missing for Gurugram in
  `city_day.csv`; PM10 cannot be a required feature.
* Only six cities are used. The dataset has 26, but the others are far from the
  belt or have heavy gaps (Mumbai 61.0% PM2.5 missing, Jorapokhar 67.6%).
* `city_day.csv` values are city-level aggregates whose station mix can change
  over time, so a "city" series is not a single fixed instrument.

## Fire data
* FIRMS reports **hotspot detections**, not individual fires. A large burn can
  produce several 375 m detections, and small or short burns can be missed.
* VIIRS overpasses a given latitude only a few times per day; fires that start
  and end between overpasses are invisible, and cloud cover blocks detection.
  Many stubble fires are lit in the late afternoon/evening, so the detected
  timing can lag the actual burn.
* Detections are pixel centres; a fire near the 300 km boundary can move in or
  out of the radius with small geolocation differences.

## Method assumptions
* **300 km radius** and **±45° half-angle** are modelling choices, not physics.
  Smoke transport is three-dimensional and depends on boundary-layer height,
  winds aloft, atmospheric stability, deposition and chemistry. 10 m wind is a
  proxy for the transport layer.
* Daily **vector-mean wind** can cancel out opposing winds on a day with a
  rotating wind; the resulting direction may be ill-defined but is still used.
* Fires are matched to a city-day by acquisition date, ignoring transport time:
  smoke from an evening burn may reach a city the next morning.
* Correlation is not causation. Vehicles, industry, construction, brick kilns
  and Diwali fireworks also drive PM2.5, so upwind fire counts are one factor
  among several.

## Modelling
* The test years (2019-2020) include the **COVID-19 lockdown** (from late March
  2020), an unprecedented emissions drop; a model trained on 2015-2018 may
  over-predict during the lockdown months.
* `local[4]` Spark on one laptop is not a cluster benchmark; speedups reflect
  this machine only.
* Java 25 is newer than Spark 4.3's officially tested JDKs (17/21). Jobs run,
  but this combination is not the vendor-tested one.

## Stage 2 ETL (measured 2026-11-26)
* The processed fire table ends on **2021-01-01 IST**: 142 detections from
  2020-12-31 UTC late evening cross midnight after the +05:30 shift. This is
  correct local-day behaviour, not extra data; AQI stops 2020-07-01, so they
  never enter a supervised join.
* The fire table starts with an **incomplete local day**: 2015-01-01 IST has
  daytime detections only. The UTC request window starts 2015-01-01, so the
  previous UTC evening overpass (2014-12-31 ~20:00 UTC, which would be IST
  2015-01-01 night) was never requested. One day of the training period is
  therefore undercounted; no row inside the requested window is missing.
* 181,136 low-confidence detections (12.69% of the archive) are excluded by
  design. The raw files keep them; the choice can be revisited.
* **`type` is not filtered** in Stage 2. The processed table still contains
  38,028 type-2 and 257 type-3 detections (type 1 never occurs in the raw
  corpus). Stage 3 completed the with/without sensitivity comparison: type 0
  reduced within-radius pairs by 1.3302% and upwind pairs by 0.9916% across all
  six cities (D31). The type-0 filter is still not proven correct as a
  crop-residue classification.
* The AQI table is `city_day` only. Station-level and hourly tables are not
  carried forward, so station-mix changes and intra-day peaks are invisible.
* 89 six-city AQI values above 500 are null (with their bucket); AQI-based
  summaries lose those rows while PM2.5 is untouched.
* PM2.5 is 4.95% null (413 of 8,336 rows); Chandigarh still begins
  2019-09-02 and contributes test-period rows only.
* Weather `ts_utc` begins 2014-12-31 18:30 because the first local hour is
  2015-01-01 00:00 IST. That is a timezone artefact, not a missing hour.
* Processed timestamps follow two conventions (D30): `acq_ts_utc`/`ts_utc` are
  true UTC instants, while `acq_ts_ist`/`time_local` are IST wall-clock labels
  stored in TimestampType and displayed correctly only under a UTC Spark
  session. They are not interchangeable. Stage 3 joins must use `date_ist`,
  `Date` and `date_local`; local hours must not be derived from timestamps
  collected into Python or pandas.
* The fire output is 511 small Parquet files (73 month partitions x 7 Parquet
  files each). Fine at this size; the Stage 6 benchmark will measure whether
  coalescing helps.

## Stage 3 features (measured 2026-11-26)
* **Detections are counted per city.** A detection within 300 km of two cities
  is counted once for each, so city fire totals sum to more than the number of
  distinct detections (2,570,821 city-pairs from 1,246,260 in-window
  detections). Do not read the sum of city counts as a regional fire count.
* **Wind matching is a time coincidence, not transport.** A detection is
  matched to the weather hour containing it (D32), so a fire at 23:50 IST uses
  that hour's wind even though its smoke may travel overnight. Calendar-day
  lags (1-3 days) are a coarse proxy for transport delay; no trajectory model
  is used.
* **The Open-Meteo wind is a model-grid value**, not a city anemometer. The
  model cell can sit up to 0.045 deg from the requested point (largest offset,
  Chandigarh/Jaipur longitude). Every in-window pair has a wind value because
  reanalysis output is complete, which says nothing about observational
  accuracy near the surface.
* **Daily vector-mean wind can be ill-defined.** `wind_dir_vector_strength`
  near 0 means the day's hourly directions cancelled; the stored direction of
  that day should not be interpreted as a steady wind. The hourly matching
  itself does not use the daily mean.
* **300 km and +/-45 deg remain modelling choices.** Stage 3 implements them
  exactly and tests the boundaries, but does not establish that they are the
  best transport parameters. No sensitivity sweep is included in Stage 3.
* **Two fire variants are kept, neither proven correct.** Variant B removes
  34,196 of 2,570,821 city-pairs (1.33%); the loss is uneven by city and
  season (Jaipur 9.17%, August 40.5% on a small base). See
  `docs/TYPE_FILTER_SENSITIVITY.md`. Neither variant is a causal dataset.
* **2015-01-01 is flagged, not corrected.** `fire_coverage_complete` is false
  for that day because the preceding UTC evening was outside the FIRMS request
  window; the day is kept with its measured counts.
* **The 92 pairs (80 in Variant B) on IST 2021-01-01 are outside the feature
  tables.** They have no weather row in the 2015-2020 download, so they cannot
  be matched; they remain in the Stage 2 fire table and are counted in the
  metrics as excluded, not silently deleted.
* **Fire FRP is not burned area.** `frp_*` columns are pixel-integrated
  radiative power (MW); `frp_upwind_weighted_300km` is a distance-weighted
  proxy, not a physical smoke flux.
* **AQI-derived columns end 2020-07-01.** After that date the feature rows
  still exist (fire and weather are complete) but `pm25_ugm3`, its lags, and
  the 7-day mean are null. Chandigarh's PM2.5 series starts 2019-09-02, so its
  early lags are null even inside the AQI period.
* **Zero and unknown are different.** A zero fire count means the archive has
  no detection within 300 km that day. `frp_mean_300km`/`frp_max_300km` are
  null on such days, and PM2.5 missingness is never filled with 0.

## Stage 4 descriptive analysis (measured 2026-11-26)
* **A few extreme PM2.5 readings inflate monthly means.** Six Gurugram values
  exceed 800 ug/m3 (max 949.99 on 2017-08-29) and two Amritsar values exceed
  800 (max 868.66 on 2017-05-08). Gurugram July 2017 has mean 236.9 but median
  103.6 and max 858.7; four days in the 700-950 range pull the month up. A
  sustained 850 ug/m3 episode in the monsoon is not physically plausible, so
  these are treated as likely sensor artefacts, but they are **kept**: no
  value is filtered or capped, and every PM2.5 table also reports the median.
  Any conclusion drawn from means alone in these city-months can be wrong.
* **Monthly PM2.5 climatology excludes 2020.** The AQI dataset ends
  2020-07-01, so the 2020 burning season (October-November) has fire data but
  no PM2.5. Calendar-month means use 2015-2019 only; the 2020 months that do
  exist are plotted in the time series but never averaged with full years.
* **Chandigarh has no Jan-Aug climatology.** Its PM2.5 record starts
  2019-09-02, so `monthly_pm25.csv` holds 64 of 72 city-month cells; the
  Chandigarh Jan-Aug cells do not exist and are left blank in the heatmap
  rather than filled.
* **The pooled mean is not population exposure.** 70.38 ug/m3 (common window
  2019-09-02..2020-07-01) is the unweighted mean of six city means. City
  coverage differs sharply over the full record (Delhi 2,007 PM2.5 days,
  Chandigarh 289), so a row-weighted figure would differ. No population
  weights are used anywhere in Stage 4.
* **Fire climatology is per city, not regional.** "Mean detections per
  city-day" averages six overlapping 300 km disks. The same detection can be
  inside the Delhi and Gurugram disks, so the six-city monthly average is an
  activity index, not a count of distinct fires.
* **Monthly means need most of a month.** The time-series figure plots a
  city-month only when it has at least 20 PM2.5 days; sparse stretches (for
  example before a city's record starts) are simply absent from the line, not
  interpolated.
* **"Worst month" is a calendar-month average, not an episode analysis.** All
  six cities peak in November, but a November mean mixes clean and severe
  days; the p95 and the exceedance counts are reported alongside for that
  reason.
* **Descriptive, not causal.** The fact that fires and PM2.5 both peak in
  November is a seasonal association. Monsoon end, temperature inversions,
  Diwali and traffic all move with the calendar; nothing here separates their
  contributions.

## Stage 4 correlations (measured 2026-11-26)
* **Seasonality dominates the association.** Both series are strongly
  autocorrelated and share the October-January cycle, and the Delhi lag curve
  is nearly flat (r 0.39-0.42 at every lag 0-5). A Pearson r computed over the
  whole record therefore partly measures "both are high in the same season",
  not a specific transport delay. The table answers the SPEC question
  (per-city Pearson at lags 0-5); it does not isolate a transport time.
* **Fire counts are zero-inflated and heavy-tailed.** Most monsoon days have
  no detections within 300 km, while November city-days reach several
  thousand. Pearson is sensitive to those extremes; no log transform or rank
  correlation is reported in this checkpoint.
* **The p-values and intervals are optimistic.** `p_approx_fisher_z` and the
  Fisher-z CI assume independent observations. Daily values are serially
  correlated, so the effective sample size is smaller than n. They are
  descriptive aids, and nothing in Stage 4 is gated on a p-value.
* **72 cells without a multiple-comparison correction.** Six cities x two
  metrics x six lags are tested informally. Do not read "one cell has p <
  0.05" as a finding; with this many cells some would pass by chance.
* **Two correlations are compared without a test.** "Upwind is higher than
  total in Jaipur" compares two r values computed on the same rows; no
  Williams/Steiger test of the difference is implemented, and the gaps are
  small relative to the uncertainty in r.
* **Chandigarh's r is a single-season statistic.** Its 289 PM2.5 days span
  2019-09-02..2020-07-01, one burning season, so its correlation cannot be
  compared like-for-like with Delhi's 2,007 days over six years.
* **Pooled demeaned r removes city levels only.** It is not a mixed model, it
  does not adjust for seasonality, and each city contributes one day per row
  with equal weight regardless of population or coverage.
* **Calendar-day lags are coarse.** A fire at 23:50 IST and a PM2.5 daily
  average on the same date are paired at lag 0; satellite overpass timing,
  cloud gaps and overnight transport are not modelled.
* **Correlation is not causation.** Monsoon end, temperature inversions,
  Diwali, traffic and construction all move with the burning season; none of
  their contributions is separated here.

## Stage 4 regression (measured 2026-11-27)
* **Association, not causation.** No instrument, no intervention, no source
  apportionment. Fires, season, temperature and humidity move together, and
  month dummies absorb the seasonal cycle only in a linear, additive way. The
  fire coefficients measure conditional same-day association; they are not
  the effect of stubble burning on PM2.5.
* **Residuals are serially correlated.** Held-out lag-1 autocorrelation is
  0.60-0.77 (pooled upwind 0.74). HC1 standard errors correct
  heteroscedasticity only, so the 95% intervals are too narrow; the effective
  sample is far smaller than n. No HAC/Newey-West estimator is implemented.
* **Heteroscedastic and right-skewed errors.** corr(|residual|, fitted) is
  0.44-0.63 and the residual skew reaches 2.1 in Gurugram; a normal-theory
  interval is an approximation, not an exact sampling distribution.
* **Linearity in levels is an assumption, not a finding.** The
  residual-vs-fitted plot shows a funnel and curvature (residuals strongly
  negative at high fitted values), so a linear response to fire counts and
  weather is an approximation. Saturation or threshold behaviour is not
  modelled; a spline or log term would test it and is not included.
* **The 2019-2020 level is lower than the fit period.** Every held-out model
  has a negative mean residual (-10.9 to -49.9 ug/m3), and Gurugram, Amritsar
  and Jaipur score negative held-out R2. The levels model overpredicts after
  2018; it must not be used for naive extrapolation, and Stage 5 needs its own
  baselines and recalibration.
* **Temperature is collinear with the month dummies** (VIF 11.6-18.4). Its
  coefficient (+3.01 per degC pooled) is not separately interpretable, and
  adding or removing month effects changes it materially.
* **Fire lags are collinear with each other** (VIF 2.0-7.4). Only the pooled
  same-day total term, the pooled same-day upwind term and the pooled one-day
  upwind term have 95% intervals excluding zero; individual lag coefficients
  elsewhere are unstable and no lag-by-lag story is claimed.
* **Heavy-tailed, zero-inflated fire counts in levels.** Jaipur's upwind
  same-day coefficient is 0.175 with an interval of [-0.211, 0.561]: a few
  extreme fire days dominate. A log or count model would be a different
  estimand; the SPEC asks for a linear regression, so this is reported rather
  than transformed away.
* **Chandigarh is in-sample only.** 289 days from one burning season, no
  2015-2018 training rows, no held-out R2. Its fit (R2 0.635-0.715) is not
  comparable with the other cities' held-out values, and it is excluded from
  the pooled model.
* **Pooled model is additive.** Common slopes across five cities, city
  intercepts only, equal row weight: no interactions, no city-specific
  slopes, no population weighting, no multilevel structure. It summarises, it
  does not model heterogeneity.
* **One chronological split, no cross-validation.** Fit on 2015-2018 and
  evaluate on 2019-2020 once. The reported test metrics have no repeated
  sampling uncertainty attached, and monthly/daily autocorrelation makes a
  naive bootstrap invalid without a block scheme.
* **Many coefficients, no multiplicity control.** 443 terms across 21 models;
  p-values are listed for completeness, not used as a selection rule.
* **Calendar-day alignment remains coarse.** Same-day fires pair with a
  PM2.5 24-hour average regardless of satellite overpass time or overnight
  transport, as in the correlation checkpoint.
* **No measurement-error correction.** PM2.5 and fire counts are treated as
  error-free regressors; attenuation from station siting, sensor error or
  undetected small fires is not quantified.

## Stage 4 city-month clustering (measured 2026-11-27)
* **Similarity, not causation.** K-Means groups months with similar measured
  PM2.5, fire and weather profiles. It does not show that fires or weather
  caused the levels, does not apportion sources, and is not a forecasting
  model. Cluster membership is a description of the data, not a physical
  regime.
* **The partition is essentially seasonal.** Cluster composition is dominated
  by calendar month (Jul-Sep monsoon, Mar-Jun pre-monsoon, Jan-Feb and
  Oct-Dec winter). The season-free anomaly variant, which subtracts the
  all-city calendar-month mean from every feature, agrees with the primary
  partition at ARI 0.0023 with a 1.95-z centre shift: within-season variation
  in these seven features does not reproduce the split. The clusters are a
  restatement of the seasonal cycle, not a finer classification.
* **173 of 432 city-months are excluded** (155 without any PM2.5 observation,
  18 with fewer than 20 observed days). Excluded months are published with
  reasons but carry no cluster. Per city: Chandigarh 63, Jaipur 36, Amritsar
  35, Gurugram 23, Lucknow 10, Delhi 6. An analysed month has 21-31 PM2.5
  days, so a monthly mean can still be biased by which days were missing; no
  missing-data model or multiple imputation is used and missing readings are
  never treated as zero.
* **Fire and weather aggregates use incomplete city coverage.** The monthly
  fire means come from the same FIRMS 375 m archive as Stage 3 (nominal + high
  confidence), so small fires and low-confidence detections are absent, and
  the 300 km disk is a fixed geometry, not a source-attribution footprint.
  Weather values are grid reanalysis, not station measurements.
* **Unequal coverage across cities.** Months per city range from 9
  (Chandigarh 2019-10..2020-06) to 66 (Delhi 2015-01..2020-06); 2020 is
  truncated at June because AQI coverage ends there. The pooled partition is
  therefore weighted towards Delhi and Lucknow, and Chandigarh's cluster
  frequencies (1/3/5 months) are too small to interpret on their own.
  `exclude_chandigarh` shows its removal leaves the partition intact (ARI
  0.9396).
* **Standardisation is pooled across cities and years.** A z-score says how a
  month compares with all analysed city-months, not with its own city or
  season. A clean month in a polluted city can therefore join a higher cluster
  than a dirty month in a cleaner city; the seasonal-anomaly variant is the
  explicit check on this choice.
* **Small sample for a seven-dimensional partition.** 259 months with 7
  features; K=3 gives clusters of 64, 87 and 108 months. K-Means assumes
  roughly spherical, similar-variance clusters and minimises squared
  Euclidean distance, which weights all seven standardised features equally
  after scaling; that weighting is a choice, not a property of the data.
* **A few extreme months.** Monthly PM2.5 reaches 306 ug/m3 (Delhi, November
  2016), and the monsoon cluster's own maximum is 236.9 ug/m3 (Gurugram, July
  2017) against a centre of 49.2; monthly mean daily fire counts reach 1,684.6
  detections within 300 km in some November city-months. Winsorising every
  feature at the 5th/95th percentile changes the partition only slightly
  (ARI 0.9706, maximum matched centre shift 0.10 z), so the extremes do not
  drive the K=3 result, but they do stretch the PM2.5 axis of the scatter.
* **K choice depends on the stated rule.** K=3 is the silhouette winner among
  K with every cluster >= 5% of months; K=2 scores clearly lower (0.378) and
  K=4-K=7 all score between 0.411 and 0.447. No gap-statistic or
  stability-selection method is used, and a bootstrap over months is not run,
  so the exact value 3 should be read as the best of 2..8 under this rule, not
  as a uniquely correct number.
* **Labels are post hoc and guarded.** Monsoon / pre-monsoon / winter are
  descriptive names attached after inspecting the centres; a signature guard
  aborts the run if the measured pattern changes. They are not physical
  classifications and carry no mechanism.
* **Cluster ids are arbitrary under permutation.** Spark's cluster numbering
  is not stable across tooling versions, though it is reproducible under the
  recorded seed and input (verified by two identical refits); the published
  `label` column is the interpretable key.

## Stage 4 prescriptive analysis (measured 2026-11-27)
* **Priorities describe the measured record, not causes.** The high flags,
  classes, period list and recommendations describe months with similar
  observed PM2.5 and fire exposure. They do not apportion sources, and the
  dataset cannot separate stubble burning from traffic, industry, residential
  combustion, meteorology or regional transport. No recommendation is
  experimentally validated, no intervention effect is estimated, and no
  expected reduction is stated anywhere in the outputs.
* **The P75 threshold is a convention.** High months are the upper quarter of
  the analysed months for each indicator (PM2.5 124.4173 ug/m3, total fires
  126.9581/day, upwind 33.8887/day). A different cut changes the month lists
  and the period count: at P90 there are 26 high-PM months (all inside the P75
  set) and 7 periods instead of 16. The P75 shares are 65/65/65 by
  construction, which is what makes the 155 no-PM2.5 months structurally
  invisible to the fire flags' cross-tabulation.
* **Low-fire months can be high-PM and vice versa.** 41 of 65 high-fire months
  are not high-PM; 39 of 65 high-PM months have low fires, mostly the monsoon
  cluster (low fires, elevated PM) and winter inversion months (Delhi
  2015-01..02 mean 165.4 ug/m3 with zero high-fire months). Lucknow's five
  periods average 79-92 total detections/day, below the 126.96 threshold, yet
  rank 2-6 on PM2.5. This mismatch is a result, not a defect: fires as measured
  do not track all elevated pollution months.
* **Fire detections are not emissions.** FIRMS 375 m nominal + high confidence
  detections undercount small or cool fires and do not report burned area,
  fuel load or injection height. The upwind gate keeps only detections with a
  wind-matched direction; detections with unknown wind are discarded, so
  upwind counts are a subset, not a physical transport estimate.
* **Weather quartiles are marginal and season-confounded.** Each profile row
  is an equal-count quarter of city-months sorted by one variable; it describes
  co-occurrence, not an interaction or a control. Temperature, humidity, wind
  and rainfall are mutually correlated and jointly seasonal, so e.g. the
  coldest quarter's 52.3% high-PM share cannot be read as a temperature effect.
* **Ranks depend on the score definition.** combined_score weights PM2.5 and
  total-fire exposure 50/50 and rescales between P5/P95 anchors (clipped, so
  two November months sit at exactly 100). Upwind variants are published
  separately; a different weighting reorders Amritsar (fire-heavy, moderate
  PM) relative to Lucknow (PM-heavy, low fire) - they are 59.12 vs 58.77,
  effectively a tie under the current weights.
* **Unequal coverage drives year comparisons.** 2015 and 2016 contain only
  Delhi, Gurugram and up to four other cities; 2020 stops in June. Yearly
  burden shares therefore mix a real decline with a changing city set, and
  year-wise rank stability is computed only where a city has >= 25 PM2.5 days
  (2016: 3 cities, 2018: 5, 2019-2020: 6).
* **Periods require two consecutive months.** 16 runs cover 60 of the 65 high
  months; 5 isolated high months (e.g. between April and September gaps) are
  counted but never form a period, so a single-month episode can fall outside
  the monitoring calendar.
* **Cross-checkpoint defect in the correlation p-value column.**
  `results/correlation_by_city.csv` was published in checkpoint 2 with a
  `p_approx_fisher_z` column that omits the standard error 1/sqrt(n-3): its
  values equal 2*(1-Phi(atanh(r))) (e.g. Amritsar r=0.3205, n=1093 gives
  0.7397, whereas a correct Fisher-z test gives p well below 1e-20). The
  confidence intervals in the same file are correct and exclude zero for every
  listed row. The p column is not used by checkpoint 3-5 analysis; it remains
  in the file unchanged (checkpoint 2 is approved and hash-pinned) and is
  flagged here so no result quotes it.

## Stage 4 next-day forecasting datasets (measured 2026-11-27)
* **The target is missing for four of every ten city-days.** 5,230 of 13,152
  city-days have no observed PM2.5 on t+1 (6 of them are prediction days at
  the 2020-12-31 window edge), so the final samples are 7,819 (operational)
  and 7,857 (after publication) rows. Missing targets are excluded, never
  imputed or zero-filled; because the gaps cluster in Delhi and Lucknow in
  2015 and in early-record city-years, the modelling sample is not a random
  subset of the calendar and later models must not assume it is.
* **Chandigarh has test rows only.** Its PM2.5 record starts in 2019, so its
  284 (operational) / 286 (after publication) rows all sit in the test block;
  no city-specific model can be trained for Chandigarh in this split. Early
  training coverage is also thinner for Amritsar (530) and Gurugram (929)
  than for Delhi (1,455) and Lucknow (1,347).
* **The after-publication tables are conditional, not operational.** They use
  PM2.5(t), PM10(t) and NO2(t) and set persistence to PM2.5(t), which requires
  the day-t AQI to be published before the forecast is issued. The project
  has no publication-lag record, so this assumption is untested; the
  operational tables (day-t pollutants excluded, persistence PM2.5(t-1)) are
  the only ones that are safe to call operational. 7,795 rows are valid under
  both assumptions; 24 rows are operational-only and 62 after-publication-only.
* **Target and predictors use different PM2.5 rules.** The target is the raw
  AQI PM2.5 (max 949.99 ug/m3), while the predictor history is the Stage 3
  `pm25_ugm3` column, which masks implausible values. Extremes therefore
  appear in the target but never as a feature; a reader comparing target
  quantiles with Stage 3 feature quantiles will see this difference.
* **PM10 is absent for Lucknow, and rolling means are null in warm-up.** The
  PM10 lag is null for 35.0% of operational and 35.3% of after-publication
  rows (the column is missing for all of Lucknow); PM2.5 14-day and 7-day
  means are null for 8.5% and 4.7% (publication) because a single missing day
  in the window nulls the mean. Nothing is imputed, so a future model must
  handle these nulls or accept the reduced sample.
* **Fire features are nearly complete but the filter is provisional.** Fire
  variables are null for at most 0.18% of rows (14-day roll). The `_type0`
  tables come from the documented provisional `type == 0` filter (1.3% fewer
  detections than all types, 2,536,625 vs 2,570,821) and exist only so a
  sensitivity comparison can use the same rows; the filter is not verified
  and neither variant is the scientifically established total.
* **The persistence numbers are a baseline description.** Operational MAE
  31.8074 / RMSE 59.9895, after publication 24.522 / 50.531. Train and test
  values differ (operational 36.9223 vs 23.64 MAE) because the test years are
  cleaner and the target distribution shifts; these are not model-skill
  claims and no forecasting model is trained in this checkpoint.
* **Two earlier verifiers keep a guard that the new metrics section trips.**
  The clustering verifier records 29/30 and the prescriptive verifier 38/39
  when re-run in Checkpoint 6; in both cases the single failure is the
  assertion that no later Stage 4 metrics section exists, which is expected
  once `stage4_forecasting` is added. Every substantive check passes, and
  checkpoints 1-5 still match their hash snapshots. The prescriptive record
  on disk is a fresh 38/39 run because no pinned copy of its original 39/39
  record survives.

## Stage 5 next-day forecasting models (measured 2026-11-27)
* **Persistence is a strong baseline and the models only beat it by a
  modest margin.** On the operational table (test 2019-2020, 3,011 rows)
  persistence MAE is 23.6400; the best model, Linear Regression, reaches
  21.5523 (8.8% lower) and the trees 22.09-22.58. On the after-publication
  table persistence reaches 17.2381: in scenario A only Linear Regression is
  lower (17.1187, 0.7%), and in scenario B it is 0.2% worse (17.2703) while
  Random Forest (18.6220/19.5542) and GBT (17.5914/17.7523) have higher MAE,
  so no "the trees beat the baseline" claim is made for that table. The
  models are not a large skill jump over tomorrow-equals-today.
* **The test period is cleaner than the training period.** Train target mean
  110.50 ug/m3 against 70.59 in test, so every model overpredicts (bias +4.43
  LR, +5.83 GBT, +8.90 RF on operational A). The 2019-01-01..2020-07-01 test
  block includes the COVID-19 downturn of spring 2020, which no weather, fire
  or lag feature in the table identifies; part of the test error is a regime
  the models were never shown.
* **Errors are band-dependent and the high tail is weak.** Persistence beats
  every model at 0-30 ug/m3 (11.69 vs 15.01 best model) and at >250 ug/m3
  (90.97 vs 94.98 GBT, 97.67 RF, 113.40 LR; only 58 rows). In the >250 band
  the level shift dominates, tree predictions are bounded by training leaf
  values, and the linear model amplifies its positive bias. Models win 60-90,
  90-120 and 120-250; only GBT edges 30-60. A pooled MAE hides this mix, so
  band metrics are reported alongside it.
* **Fire features did not improve next-day PM2.5 in this dataset.** Adding
  the fire block (B vs A) raised MAE on the common test rows for every model
  (operational +0.18 to +0.56; after publication +0.15 to +0.92), and the
  provisional type-0 filter makes almost no difference (B vs B0 within 0.12
  MAE). The fire block helps Delhi, Gurugram and Jaipur-LR but hurts Amritsar
  and Chandigarh. Total-fire importance exceeds upwind-fire importance in
  RF/GBT, and LR fire coefficients have mixed signs, consistent with
  collinearity among the aggregates. None of this is evidence that stubble
  burning has no effect; it means these coarse 300-km daily aggregates add
  little one-day-ahead predictive information beyond pollution history and
  weather, and that importance is not causation.
* **Chandigarh has no trained model.** Zero training rows means its 284 test
  rows are scored by a pooled model that never saw the city; bias is +8.61
  (LR) to +14.84 (RF) and persistence (12.92 MAE) is better. No
  Chandigarh-specific model or evaluation is claimed.
* **All reported per-city numbers are subsets of one pooled model.** A
  separate model per city was not trained (Amritsar has 530 training rows,
  Chandigarh zero), so "Delhi improves" means the pooled model's Delhi rows
  improve, not that a Delhi model was fit. The `city_model_status` column
  records this (`pooled_train` for the five trained cities,
  `test_only_no_city_training` for Chandigarh).
* **Linear coefficients are not causal effects and are unstable under
  collinearity.** PM2.5(t-1) dominates (standardized 29.87; 0.344 ug/m3 per
  ug/m3), with the 7-day mean (16.46), seasonality (month_sin -12.00) and
  wind speed (-5.73) next; the fire coefficients flip sign
  (fires_upwind +23.12, fires_total -12.20, frp_upwind -15.42 standardized)
  because the aggregates are highly correlated. Ridge or dropping
  collinear columns would change them; they are read as associations in this
  sample only.
* **Missing-value indicators are warm-up artefacts, not signals.** Every
  indicator flags columns that are null only in early training rows; on the
  test block they are almost always zero. Their large LR coefficients
  (e.g. fires_lag_3__missing -64.10 standardized) reflect small-count,
  collinear columns and must not be interpreted as effects. No test-only
  missing column exists (asserted at build time), so imputation never
  extrapolates.
* **No hyperparameter tuning was done, and no significance testing.** All
  parameters were fixed before the first fit; tuning on test is forbidden,
  and tuning at all would need a chronological inner split. Metrics are
  point estimates on autocorrelated daily errors, with no confidence
  intervals or Diebold-Mariano-type test, so small differences (e.g. LR vs
  GBT, 0.54 MAE operational) should not be treated as established rankings.
* **Only two test years, one pooled sample.** The split is target years
  <=2018 train, 2019-2020 test (D34); a second split or rolling-origin
  evaluation would be needed before claiming stability over time. The
  after-publication numbers cannot be compared with operational numbers and
  are labelled conditional wherever they appear.
* **Operational issue time still assumes same-day publication of yesterday's
  AQI.** PM2.5(t-1) must be available when the forecast is issued; the
  project has no publication-lag record (same caveat as D34/Checkpoint 6), so
  the operational label is an assumption, not a measured latency.
* **Artifacts and reproducibility are Spark-bound.** The 18 model directories
  are Spark MLlib native format and reload only with a compatible PySpark
  (4.3.0 here); they are not byte-identical across runs because Spark embeds
  timestamps/UUIDs. Result CSVs, validation records and the determinism file
  are reproducible, and predictions are rounded to 0.0001 ug/m3 because the
  LR normal-equation solver otherwise varies in the last bits.
* **Verification boundaries.** The independent verifier recomputes every
  metric from the stored predictions and re-derives the target and
  persistence from Stage 3, but it cannot prove the AQI, weather or FIRMS
  source data are correct; that rests on the Stage 2-4 checks. Three earlier
  verifiers show cross-checkpoint guard failures: a future-section assertion
  (the Stage 5 metrics section exists) and "earlier validation records
  unchanged" hash guards, which trip because verifiers rewrite records
  during the sequence. No data, feature, model or metric check fails. The
  preserved records were restored byte-for-byte (clustering 30/30,
  prescriptive 38/39, Stage 4 forecasting 213/213), not rewritten.

## Stage 6 Spark-vs-pandas benchmark (measured 2026-11-27)

* **One machine, local mode only.** Everything runs in Spark `local[4]` on a
  Windows 11 laptop (8 logical CPUs, 7.75 GiB RAM, 4 GiB driver heap). There
  is no cluster, no HDFS and no network shuffle. The results cannot be used to
  claim distributed or cluster-scale performance; they describe this laptop.
* **The data fits in RAM.** The largest input is 1,246,402 fire detections;
  pandas holds the fires table in about 267 MB (deep bytes) and Spark in a
  187-596 MB JVM heap snapshot in the final run (192-688 MB in the previous
  run). This is exactly the regime where Spark's fixed overhead dominates.
  Behaviour above RAM, with many nodes, or with more columns is untested.
* **"Cold" is first-in-process, not disk-cold.** The OS page cache was not
  purged (no admin rights). The first run may still read cached pages; warm
  runs certainly do. Cold medians should be read as cold-process numbers.
* **Timings vary run to run.** Two complete runs produced, for example, a
  1-year Spark scaling median of 7.79 s and 5.27 s, a largest-slice Spark
  scaling median of 5.98 s and 5.55 s, and a pandas fires read median of
  0.653 s and 0.567 s. Background load, JVM/GC state, page cache and thermal
  state were not controlled. Direction and order of magnitude are robust;
  exact ratios are not. Only three timed repetitions
  exist, so there are no confidence intervals.
* **No randomized task order.** All pandas tasks are not interleaved with all
  Spark tasks, and Spark has its own warm-up/JIT history. Each task does get a
  separate cold run, warm-up and three timed runs, but a fully randomized
  design would be stronger.
* **Memory is not a controlled peak.** pandas memory is
  `memory_usage(deep=True)` plus the process working set; Spark is JVM heap
  after persist plus the `java.exe` working set. `psutil` is unavailable and
  no sampling profiler was used. The working-set values are snapshots taken
  after the reads (they include earlier phases); the `*_peak_bytes` columns in
  `results/benchmark.csv` are lifetime peaks. The JVM heap snapshot moved by
  hundreds of MB between runs. Memory numbers are therefore indicators, not a
  like-for-like peak comparison, and were not used to declare a winner.
* **Forcing a Spark read costs an action.** pandas materialises a DataFrame
  eagerly in `read_parquet`; a Spark `read.parquet` is lazy, so the read
  benchmark counts every column in the same timed region to force the scan.
  That count is necessary for a like-for-like "read the data" timing, but it is
  extra work Spark pays that pandas does not. The direction of this bias is
  against Spark; it does not explain a 3-30x gap on its own.
* **Spark results are collected to Python.** Aggregation and scaling timings
  include `toPandas()`, because the deliverable is a Python result in both
  frameworks and pandas already returns one. Collection/serialization is part
  of Spark's end-to-end cost, not an accounting error, but it does mean the
  comparison is "time to a Python DataFrame", not "time to a JVM table".
* **CSV and Parquet are compared as formats, not as raw ingestion paths.**
  CSV read-back needs a dtype/date schema derived from Parquet; without it the
  CSV loses integer/float/date distinctions and would fail a naive comparison.
  The canonical copies are pandas-written; Spark-written copies are timed and
  sized, and their row counts are checked, but the full null/date/number
  quality matrix is run on the canonical copies only.
* **Parquet timestamps are microseconds.** Spark 4.3 cannot read
  `TIMESTAMP(NANOS)`. The source timestamps were checked to have whole-second
  resolution, and the copies use `coerce_timestamps="us"` with truncation
  allowed, so no real value is lost. Spark-written Parquet uses its own
  timestamp type, which is why the byte sizes differ slightly by writer.
* **Partitioning was tested at 13,152 rows.** The partitioned copy is 37%
  larger and slower to read than the single file; the Delhi filter does not
  pay for the extra files. This is a small-data result and must not be
  generalised to tables with millions of rows per city, where partition
  pruning can matter.
* **Five bespoke jobs, not a standard benchmark.** The workloads are the real
  Airtrace reads, aggregations, filters, join and 300 km scaling job. They are
  not TPC-H/TPC-DS, do not exercise SQL, streaming, MLlib or multi-user
  concurrency, and do not test Spark's fault tolerance.
* **Spark's session settings are fixed.** `local[4]`,
  `spark.sql.shuffle.partitions=8`, 4 GiB driver heap, Snappy Parquet, UTC and
  ANSI off. Different parallelism/memory settings could change absolute times;
  no tuning was performed because that would require its own protocol.
* **No synthetic data anywhere.** All five inputs are the real processed
  Airtrace tables. The benchmark is therefore limited to the real row counts
  (1.25M fires, 315k weather rows, 8k AQI rows, 13k city-days); larger
  synthetic scaling would violate the project rule and was not done.
* **Conclusions are descriptive.** The benchmark measures wall-clock time and
  memory indicators. It does not prove that pandas is better in general, that
  Spark is unsuitable, or anything about air quality or causality.

## Stage 7 dashboard (measured 2026-11-27)

* **This is a historical analysis interface, not a live forecasting service.**
  It reads the saved 2015-2020 artifacts and does not refresh FIRMS, AQI or
  weather data, run inference for a new date, monitor data drift or retrain a
  model. The prediction page shows stored Stage 5 predictions only.
* **The operational label still depends on input availability.** Operational
  forecasts exclude day-t PM2.5, but the stored experiment assumes PM2.5(t-1)
  is available at issue time. The project has no publication-latency record;
  the after-publication tables are conditional and non-operational.
* **Chandigarh remains pooled-model only.** The dashboard discloses its zero
  training rows. Displaying Chandigarh predictions does not create a
  Chandigarh-trained model or remove the city's coverage limitation.
* **Fire maps are presentation samples.** The explorer caps mapped detections
  for responsiveness while counts and FRP KPIs use the filtered full result.
  The map is therefore not a complete inventory of every detection. The
  upwind city-day map can show all detections inside that one city's disk.
* **Upwind geometry remains a screening rule.** Detection-hour 10 m wind, a
  300 km disk and a +/-45 degree cone are the approved Stage 3 assumptions, not
  a trajectory, plume or source-apportionment model. The daily vector-mean cone
  is explicitly illustrative.
* **Empty and missing states are not interchangeable.** A real zero-detection
  day has zero counts; absent PM2.5 is null; an empty filter result means no
  rows match the selection. The dashboard labels these separately, but no
  summary can recover observations that were never recorded.
* **Caches assume immutable source artifacts for the running process.**
  Streamlit caches avoid repeated decoding. If an approved artifact is replaced
  while the server is running, restart the server to clear stale cached frames;
  Stage 7 itself never replaces those artifacts.
* **Browser evidence is not cross-browser certification.** The recorded run
  used headless Chrome 158 through DevTools at 1440x1000. Responsive CSS and
  Plotly layouts were inspected there, but mobile, narrow-panel, other-browser
  and assistive-technology behaviour was not exhaustively certified.
* **Automated label checks are necessary but not sufficient.** The capture
  script detects SVG text outside chart bounds, exceptions, escaped Markdown
  and console errors, and checks complete-render markers. It does not prove
  scientific correctness, colour accessibility, keyboard completeness or the
  readability of every possible future filter combination.
* **Three real filter interactions were exercised, not every widget state.**
  All eight pages and the empty/missing-data cases were tested, and browser
  capture exercised Delhi fire area, Scenario B operational prediction and the
  selected benchmark task. Other page controls rely on Streamlit `AppTest`
  and code-path validation rather than individual CDP interactions.
* **There is no authentication, multi-user isolation or deployment layer.**
  Streamlit's local server and session state are suitable for this viva demo,
  not a public or production service. No external hosting, database or secret
  management configuration was added.
* **Screenshots are supporting evidence, not data.** The authoritative numbers
  remain the saved CSV/JSON/Parquet artifacts and their independent verifiers;
  screenshots demonstrate the rendered presentation at the recorded viewport.

## Stage 8 closeout limitations and verification boundaries

* **Documentation work is not a new scientific experiment.** Stage 8 inspected,
  documented and revalidated existing artifacts; it did not collect new data,
  change parameters, retrain models or create new analytical findings.
* **No full clean-clone reconstruction was performed.** The exact commands and
  dependency versions are documented, and Spark count/Parquet round-trip and
  individual verifiers passed. Rebuilding every output from the retained raw
  artifacts on a fresh machine was not done and is not claimed.
* **Three fresh verifier exits were nonzero.** Stage 4 clustering failed only an
  obsolete `no Stage 5 section` documentation guard (29/30), and prescriptive
  failed only an obsolete `all five Stage 4 sections, no Stage 5 section` guard
  (38/39); their analytical checks passed. Stage 6 failed a forward-looking hash
  guard (188/189) that did not exempt later Stage 7/8 evidence. Independent
  diagnosis found 299 changed paths, all later evidence and no protected data,
  model, result, app or code changes. The canonical Stage 6 closeout remains
  passing. These scripts should be generalised in future maintenance; Stage 8
  did not rewrite them because they are protected evidence.
* **The Stage 8 evidence wrapper had one recovered filesystem incident.** It
  mistakenly moved four canonical audit copies while moving generated backups,
  exited 1, and was repaired from unchanged originals after hash verification.
  All 36 canonical copies were restored; 17 mistaken duplicates were retained as
  incident evidence. The final comparison passed. This does not change any raw,
  processed, model, analytical, dashboard or screenshot file.
* **The audit baseline adjustment was narrow.** Only the hash of the newly created
  Stage 8 integrity utility was rebased after correcting its audit-directory
  exclusion. `pre_existing_files_rebased` is 0; no pre-existing file was made
  acceptable by changing its baseline hash.
* **PySpark warns about pandas >= 3.** The installed pandas 3.1.1 is newer than
  PySpark 4.3's full-support statement. The actual Spark count and Parquet
  round-trip passed, but this warning remains a portability risk for other
  machines and workflows.
* **The upwind rule remains an approximation.** No radius/angle sensitivity study
  was performed. The 300 km disk, +/-45 degree cone and detection-hour 10 m wind
  are fixed assumptions, not calibrated transport parameters.
* **No station-day robustness analysis was performed.** The six-city `city_day`
  target remains dependent on an unknown CPCB aggregation and changing station
  mix. Retained station files make future analysis possible, but Stage 8 does not
  claim it was done.
* **No Stage 5 hyperparameter tuning was performed.** Models used the recorded
  fixed configurations. Test 2019-2020 was not used for tuning, and fire predictors
  worsened common-row MAE relative to weather/persistence-only inputs in every
  measured comparison.
* **The one-page results summary is selective by design.** It reports saved real
  results, but cannot replace the detailed methodology, dictionary, per-city
  uncertainty discussion or raw-artifact audit.
