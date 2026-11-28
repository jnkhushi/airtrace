Qoder Build Spec: Punjab Stubble Burning vs
Air Quality
Paste or attach this whole document in Qoder as the project brief. Work through it one
stage at a time. Do not jump ahead.
0. Rules (read first, never break these)
1. Never use synthetic, dummy, random or hardcoded fake data. If a download fails or a
file is missing, STOP and tell me exactly what is missing and where to put it. Do not
continue with placeholders.
2. Work one stage at a time. At the end of each stage, stop, print a short summary (row
counts, schema, 5 sample rows, any problems) and wait for me to say "go ahead".
3. Never claim something works unless you ran it. Show the actual command output.
4. Every number in the README or report must come from a real run. Save real results
into results/metrics.json  and results/benchmark.csv , and read from those files
when writing the README.
5. Explain as you go. Add short comments on non-obvious logic (especially the upwind
calculation and the train/test split). Keep a file docs/DECISIONS.md  listing each
design choice and why (Parquet, Spark, partitioning, model choice, etc.). I have to
defend these in a viva.
6. Keep code simple and readable. No unnecessary abstractions. Python 3.10+, PySpark,
pandas only where needed for plotting or the dashboard.
7. Be honest about limitations. If data quality is poor (missing sensors, gaps), log it in
docs/LIMITATIONS.md  instead of hiding it.
8. If something is ambiguous, ask me one short question instead of guessing.
1. Project goal
Build a working big data pipeline that measures how crop-residue (stubble) burning in
Punjab and Haryana affects air quality in nearby cities, and predicts next-day PM2.5.
The unique angle: do not just correlate total fire counts with AQI. Use wind direction and
distance to count how many fires were upwind of each city on each day, since smoke only
reaches a city if the wind carries it there.

This is for a Big Data lab evaluation (syllabus themes: data analytics, regression,
clustering, big data architecture, ETL, Hadoop ecosystem, HDFS/Map-Reduce concepts,
predictive/descriptive/prescriptive analytics, resource optimization, computational cost,
environmental and social impact data). The project should visibly cover these.
The project must be demo-ready and resume-worthy within about 2 days, so keep scope
tight and finish every stage properly.
2. Tech stack
Processing: PySpark in local mode (design it so it could scale to a cluster; mention this
in the docs)
Storage: Parquet, partitioned by year and month. Raw data kept untouched in
data/raw/
ML: Spark MLlib (K-Means, Random Forest or Gradient Boosted Trees, Linear
Regression as a baseline)
Dashboard: Streamlit with Plotly or pydeck for the map
Benchmark: Spark vs pandas on the same job at increasing data sizes
Docs: README with architecture diagram (Mermaid is fine), results screenshots
If Java or Spark setup fails, show me the exact error and the fix. Do not loop on it for more
than a few attempts without asking me.
3. Folder structure
stubble-aqi-bigdata/
  data/
    raw/            # untouched downloads (fires, aqi, weather)
    processed/      # parquet outputs
  src/
    config.py       # paths, city list, constants
    etl_fires.py
    etl_aqi.py
    etl_weather.py
    join_features.py
    analysis.py
    model.py
    benchmark.py
  app/

    dashboard.py
  results/
    metrics.json
    benchmark.csv
    figures/
  docs/
    DECISIONS.md
    LIMITATIONS.md
    architecture.md
  README.md
  requirements.txt
4. Data sources (I will download these myself unless stated)
I will place files in data/raw/ . Tell me exactly what to download and where to save each
file. Do not scrape or fabricate.
1. Fires: NASA FIRMS (VIIRS active fire archive). Fields I expect: latitude, longitude,
acq_date, acq_time, frp (fire radiative power), confidence. Region: Punjab and
Haryana and surrounding area, last 5 to 8 years. I will provide the MAP_KEY myself. Tell
me the exact steps and the area/date ranges to request.
2. Air quality: the Kaggle dataset "Air Quality Data in India (2015 - 2020)" (files like
city_day.csv, station_day.csv, station_hour.csv), plus recent CPCB/OpenAQ data if I
manage to download it. First inspect which cities actually exist in the files. Do not
assume a city is present.
3. Weather: Open-Meteo historical weather (archive API, no key needed). Daily or hourly
wind speed, wind direction (direction the wind comes FROM), temperature, humidity
for each selected city's coordinates. You may write a small download script for this
one. Save the raw responses to data/raw/weather/ . Stop and report if the API errors
out or rate-limits.
Cities: from the AQI data, pick the cities in or near the stubble-burning belt that have
good data coverage (for example Delhi, Amritsar, Chandigarh, plus others if present).
Show me the coverage table (city, first date, last date, % missing for PM2.5) and let me
confirm the list before moving on. Put each city's lat/long in config.py .

5. Stages
Stage 1: Setup and data audit
Create the folder structure, requirements.txt , and config.py .
Check Java and PySpark run ( spark.range(10).count()  works).
Tell me what data I need to download and wait.
Once files are in place, profile each dataset: row counts, date ranges, null
percentages, schema. Print it and save it to docs/data_audit.md .
Stop and wait for my approval.
Stage 2: ETL to Parquet
etl_fires.py : parse dates and times to proper timestamps, filter low-confidence
detections if the confidence field supports it (document the rule you used), keep lat,
lon, date, frp. Add year and month columns. Write partitioned Parquet.
etl_aqi.py : standardize city names, parse dates, convert numeric columns, handle
nulls and obviously invalid values (negative or impossible readings). Document how
many rows were dropped or imputed and why. Write partitioned Parquet.
etl_weather.py : flatten the API responses, standardize timestamps, write Parquet.
Print row counts before and after each cleaning step.
Stop and wait for my approval.
Stage 3: Feature join with upwind logic (the core of the project)
Build one daily table per city: city, date, pm25, pm10, no2, wind_speed, wind_dir,
temp, humidity, fires_total_300km, fires_upwind_300km, frp_upwind_sum, ... .
Upwind definition (implement exactly, and explain it in comments):
1. For each city and date, take fires within radius R (default 300 km; make it a config
value) using the haversine distance. Pre-filter with a bounding box first so the join is
not a full cross join.
2. Compute the bearing from the city to each fire.
3. Wind direction from the weather data is the direction the wind blows from. A fire
counts as upwind if its bearing from the city is within ±45 degrees (configurable) of
the wind-from direction.

4. Compute: count of upwind fires, sum of FRP of upwind fires, and optionally a
distance-weighted score (for example FRP divided by distance). Keep the plain count
as well.
5. Also keep the non-wind-aware fires_total_300km  so I can show that the upwind
version correlates better.
Add lag features: fires_upwind at lag 1, 2 and 3 days, plus pm25 lag 1 (yesterday's PM2.5)
and 7-day rolling averages where sensible.
Sanity checks to run and show me:
Fires should peak in roughly October to November (and a smaller spike around April
to May).
PM2.5 in Delhi and nearby cities should also be higher in the Oct to Dec window.
Show 10 sample rows for one city in November so I can verify the numbers by eye.
Report row count of the final feature table and the number of raw fire records
processed.
Write the result as partitioned Parquet. Stop and wait for my approval.
Stage 4: Analysis
Save all figures to results/figures/ .
Descriptive: monthly and yearly trends of fires and PM2.5, worst cities, worst months.
Correlation: Pearson correlation between PM2.5 and (a) total fires, (b) upwind fires,
at lags 0 to 5 days, per city. Plot the lag curve. Compare (a) vs (b) honestly. If upwind is
NOT better, say so and report the real numbers.
Regression: a simple linear regression of PM2.5 on upwind fire features, wind and
weather, with R2 and RMSE.
Clustering: K-Means on per-city (or per-district if the data allows) features such as
average burning intensity, average PM2.5, seasonal peak. Choose k with an elbow plot
or silhouette score and show it. Interpret each cluster in plain language.
Prescriptive: a short, data-driven output, for example: "in these cities, PM2.5 exceeds
the standard on N days per season when upwind fires exceed X; interventions should
target the period from date A to date B." Base it only on computed results.
Save the key outputs to results/metrics.json .
Stop and wait for my approval.

Stage 5: Prediction model
Target: next-day PM2.5 for each city.
Features: today's fire features (total and upwind, with lags), wind, temperature,
humidity, pm25 today, rolling averages, month.
Use a time-based split (for example train on earlier years, test on the latest year or
two). No random split, since that leaks the future.
Models: (1) persistence baseline (tomorrow = today), (2) Linear Regression, (3)
Random Forest or GBT. Report RMSE, MAE and R2 for all three on the test set in a
table. The tree model must beat the baseline to be called useful, and if it does not,
report that honestly.
Show feature importances and a plot of predicted vs actual on the test period.
Save metrics to results/metrics.json .
Stop and wait for my approval.
Stage 6: Scaling benchmark (Spark vs pandas)
Choose one realistic job (for example the fire-to-city upwind join and aggregation, or
a heavy groupby over fires).
Run it on increasing slices of the data (for example 1 year, 3 years, 5 years, all years).
Measure wall-clock time and, where possible, peak memory for both Spark and
pandas.
If pandas runs out of memory on a larger slice, record that as a result instead of hiding
it.
Save to results/benchmark.csv  and plot time vs data size.
Also compare reading CSV vs partitioned Parquet (read time and file size). Report real
numbers.
Stop and wait for my approval.
Stage 7: Dashboard (Streamlit)
Pages or sections:
1. Overview: key numbers (records processed, years covered, cities), short project
description.
2. Fire map: fire detections on a map by date range (slider) with FRP as size or color. Use
a sampled or aggregated layer so the map stays fast.
3. AQI timeline: PM2.5 per city, with fire counts overlaid on a second axis.

4. Upwind explorer: pick a city and date, show the city, the wind direction arrow or cone,
and the upwind fires considered.
5. Prediction: actual vs predicted PM2.5 for the test period and the model comparison
table.
6. Benchmark: the Spark vs pandas chart.
The dashboard must read only from the real Parquet and results files. Run it and confirm it
starts without errors. Give me the run command.
Stage 8: Documentation and polish
README.md  with: problem statement, why it matters (stubble burning and air quality
in North India), architecture diagram (Mermaid), data sources, how to run each stage,
the folder structure, results (real numbers and screenshots), the benchmark chart,
limitations, and future work.
docs/DECISIONS.md : why PySpark, why Parquet and partitioning, how the upwind
logic works, why a time-based split, why the chosen model.
docs/LIMITATIONS.md : data gaps, satellite overpass timing, sensor coverage, the 300
km and ±45 degree assumptions, correlation is not causation.
A docs/VIVA_QA.md  with 15 likely viva questions and short answers based on THIS
project (for example: why Parquet over CSV, how the haversine and bearing work,
what leakage is, why Spark for this size, what the Hadoop and HDFS equivalent would
be).
A one-page docs/RESULTS_SUMMARY.md  listing the real numbers I can safely put on my
resume (records processed, years covered, best model and its test RMSE and R2,
benchmark speedup, and so on). Only include numbers that came from real runs.
6. Syllabus mapping (include this table in the README)
Syllabus topic Where it appears in the project
Data types, visualization, correlation,
regression
Stage 4 analysis and figures
Classification and clustering to find
patterns
K-Means on city profiles (Stage 4)

7. Definition of done
All stages run end to end from a clean clone using documented commands.
Every number in the README matches results/*.json  or results/benchmark.csv .
No synthetic data anywhere in the repo.
Dashboard launches and shows real data.
I can explain every file. If any part of the code is too complex for me to explain,
simplify it.
8. How to start
Begin with Stage 1 only. Create the structure, verify Spark works, then tell me exactly
which files to download, from where, and where to save them. Then stop and wait.
Syllabus topic Where it appears in the project
Big data architecture, warehouses Raw to processed Parquet layers,
partitioned storage
Functional vs procedural programming for
big data
PySpark transformations vs the pandas loop
version in the benchmark
ETL in big data Stage 2
Hadoop ecosystem, HDFS, Map-Reduce Explain in docs how the same pipeline maps
to HDFS and MapReduce; Spark as the
processing engine
Predictive, descriptive, prescriptive Stages 4 and 5
Resource management, computational cost,
optimization
Stage 6 benchmark and partitioning
Environmental and social impact Stubble burning and public health angle
Latest trends Parquet, Spark, columnar storage, interactive
dashboards
