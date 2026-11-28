# Airtrace — results summary

**Scope:** six cities (Delhi, Gurugram, Amritsar, Chandigarh, Jaipur, Lucknow), 2015-2020 historical data. **Evidence date:** 2026-11-28. All values below are saved run outputs, not estimates created for this page.

## Data and processing

| Measure | Saved result |
|---|---:|
| NASA FIRMS VIIRS S-NPP standard-processing detections, raw | 1,427,538 |
| Detections retained after excluding low confidence | 1,246,402 |
| Six-city AQI city-day rows / missing PM2.5 | 8,336 / 413 |
| Open-Meteo hourly weather rows | 315,648 |
| Stage 3 city-day feature grid | 13,152 |
| Within-radius / upwind pairs in the analysis window, all types | 2,570,821 / 930,089 |

Raw fire full-row and detection-key duplicates: **0**. Missing PM2.5 remains null; it is never zero-filled, interpolated or gap-bridged. Parquet is partitioned by year/month.

## Measured findings

* **Seasonality:** November is the 2015-2019 peak PM2.5 month and the peak within-radius fire month (mean 889.8926 detections/day). April-May is another major fire season.
* **City exposure:** non-null mean PM2.5 is Delhi 117.196, Gurugram 117.104, Lucknow 109.714, Jaipur 54.501, Amritsar 55.468 and Chandigarh 41.130 ug/m3. Coverage differs substantially by city.
* **Upwind association:** lag-0 mean across-city correlation is 0.259623 for all within-radius detections versus 0.263984 for upwind detections. Upwind is **not uniformly stronger** across cities or lags.
* **Regression:** Delhi test R2 is 0.502670 (weather), 0.544208 (+ total fires) and 0.537070 (+ upwind fires); pooled test R2 is 0.212908, 0.233960 and 0.232625. These are descriptive specification comparisons, not causal effects.
* **Clustering:** K=3 over 259 eligible city-months, silhouette 0.495761. Clusters represent monsoon/low pollution, pre-monsoon/high fire and winter/severe pollution/high fire regimes. Seasonal-anomaly scaling is not stable to the primary K=3 labels (ARI 0.0023 after refit).
* **Prescriptive priorities:** 259 of 432 city-months analysed. High PM2.5 plus high total fires occurs in 24 months; high PM2.5 plus high upwind fires in 23. Delhi ranks first for the combined PM2.5/total-fire priority. This is observational prioritisation, not an intervention-effect estimate.
* **Type-0 sensitivity:** excluding non-type-0 detections reduces within-radius pairs by 1.3302% and upwind pairs by 0.9916%; relative differences are larger for Jaipur. Type 0 is not a crop-residue label.

## Forecasting holdout (2019-2020)

| Scenario A operational model | MAE | RMSE | R2 |
|---|---:|---:|---:|
| Persistence | 23.640003 | 38.935586 | 0.528165 |
| Linear Regression | 21.552255 | 33.074474 | 0.659527 |
| Random Forest | 22.583602 | 33.181965 | 0.657310 |
| Gradient Boosting | 22.094175 | 33.165071 | 0.657659 |

Training target years: 2015-2018. Operational test n=3,011; preprocessing is train-fitted. Scenario A after-publication Linear Regression improves to MAE 17.118732 because same-day PM2.5, PM10 and NO2 become available; it is not an operational result. Adding fire predictors (Scenario B) worsens common-row MAE for every model. Chandigarh has zero training rows and uses pooled-model predictions.

## Benchmark and delivery

On one Windows laptop with Spark `local[4]`, pandas was faster than Spark for every measured fire aggregation. For 1,246,260 rows: pandas 1.1406856 s versus Spark 5.5523821 s. All **18/18** benchmark equivalence pairs passed. CSV-to-Parquet size reductions: fires **76.8%**, AQI **60.3%**, features **61.4%**. This is not a distributed-cluster performance claim.

The read-only Streamlit dashboard has eight pages and eleven saved screenshots. Fresh Stage 8 verification passed Stage 2, Stage 3, Stage 4 descriptive/correlation/regression/forecasting, Stage 5, Stage 7 and Spark/Parquet environment checks. Stage 4 clustering and prescriptive each failed only an obsolete documentation-section guard; Stage 6 failed only a forward-looking hash guard. The protected-artifact integrity comparison passed; full details are in `results/stage8_audit/`.

## Boundaries

No causal attribution to stubble burning, calibrated plume transport, radius/angle sensitivity study, station-day robustness analysis, Stage 5 tuning, distributed Spark scaling claim or production forecasting service is established. A detection is a thermal-anomaly pixel, not a confirmed individual farm fire.
