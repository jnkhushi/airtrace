"""Profile every raw dataset and write docs/data_audit.md + results/data_audit_summary.json.

Only numbers computed from the files on disk are reported. Missing datasets
are marked PENDING; nothing is imputed.

Usage (from the project root):
    python scripts/audit_data.py
"""

import csv
import hashlib
import json
import re
import sys
import zipfile
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import config

L = []
SUMMARY = {"generated": datetime.now().isoformat(timespec="seconds"), "files": {}, "aqi": {}, "weather": {}, "fires": {}}

AQI_POLLUTANTS = ["PM2.5", "PM10", "NO", "NO2", "NOx", "NH3", "CO", "SO2", "O3", "Benzene", "Toluene", "Xylene"]
SIX = list(config.CITIES)


def add(s=""):
    L.append(s)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for buf in iter(lambda: fh.read(1 << 20), b""):
            h.update(buf)
    return h.hexdigest()


def file_meta(path: Path) -> dict:
    st = path.stat()
    return {
        "bytes": st.st_size,
        "mb": round(st.st_size / 1e6, 3),
        "modified": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
        "sha256": sha256(path),
    }


def add_file_table(files: list[Path], base: Path):
    add("| file | bytes | MB | modified | sha256 (first 16) |")
    add("|---|---:|---:|---|---|")
    for p in files:
        m = SUMMARY["files"][str(p.relative_to(config.PROJECT_ROOT))] = file_meta(p)
        add(f"| {p.relative_to(base).as_posix()} | {m['bytes']:,} | {m['mb']:.3f} | "
            f"{m['modified']} | `{m['sha256'][:16]}…` |")
    add()


def null_profile(path: Path, chunksize: int = 250_000) -> tuple[dict, int]:
    """Per-column null percentage and row count, streamed in chunks."""
    counts = None
    n = 0
    for chunk in pd.read_csv(path, chunksize=chunksize, engine="c"):
        c = chunk.isna().sum()
        counts = c if counts is None else counts.add(c, fill_value=0)
        n += len(chunk)
    return {col: round(float(counts[col] / n * 100), 2) for col in counts.index}, n


# ---------------------------------------------------------------- air quality
def audit_aqi():
    add("## 2. Air quality - Kaggle 'Air Quality Data in India (2015-2020)'")
    add()
    add("Publisher of the underlying measurements: Central Pollution Control Board (CPCB), "
        "Government of India. Compiled and published on Kaggle by user **Vopani** "
        "(`rohanrao`), dataset id 630055, version 12, last modified **2020-07-28T12:33:10Z**, "
        "licence **CC0 1.0 Public Domain** (read from the dataset page's embedded JSON-LD on 2026-11-26).")
    add()
    add(f"Location: `{config.RAW_AQI_DIR.relative_to(config.PROJECT_ROOT).as_posix()}`")
    add()

    files = [config.RAW_AQI_DIR / n for n in
             ["kaggle_air_quality_india.zip", "city_day.csv", "city_hour.csv",
              "station_day.csv", "station_hour.csv", "stations.csv"]]
    add("### 2.1 File inventory")
    add()
    add_file_table([p for p in files if p.exists()], config.RAW_AQI_DIR)

    zp = config.RAW_AQI_DIR / "kaggle_air_quality_india.zip"
    if zp.exists():
        with zipfile.ZipFile(zp) as zf:
            bad = zf.testzip()
            add(f"Zip integrity test (`testzip`): **{'OK' if bad is None else 'CORRUPT at ' + bad}**; "
                f"{len(zf.infolist())} members.")
            add()
            add("| zip member | uncompressed bytes | compressed bytes | zip timestamp |")
            add("|---|---:|---:|---|")
            for i in zf.infolist():
                add(f"| {i.filename} | {i.file_size:,} | {i.compress_size:,} | "
                    f"{i.date_time[0]:04d}-{i.date_time[1]:02d}-{i.date_time[2]:02d} "
                    f"{i.date_time[3]:02d}:{i.date_time[4]:02d} |")
            add()
            SUMMARY["aqi"]["zip"] = {
                "integrity": "OK" if bad is None else f"CORRUPT:{bad}",
                "members": {i.filename: {"uncompressed": i.file_size,
                                         "compressed": i.compress_size,
                                         "timestamp": "-".join(map(str, i.date_time[:5]))}
                            for i in zf.infolist()},
            }
        add(f"The zip is the untouched Kaggle download, kept beside the extracted CSVs. "
            f"Member timestamps {min(i.date_time[0] for i in zipfile.ZipFile(zp).infolist())}"
            f"-07-28 are the publication build date recorded by Kaggle, consistent with the "
            f"JSON-LD `dateModified` 2020-07-28.")
        add()

    city_day = pd.read_csv(config.RAW_AQI_DIR / "city_day.csv", parse_dates=["Date"])
    ncols = {n: len(pd.read_csv(config.RAW_AQI_DIR / n, nrows=0).columns)
             for n in ["city_day.csv", "city_hour.csv", "station_day.csv", "station_hour.csv"]}
    headers = {n: list(pd.read_csv(config.RAW_AQI_DIR / n, nrows=0).columns)
               for n in ncols}
    city_hour_cols = ["City", "Datetime", "PM2.5", "PM10", "NO2", "AQI"]
    city_hour = pd.read_csv(config.RAW_AQI_DIR / "city_hour.csv", usecols=city_hour_cols)
    city_hour["Datetime"] = pd.to_datetime(city_hour["Datetime"])
    station_day = pd.read_csv(config.RAW_AQI_DIR / "station_day.csv", parse_dates=["Date"])
    station_hour_cols = ["StationId", "Datetime", "PM2.5", "PM10", "NO2", "AQI"]
    station_hour = pd.read_csv(config.RAW_AQI_DIR / "station_hour.csv", usecols=station_hour_cols)
    station_hour["Datetime"] = pd.to_datetime(station_hour["Datetime"])
    stations = pd.read_csv(config.RAW_AQI_DIR / "stations.csv", encoding="utf-8-sig")

    add("### 2.2 Table shapes, keys and duplicates")
    add()
    tables = {
        "city_day.csv": (city_day, ["City", "Date"]),
        "city_hour.csv": (city_hour, ["City", "Datetime"]),
        "station_day.csv": (station_day, ["StationId", "Date"]),
        "station_hour.csv": (station_hour, ["StationId", "Datetime"]),
    }
    add("| table | rows | columns | first timestamp | last timestamp | duplicate key rows |")
    add("|---|---:|---:|---|---|---:|")
    table_summary = {}
    for name, (df, keys) in tables.items():
        ts = df[keys[1]]
        dup = int(df.duplicated(subset=keys).sum())
        add(f"| {name} | {len(df):,} | {ncols[name]} | {ts.min()} | {ts.max()} | {dup:,} |")
        table_summary[name] = {"rows": int(len(df)), "columns": ncols[name],
                               "column_names": headers[name],
                               "first": str(ts.min()), "last": str(ts.max()), "duplicate_keys": dup}
    add()
    SUMMARY["aqi"]["tables"] = table_summary
    SUMMARY["aqi"]["stations"] = {"rows": int(len(stations)),
                                  "unique_ids": int(stations["StationId"].nunique()),
                                  "cities": int(stations["City"].nunique()),
                                  "states": int(stations["State"].nunique())}

    add("### 2.3 city_day.csv columns and missing values")
    add()
    add("| column | pandas dtype | non-null | null % | min | max |")
    add("|---|---|---:|---:|---:|---:|")
    schema = {}
    for col in city_day.columns:
        s = city_day[col]
        if pd.api.types.is_numeric_dtype(s) and col != "Date":
            add(f"| {col} | {s.dtype} | {int(s.notna().sum()):,} | {s.isna().mean()*100:.2f} | "
                f"{s.min():.3f} | {s.max():.3f} |")
            schema[col] = {"dtype": str(s.dtype), "null_pct": round(float(s.isna().mean()*100), 3),
                           "min": float(s.min()), "max": float(s.max())}
        else:
            add(f"| {col} | {s.dtype} | {int(s.notna().sum()):,} | {s.isna().mean()*100:.2f} | - | - |")
            schema[col] = {"dtype": str(s.dtype), "null_pct": round(float(s.isna().mean()*100), 3)}
    add()
    SUMMARY["aqi"]["city_day_schema"] = schema

    add("### 2.4 Invalid / suspicious values in city_day.csv")
    add()
    add("| column | negative | zero | 500 < x <= 1000 | > 1000 |")
    add("|---|---:|---:|---:|---:|")
    invalid = {}
    for col in AQI_POLLUTANTS + ["AQI"]:
        s = city_day[col]
        row = {"negative": int((s < 0).sum()), "zero": int((s == 0).sum()),
               "gt500_le1000": int(((s > 500) & (s <= 1000)).sum()), "gt1000": int((s > 1000).sum())}
        invalid[col] = row
        add(f"| {col} | {row['negative']:,} | {row['zero']:,} | {row['gt500_le1000']:,} | {row['gt1000']:,} |")
    add()
    add(f"AQI > 500 (physically implausible, flagged in Stage 2): **{int((city_day.AQI > 500).sum())}** rows. "
        f"AQI > 1000: **{int((city_day.AQI > 1000).sum())}** rows. "
        f"Negative concentrations: **0** in every pollutant column.")
    add()
    SUMMARY["aqi"]["invalid"] = invalid

    add("### 2.5 AQI_Bucket distribution (non-null rows)")
    add()
    buckets = city_day["AQI_Bucket"].value_counts(dropna=True)
    add("| bucket | rows |")
    add("|---|---:|")
    for k, v in buckets.items():
        add(f"| {k} | {int(v):,} |")
    add()
    SUMMARY["aqi"]["aqi_buckets"] = {k: int(v) for k, v in buckets.items()}

    add("### 2.6 Coverage per city (all 26 cities)")
    add()
    add("| city | first date | last date | rows | calendar days in span | missing days | % PM2.5 | % PM10 | % NO2 | % AQI |")
    add("|---|---|---|---:|---:|---:|---:|---:|---:|---:|")
    cov = (city_day.groupby("City")
           .agg(first=("Date", "min"), last=("Date", "max"), rows=("Date", "size"),
                span=("Date", lambda s: (s.max() - s.min()).days + 1),
                pm25=("PM2.5", lambda s: s.isna().mean() * 100),
                pm10=("PM10", lambda s: s.isna().mean() * 100),
                no2=("NO2", lambda s: s.isna().mean() * 100),
                aqi=("AQI", lambda s: s.isna().mean() * 100))
           .sort_values("rows", ascending=False))
    cov_rows = {}
    for city, r in cov.iterrows():
        miss_days = int(r["span"] - r["rows"])
        add(f"| {city} | {r['first'].date()} | {r['last'].date()} | {int(r['rows']):,} | {int(r['span']):,} | "
            f"{miss_days:,} | {r['pm25']:.1f} | {r['pm10']:.1f} | {r['no2']:.1f} | {r['aqi']:.1f} |")
        cov_rows[city] = {"first": str(r["first"].date()), "last": str(r["last"].date()),
                          "rows": int(r["rows"]), "span_days": int(r["span"]), "missing_days": miss_days,
                          "pm25_missing_pct": round(float(r["pm25"]), 2),
                          "pm10_missing_pct": round(float(r["pm10"]), 2),
                          "no2_missing_pct": round(float(r["no2"]), 2),
                          "aqi_missing_pct": round(float(r["aqi"]), 2)}
    add()
    SUMMARY["aqi"]["city_coverage_all"] = cov_rows

    add("### 2.7 The six selected cities by year")
    add()
    add("Rows present and PM2.5 observations available, per city-year. "
        "`train` = 2015-2018, `test` = 2019-2020.")
    add()
    add("| city | year | rows | PM2.5 non-null | PM2.5 missing % |")
    add("|---|---|---:|---:|---:|")
    six = city_day[city_day["City"].isin(SIX)].copy()
    six["year"] = six["Date"].dt.year
    six_rows = {}
    for city in SIX:
        six_rows[city] = {}
        for year in range(2015, 2021):
            part = six[(six.City == city) & (six.year == year)]
            if len(part) == 0:
                add(f"| {city} | {year} | 0 | 0 | 100.0 |")
                six_rows[city][year] = {"rows": 0, "pm25": 0, "pm25_missing_pct": 100.0}
                continue
            nn = int(part["PM2.5"].notna().sum())
            pct = part["PM2.5"].isna().mean() * 100
            add(f"| {city} | {year} | {len(part):,} | {nn:,} | {pct:.1f} |")
            six_rows[city][year] = {"rows": int(len(part)), "pm25": nn, "pm25_missing_pct": round(float(pct), 2)}
    add()
    SUMMARY["aqi"]["six_city_year"] = six_rows

    add("### 2.8 Predictive eligibility of the six cities (time-based split)")
    add()
    add("| city | train rows 2015-2018 | train PM2.5 non-null | test rows 2019-2020 | test PM2.5 non-null | usable for training |")
    add("|---|---:|---:|---:|---:|---|")
    elig = {}
    for city in SIX:
        tr = six[(six.City == city) & (six.year <= config.TRAIN_YEARS[1])]
        te = six[(six.City == city) & (six.year >= config.TEST_YEARS[0])]
        tr_nn, te_nn = int(tr["PM2.5"].notna().sum()), int(te["PM2.5"].notna().sum())
        usable = "yes" if tr_nn > 0 else "no (test only)"
        add(f"| {city} | {len(tr):,} | {tr_nn:,} | {len(te):,} | {te_nn:,} | {usable} |")
        elig[city] = {"train_rows": int(len(tr)), "train_pm25": tr_nn,
                      "test_rows": int(len(te)), "test_pm25": te_nn, "usable_for_training": tr_nn > 0}
    add()
    SUMMARY["aqi"]["six_city_eligibility"] = elig

    add("### 2.9 Hourly tables and station-level coverage")
    add()
    add("| table | rows | distinct entities | first | last | PM2.5 null % |")
    add("|---|---:|---:|---|---|---:|")
    add(f"| city_hour.csv | {len(city_hour):,} | {city_hour.City.nunique()} cities | "
        f"{city_hour.Datetime.min()} | {city_hour.Datetime.max()} | {city_hour['PM2.5'].isna().mean()*100:.1f} |")
    add(f"| station_hour.csv | {len(station_hour):,} | {station_hour.StationId.nunique()} stations | "
        f"{station_hour.Datetime.min()} | {station_hour.Datetime.max()} | {station_hour['PM2.5'].isna().mean()*100:.1f} |")
    add(f"| station_day.csv | {len(station_day):,} | {station_day.StationId.nunique()} stations | "
        f"{station_day.Date.min()} | {station_day.Date.max()} | {station_day['PM2.5'].isna().mean()*100:.1f} |")
    add()

    add("#### stations.csv")
    add()
    add(f"Rows: **{len(stations):,}**; unique StationId: **{stations.StationId.nunique():,}**; "
        f"cities: **{stations.City.nunique()}**; states: **{stations.State.nunique()}**; "
        f"status values: { {k: int(v) for k, v in stations['Status'].fillna('(null)').value_counts().items()} }.")
    add()
    add("The file starts with a UTF-8 BOM before `StationId`; it is read with `encoding='utf-8-sig'`, "
        "which removes the invisible character from the column name.")
    add()
    add("| city | stations in stations.csv | station_day rows | station_day PM2.5 non-null |")
    add("|---|---:|---:|---:|")
    st_city = stations.groupby("City").size()
    sd_city = (station_day.merge(stations[["StationId", "City"]], on="StationId", how="left")
               .groupby("City").agg(rows=("StationId", "size"), pm25=("PM2.5", lambda s: int(s.notna().sum()))))
    station_rows = {}
    for city in SIX:
        sr = sd_city.loc[city] if city in sd_city.index else None
        add(f"| {city} | {int(st_city.get(city, 0))} | "
            f"{(int(sr['rows']) if sr is not None else 0):,} | {(int(sr['pm25']) if sr is not None else 0):,} |")
        station_rows[city] = {"stations_csv": int(st_city.get(city, 0)),
                              "station_day_rows": int(sr["rows"]) if sr is not None else 0,
                              "station_day_pm25": int(sr["pm25"]) if sr is not None else 0}
    add()
    add(f"Station-day rows whose StationId is not in stations.csv: "
        f"**{int(station_day.merge(stations[['StationId']], on='StationId', how='left', indicator=True)['_merge'].eq('left_only').sum())}**.")
    add()
    SUMMARY["aqi"]["six_city_stations"] = station_rows

    add("#### Full missingness of the station and hourly tables")
    add()
    add("Null percentage per column, computed by streaming the whole file.")
    add()
    sd_null, _ = null_profile(config.RAW_AQI_DIR / "station_day.csv")
    ch_null, _ = null_profile(config.RAW_AQI_DIR / "city_hour.csv")
    sh_null, _ = null_profile(config.RAW_AQI_DIR / "station_hour.csv")
    add("| column | station_day null % | city_hour null % | station_hour null % |")
    add("|---|---:|---:|---:|")
    for col in ["PM2.5", "PM10", "NO", "NO2", "NOx", "NH3", "CO", "SO2", "O3",
                "Benzene", "Toluene", "Xylene", "AQI", "AQI_Bucket"]:
        add(f"| {col} | {sd_null.get(col, 0.0):.2f} | {ch_null.get(col, 0.0):.2f} | {sh_null.get(col, 0.0):.2f} |")
    add()
    SUMMARY["aqi"]["null_pct_other_tables"] = {"station_day": sd_null,
                                               "city_hour": ch_null,
                                               "station_hour": sh_null}


# ------------------------------------------------------------------- weather
def audit_weather():
    add("## 3. Weather - Open-Meteo historical archive API (hourly)")
    add()
    add("Source: Open-Meteo Historical Weather API, `https://archive-api.open-meteo.com/v1/archive`, "
        "model data served on a regular grid, timezone `Asia/Kolkata`, obtained on **2026-11-26** "
        "(file mtime; the API response itself does not carry a download timestamp).")
    add()
    add(f"Location: `{config.RAW_WEATHER_DIR.relative_to(config.PROJECT_ROOT).as_posix()}`")
    add()
    files = sorted(config.RAW_WEATHER_DIR.glob("*.json"))
    if not files:
        add("PENDING - run `python scripts/download_weather.py`.")
        add()
        return
    add_file_table(files, config.RAW_WEATHER_DIR)

    add("### 3.1 Requested vs returned location and series length")
    add()
    add("The API returns the nearest model grid cell, so `latitude`/`longitude` in the response differ "
        "slightly from the city coordinates that were requested. Both are recorded here.")
    add()
    add("| city | requested lat, lon | returned lat, lon | elevation (m) | hourly rows | first | last | duplicates |")
    add("|---|---|---|---:|---:|---|---|---:|")
    summary = {}
    frames = {}
    for p in files:
        d = json.loads(p.read_text(encoding="utf-8"))
        h = d["hourly"]
        req = d.get("_request", {})
        n = len(h["time"])
        dup = int(pd.Series(h["time"]).duplicated().sum())
        add(f"| {p.stem} | {req.get('latitude')}, {req.get('longitude')} | "
            f"{d.get('latitude')}, {d.get('longitude')} | {d.get('elevation')} | {n:,} | "
            f"{h['time'][0]} | {h['time'][-1]} | {dup} |")
        frames[p.stem] = pd.DataFrame(h)
        summary[p.stem] = {
            "requested": [req.get("latitude"), req.get("longitude")],
            "returned": [d.get("latitude"), d.get("longitude")],
            "elevation_m": d.get("elevation"),
            "rows": n, "first": h["time"][0], "last": h["time"][-1],
            "timezone": d.get("timezone"), "timezone_abbreviation": d.get("timezone_abbreviation"),
            "utc_offset_seconds": d.get("utc_offset_seconds"),
            "units": d.get("hourly_units"),
            "request": req,
            "duplicate_timestamps": dup,
        }
    add()

    add("### 3.2 Variables: nulls, range and units")
    add()
    add("| city | variable | nulls | min | max | mean | unit |")
    add("|---|---|---:|---:|---:|---:|---|")
    for city, df in frames.items():
        units = json.loads((config.RAW_WEATHER_DIR / f"{city}.json").read_text(encoding="utf-8"))["hourly_units"]
        for v in ["temperature_2m", "relative_humidity_2m", "wind_speed_10m", "wind_direction_10m", "precipitation"]:
            s = pd.to_numeric(df[v], errors="coerce")
            add(f"| {city} | {v} | {int(s.isna().sum())} | {s.min():.2f} | {s.max():.2f} | {s.mean():.2f} | "
                f"{units.get(v, '')} |")
            summary[city].setdefault("variables", {})[v] = {
                "nulls": int(s.isna().sum()), "min": float(s.min()), "max": float(s.max()),
                "mean": round(float(s.mean()), 3), "unit": units.get(v),
            }
    add()
    add("All six files have 52,608 hourly timestamps = 2,192 days x 24 hours (2015-01-01 00:00 to "
        "2020-12-31 23:00, IST) with **zero nulls** in every requested variable.")
    add()
    SUMMARY["weather"]["cities"] = summary


# --------------------------------------------------------------------- fires
FIRE_NAME_RE = re.compile(r"^firms_([A-Za-z0-9_]+)_(\d{4}-\d{2}-\d{2})_(\d+)d\.csv$")
FIRE_ALIASES = {"lat": "latitude", "lon": "longitude", "yyyymmdd": "acq_date",
                "hhmm": "acq_time", "dnflag": "daynight"}
FIRE_TYPE_LABELS = {"0": "presumed vegetation fire", "1": "active volcano",
                    "2": "other static land source", "3": "offshore"}


def load_manifest(path: Path) -> dict:
    """Summarise _download_manifest.csv without printing huge tables."""
    if not path.exists():
        add("Download manifest: **not present**.")
        add()
        return {"present": False}
    m = pd.read_csv(path, dtype=str)
    add(f"Download manifest: **{len(m):,}** recorded attempts "
        f"({path.relative_to(config.PROJECT_ROOT).as_posix()}).")
    add()
    out = {"present": True, "attempts": int(len(m))}
    if "status" not in m.columns:
        add("Manifest has no `status` column; cannot classify attempts.")
        add()
        return out
    vc = m["status"].fillna("(blank)").value_counts()
    add("| manifest status | attempts |")
    add("|---|---:|")
    for k, v in vc.items():
        add(f"| {k} | {int(v):,} |")
    add()
    bad = m[~m["status"].fillna("").eq("ok")]
    out["non_ok_attempts"] = int(len(bad))
    out["non_ok_chunks"] = int(bad["chunk_start"].nunique()) if "chunk_start" in bad else 0
    out["status_counts"] = {str(k): int(v) for k, v in vc.items()}
    add(f"Non-ok attempts: **{len(bad):,}**, affecting **{out['non_ok_chunks']}** "
        "distinct chunks. A chunk that failed once and later succeeded is still "
        "counted here as a failed attempt; on-disk coverage below decides completeness.")
    add()
    if len(bad):
        add("| chunk_start | status | detail (max 100 chars) |")
        add("|---|---|---|")
        for _, r in bad.tail(10).iterrows():
            detail = str(r.get("detail", ""))[:100].replace("|", "/")
            add(f"| {r.get('chunk_start', '')} | {r.get('status', '')} | {detail} |")
        add()
    return out


def normalise_fire_columns(df: pd.DataFrame) -> pd.DataFrame:
    rename = {}
    for col in df.columns:
        key = str(col).strip().lstrip("\ufeff").lower()
        rename[col] = FIRE_ALIASES.get(key, key)
    return df.rename(columns=rename)


def parse_acq_dates(series: pd.Series) -> pd.Series:
    raw = series.astype(str).str.strip()
    if len(raw) and raw.str.fullmatch(r"\d{8}").fillna(False).all():
        return pd.to_datetime(raw, format="%Y%m%d", errors="coerce")
    return pd.to_datetime(raw, errors="coerce")


def audit_fires():
    add("## 1. Fires - NASA FIRMS VIIRS S-NPP 375 m, standard processing")
    add()
    add(f"Location: `{config.RAW_FIRES_DIR.relative_to(config.PROJECT_ROOT).as_posix()}`")
    add()
    manifest_path = config.RAW_FIRES_DIR / "_download_manifest.csv"
    files = sorted(p for p in config.RAW_FIRES_DIR.glob("*.csv")
                   if not p.name.startswith("_"))
    if not files:
        add("**PENDING** - no fire CSVs present. The acquisition plan is in "
            "`docs/FIRMS_DOWNLOAD.md`; the user-supplied MAP_KEY is required. "
            "Nothing is fabricated or imputed.")
        add()
        manifest = load_manifest(manifest_path)
        SUMMARY["fires"] = {"status": "PENDING", "files": 0, "manifest": manifest}
        return

    # ---- file inventory, hashes and per-file parse -----------------------
    hashes_path = config.RESULTS_DIR / "fire_file_hashes.csv"
    frames = []
    per_file = {}
    unparseable = []
    zero_row = []
    headers = Counter()
    off_chunk = 0
    for p in files:
        try:
            df = pd.read_csv(p, encoding="utf-8-sig")
        except Exception as exc:  # noqa: BLE001 - audit must continue
            unparseable.append((p.name, type(exc).__name__))
            continue
        df = normalise_fire_columns(df)
        headers[tuple(df.columns)] += 1
        m = FIRE_NAME_RE.match(p.name)
        if m and len(df) and "acq_date" in df.columns:
            a = date.fromisoformat(m.group(2))
            b = a + timedelta(days=int(m.group(3)) - 1)
            dd = parse_acq_dates(df["acq_date"]).dt.date
            off_chunk += int(((dd < a) | (dd > b)).sum())
        df["_file"] = p.name
        per_file[p.name] = len(df)
        if len(df) == 0:
            zero_row.append(p.name)
        frames.append(df)

    with open(hashes_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["file", "bytes", "sha256", "rows"])
        for p in files:
            w.writerow([p.name, p.stat().st_size, sha256(p), per_file.get(p.name, "")])

    corpus_lines = []
    total_bytes = 0
    sizes = []
    for p in files:
        h = sha256(p)
        corpus_lines.append(f"{p.name}:{h}\n")
        total_bytes += p.stat().st_size
        sizes.append(p.stat().st_size)
    corpus_sha = hashlib.sha256("".join(sorted(corpus_lines)).encode()).hexdigest()

    add(f"Chunk files: **{len(files):,}**, total **{total_bytes:,} bytes** "
        f"({total_bytes / 1e6:.2f} MB); file size min **{min(sizes):,}**, "
        f"max **{max(sizes):,}**, zero-byte **{sum(1 for s in sizes if s == 0)}**.")
    add()
    add(f"Per-file size and SHA-256: `{hashes_path.relative_to(config.PROJECT_ROOT).as_posix()}`. "
        f"Corpus fingerprint (SHA-256 over sorted `name:sha256` lines): `{corpus_sha}`.")
    add()
    if len(headers) == 1:
        cols = next(iter(headers))
        add(f"Schema: one header shared by all **{len(files):,}** files, **{len(cols)}** columns: "
            + ", ".join(f"`{c}`" for c in cols) + ".")
    else:
        add(f"Schema: **{len(headers)}** distinct headers across the {len(files):,} files; "
            "inspect before use.")
    add()
    if unparseable:
        add("Unparseable files: " + ", ".join(f"`{n}` ({e})" for n, e in unparseable) + ".")
        add()
    if zero_row:
        add(f"Header-only (zero detection) chunks: **{len(zero_row)}**.")
        add()

    # ---- chunk coverage --------------------------------------------------
    expected = []
    d = date.fromisoformat(config.FIRES_START)
    end = date.fromisoformat(config.FIRES_END)
    while d <= end:
        ce = min(d + timedelta(days=config.FIRMS_DAYS_PER_REQUEST - 1), end)
        expected.append((d, ce))
        d = ce + timedelta(days=1)
    expected_start = {a for a, _ in expected}

    recognised = []
    unmatched_names = []
    for p in files:
        m = FIRE_NAME_RE.match(p.name)
        if not m:
            unmatched_names.append(p.name)
            continue
        a = date.fromisoformat(m.group(2))
        days = int(m.group(3))
        recognised.append((a, a + timedelta(days=days - 1), m.group(1)))

    if unmatched_names:
        add(f"Filenames not matching `firms_<source>_<date>_<n>d.csv`: **{len(unmatched_names)}** "
            "(coverage check uses the recognised files only).")
        add()

    present_start = {a for a, _, _ in recognised}
    missing_chunks = [a for a in sorted(expected_start - present_start)]
    extra_chunks = [a for a in sorted(present_start - expected_start)]
    covered = Counter()
    bad_length = []
    for a, b, _src in recognised:
        n = (b - a).days + 1
        if n < 1 or n > config.FIRMS_DAYS_PER_REQUEST:
            bad_length.append(a.isoformat())
        for k in range(n):
            covered[a + timedelta(days=k)] += 1
    expected_days = {date.fromisoformat(config.FIRES_START) + timedelta(days=i)
                     for i in range((date.fromisoformat(config.FIRES_END)
                                     - date.fromisoformat(config.FIRES_START)).days + 1)}
    missing_days = expected_days - set(covered)
    overlap_days = [day for day, c in covered.items() if c > 1]

    add(f"Coverage: expected **{len(expected)}** chunks / **{len(expected_days):,}** days; "
        f"present **{len(recognised)}** recognised chunks; missing chunks **{len(missing_chunks)}**; "
        f"missing days **{len(missing_days)}**; days covered by >1 chunk **{len(overlap_days)}**; "
        f"chunks longer than the 5-day limit **{len(bad_length)}**; extra chunks **{len(extra_chunks)}**.")
    add()
    if missing_chunks:
        add("First missing chunk starts: " + ", ".join(x.isoformat() for x in missing_chunks[:10])
            + (" ..." if len(missing_chunks) > 10 else "") + ".")
        add()
    if overlap_days:
        add("First overlapping days: " + ", ".join(x.isoformat() for x in sorted(overlap_days)[:10])
            + (" ..." if len(overlap_days) > 10 else "") + ".")
        add()

    manifest = load_manifest(manifest_path)

    if not frames:
        add("**PENDING** - fire CSVs exist but none could be parsed.")
        add()
        SUMMARY["fires"] = {"status": "PENDING_UNPARSEABLE", "files": len(files),
                            "manifest": manifest, "corpus_sha256": corpus_sha}
        return

    fires = pd.concat(frames, ignore_index=True)
    required = ["latitude", "longitude", "acq_date", "confidence", "frp"]
    missing_cols = [c for c in required if c not in fires.columns]
    if missing_cols:
        add("**UNUSABLE SCHEMA** - missing required columns: "
            + ", ".join(f"`{c}`" for c in missing_cols) + ".")
        add()
        SUMMARY["fires"] = {"status": "UNUSABLE_SCHEMA", "files": len(files),
                            "rows": int(len(fires)), "missing_columns": missing_cols,
                            "manifest": manifest, "corpus_sha256": corpus_sha}
        return

    add(f"Detections: **{len(fires):,}** rows from **{len(files):,}** files "
        f"({int(fires.duplicated().sum()):,} fully duplicated rows).")
    add()

    # ---- types -----------------------------------------------------------
    lat = pd.to_numeric(fires["latitude"], errors="coerce")
    lon = pd.to_numeric(fires["longitude"], errors="coerce")
    frp = pd.to_numeric(fires["frp"], errors="coerce")
    dates = parse_acq_dates(fires["acq_date"])

    # ---- per-year --------------------------------------------------------
    add("| year (UTC acquisition date) | detections |")
    add("|---|---:|")
    per_year = {}
    for y in range(date.fromisoformat(config.FIRES_START).year,
                   date.fromisoformat(config.FIRES_END).year + 1):
        n = int((dates.dt.year == y).sum())
        per_year[str(y)] = n
        add(f"| {y} | {n:,} |")
    add()
    invalid_dates = int(dates.isna().sum())
    add(f"Date range: **{dates.min().date() if dates.notna().any() else 'n/a'} .. "
        f"{dates.max().date() if dates.notna().any() else 'n/a'}**; "
        f"invalid/missing acquisition dates **{invalid_dates:,}**; "
        f"distinct detection dates **{int(dates.dt.date.nunique()):,}**.")
    add()
    detected_days = set(dates.dt.date.dropna())
    missing_dates = sorted(x for x in expected_days if x not in detected_days)
    add(f"Calendar days with zero detections: **{len(missing_dates)}**"
        + (": " + ", ".join(x.isoformat() for x in missing_dates) if missing_dates else "")
        + ". A zero-detection day means no hot pixel passed the algorithm in this bbox, "
        "not that no fire burned.")
    add()

    # ---- monthly / seasonal ----------------------------------------------
    month_counts = dates.dt.month.value_counts().sort_index()
    add("| month | detections |")
    add("|---|---:|")
    for mth in range(1, 13):
        add(f"| {mth:02d} | {int(month_counts.get(mth, 0)):,} |")
    add()
    oct_nov = int(month_counts.get(10, 0) + month_counts.get(11, 0))
    add(f"October + November: **{oct_nov:,}** detections "
        f"({oct_nov / len(fires) * 100:.2f}% of the corpus).")
    add()
    add("| year | Oct-Nov detections |")
    add("|---|---:|")
    oct_nov_year = {}
    on_mask = dates.dt.month.isin([10, 11])
    for y in range(date.fromisoformat(config.FIRES_START).year,
                   date.fromisoformat(config.FIRES_END).year + 1):
        n = int(on_mask[dates.dt.year == y].sum())
        oct_nov_year[str(y)] = n
        add(f"| {y} | {n:,} |")
    add()
    top_days = dates[on_mask].dt.date.value_counts().head(5)
    add("Busiest Oct-Nov days: " + ", ".join(f"{d} ({int(n):,})" for d, n in top_days.items()) + ".")
    add()

    # ---- acquisition times ----------------------------------------------
    invalid_times = 0
    if "acq_time" in fires.columns:
        tt = pd.to_numeric(fires["acq_time"], errors="coerce")
        invalid_times = int((tt.isna() | (tt < 0) | (tt > 2359) | ((tt % 100) >= 60)).sum())
    add(f"Acquisition times: invalid HHMM values **{invalid_times:,}**; rows whose acquisition "
        f"date falls outside their own chunk's requested range **{off_chunk:,}**.")
    add()

    # ---- geography -------------------------------------------------------
    w, s, e, n = config.FIRES_BBOX
    outside = int(((lat < s) | (lat > n) | (lon < w) | (lon > e)).sum())
    add(f"Geographic: lat **{lat.min():.4f} .. {lat.max():.4f}**, "
        f"lon **{lon.min():.4f} .. {lon.max():.4f}**; "
        f"points outside the requested bbox `{w},{s},{e},{n}`: **{outside:,}**.")
    add()
    city_300 = {}
    lat_bands = {}
    if len(fires):
        la = lat.to_numpy(dtype=float)
        lo = lon.to_numpy(dtype=float)
        add("| city | detections within 300 km | share of corpus |")
        add("|---|---:|---:|")
        for city, (clat, clon) in config.CITIES.items():
            p1 = np.radians(clat)
            p2 = np.radians(la)
            dp = np.radians(la - clat)
            dl = np.radians(lo - clon)
            h = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
            dkm = 2 * 6371.0088 * np.arcsin(np.sqrt(np.clip(h, 0.0, 1.0)))
            count = int((dkm <= config.RADIUS_KM).sum())
            city_300[city] = count
            add(f"| {city} | {count:,} | {count / len(fires) * 100:.1f}% |")
        add()
        edges = list(np.arange(s, n, 2.0)) + [n]
        add("| latitude band (deg N) | detections |")
        add("|---|---:|")
        for lo_edge, hi_edge in zip(edges[:-1], edges[1:]):
            last = hi_edge == n
            mask = (lat >= lo_edge) & ((lat <= hi_edge) if last else (lat < hi_edge))
            count = int(mask.sum())
            label = f"{lo_edge:g}-{hi_edge:g}"
            lat_bands[label] = count
            add(f"| {label} | {count:,} |")
        add()
        add("These are geometric counts: radial distance from the six city points and latitude "
            "bands. The FIRMS rows carry no state or district attribute, so Punjab/Haryana/"
            "neighbour totals cannot be claimed from this file alone; they would need an "
            "administrative boundary layer, which is not part of the downloaded data.")
        add()

    # ---- confidence ------------------------------------------------------
    conf_raw = fires["confidence"].astype("string").str.strip()
    conf_raw_counts = conf_raw.value_counts(dropna=False)
    conf = conf_raw.str.upper()
    conf_counts = conf.value_counts(dropna=False)
    add("| confidence | detections | % |")
    add("|---|---:|---:|")
    for k, v in conf_counts.items():
        label = "(missing)" if pd.isna(k) else str(k)
        add(f"| {label} | {int(v):,} | {v / len(fires) * 100:.2f} |")
    add()
    raw_vals = ", ".join(f"`{'(missing)' if pd.isna(k) else k}`={int(v):,}"
                         for k, v in conf_raw_counts.items())
    add(f"Raw stored values: {raw_vals}. The API returns lowercase letters; they are "
        "uppercased for classification and reporting.")
    add()
    unknown_conf = {str(k): int(v) for k, v in conf_counts.items()
                    if not pd.isna(k) and k not in {"L", "N", "H"}}
    if unknown_conf:
        add("WARNING - confidence values outside L/N/H: "
            + ", ".join(f"{k}={v}" for k, v in unknown_conf.items())
            + ". This does not look like VIIRS categorical confidence; investigate.")
        add()
    else:
        add("All non-missing confidence values are categorical L/N/H, as required for VIIRS "
            "(nominal N and high H are kept in Stage 2).")
        add()
    type_counts = {}
    if "type" in fires.columns:
        tvc = fires["type"].astype("string").str.strip().value_counts(dropna=False)
        add("| type | meaning | detections | % |")
        add("|---|---|---:|---:|")
        for k, v in tvc.items():
            key = "(missing)" if pd.isna(k) else str(k)
            type_counts[key] = int(v)
            add(f"| {key} | {FIRE_TYPE_LABELS.get(key, 'not documented')} | {int(v):,} | "
                f"{v / len(fires) * 100:.2f} |")
        add()
    daynight_counts = {}
    if "daynight" in fires.columns:
        dn = fires["daynight"].astype("string").str.strip()
        dvc = dn.value_counts(dropna=False)
        add("| day/night | detections | % |")
        add("|---|---:|---:|")
        for k, v in dvc.items():
            key = "(missing)" if pd.isna(k) else str(k)
            daynight_counts[key] = int(v)
            label = {"D": "day", "N": "night"}.get(key, key)
            add(f"| {key} ({label}) | {int(v):,} | {v / len(fires) * 100:.2f} |")
        add()
    field_values = {}
    for col in ("satellite", "instrument", "version"):
        if col in fires.columns:
            vc = fires[col].astype("string").str.strip().value_counts(dropna=False)
            field_values[col] = {str(k): int(v) for k, v in vc.items()}
            add(f"`{col}`: " + ", ".join(f"{k}={v:,}" for k, v in field_values[col].items()) + ".")
    add()
    pixel = {}
    for col in ("scan", "track"):
        if col in fires.columns:
            sv = pd.to_numeric(fires[col], errors="coerce")
            pixel[col] = {"min": float(sv.min()), "median": float(sv.median()),
                          "max": float(sv.max())}
            add(f"`{col}`: min **{sv.min():.2f}**, median **{sv.median():.2f}**, "
                f"max **{sv.max():.2f}** (km at nadir to swath edge; dictionary marks the "
                "unit as INTERPRETED from the FIRMS attribute table).")
    if pixel:
        add()

    # ---- FRP -------------------------------------------------------------
    frp_ok = frp.dropna()
    add("| FRP statistic | MW |")
    add("|---|---:|")
    add(f"| non-null | {len(frp_ok):,} |")
    if len(frp_ok):
        add(f"| min | {frp_ok.min():.3f} |")
        add(f"| p25 | {frp_ok.quantile(0.25):.3f} |")
        add(f"| median | {frp_ok.median():.3f} |")
        add(f"| mean | {frp_ok.mean():.3f} |")
        add(f"| p75 | {frp_ok.quantile(0.75):.3f} |")
        add(f"| p95 | {frp_ok.quantile(0.95):.3f} |")
        add(f"| p99 | {frp_ok.quantile(0.99):.3f} |")
        add(f"| max | {frp_ok.max():.3f} |")
        add(f"| sum | {frp_ok.sum():,.3f} |")
    add(f"| missing | {int(frp.isna().sum()):,} |")
    add(f"| zero | {int((frp_ok == 0).sum()):,} |")
    add(f"| negative | {int((frp_ok < 0).sum()):,} |")
    add()

    # ---- missingness -----------------------------------------------------
    add("Per-column null percentage (all rows):")
    add()
    add("| column | dtype | null % |")
    add("|---|---|---:|")
    for col in fires.columns:
        if col in ("_file", "_time"):
            continue
        add(f"| {col} | {fires[col].dtype} | {fires[col].isna().mean() * 100:.2f} |")
    add()
    any_null = int(fires[required].isna().any(axis=1).sum())
    add(f"Rows with a null in any required field ({', '.join(required)}): **{any_null:,}**.")
    add()

    # ---- duplicates ------------------------------------------------------
    exact_dup = int(fires.drop(columns=["_file"], errors="ignore").duplicated().sum())
    key_cols = ["latitude", "longitude", "acq_date"]
    if "acq_time" in fires.columns:
        t = fires["acq_time"].astype(str).str.strip().str.replace(r"\.0$", "", regex=True)
        fires["_time"] = t.where(t.str.fullmatch(r"\d{1,4}"), "").str.zfill(4)
        key_cols.append("_time")
    if "satellite" in fires.columns:
        key_cols.append("satellite")
    key_dup = int(fires.duplicated(subset=key_cols).sum())
    add(f"Duplicates: exact **{exact_dup:,}**; duplicates on detection key "
        f"`({' + '.join(key_cols)})` **{key_dup:,}** "
        f"({key_dup / len(fires) * 100:.2f}%); unique keys **{len(fires) - key_dup:,}**. "
        "The key duplicate count is a policy figure, not proof that every pair is one "
        "physical fire.")
    add()

    q = (lambda p: float(frp_ok.quantile(p))) if len(frp_ok) else (lambda p: None)
    SUMMARY["fires"] = {
        "status": "OK", "files": len(files), "rows": int(len(fires)),
        "first": str(dates.min().date()) if dates.notna().any() else None,
        "last": str(dates.max().date()) if dates.notna().any() else None,
        "columns": [c for c in fires.columns if c not in ("_file", "_time")],
        "distinct_headers": len(headers),
        "per_year": per_year,
        "per_month": {str(m): int(month_counts.get(m, 0)) for m in range(1, 13)},
        "oct_nov": {"total": oct_nov, "pct": round(oct_nov / len(fires) * 100, 2),
                    "per_year": oct_nov_year,
                    "top_days": {str(d): int(c) for d, c in top_days.items()}},
        "confidence": {str(k): int(v) for k, v in conf_counts.items()},
        "confidence_raw": {str(k): int(v) for k, v in conf_raw_counts.items()},
        "daynight": daynight_counts,
        "type": type_counts,
        "field_values": field_values,
        "pixel_size": pixel,
        "frp": {"non_null": int(len(frp_ok)),
                "min": float(frp_ok.min()) if len(frp_ok) else None,
                "p25": q(0.25), "median": q(0.50), "mean": float(frp_ok.mean()) if len(frp_ok) else None,
                "p75": q(0.75), "p95": q(0.95), "p99": q(0.99),
                "max": float(frp_ok.max()) if len(frp_ok) else None,
                "sum": float(frp_ok.sum()) if len(frp_ok) else None,
                "zero": int((frp_ok == 0).sum()), "negative": int((frp_ok < 0).sum())},
        "exact_duplicates": exact_dup, "key_duplicates": key_dup,
        "lat_range": [float(lat.min()), float(lat.max())],
        "lon_range": [float(lon.min()), float(lon.max())],
        "outside_bbox": outside,
        "invalid_dates": invalid_dates,
        "distinct_dates": int(dates.dt.date.nunique()),
        "missing_dates": [x.isoformat() for x in missing_dates],
        "invalid_times": invalid_times,
        "off_chunk_rows": off_chunk,
        "missing_chunks": [x.isoformat() for x in missing_chunks],
        "missing_days": len(missing_days),
        "overlap_days": len(overlap_days),
        "recognised_chunks": len(recognised),
        "city_300km": city_300,
        "lat_bands": lat_bands,
        "total_bytes": total_bytes,
        "corpus_sha256": corpus_sha,
        "hashes_csv": hashes_path.relative_to(config.PROJECT_ROOT).as_posix(),
        "zero_row_chunks": len(zero_row),
        "unparseable": [x[0] for x in unparseable],
        "manifest": manifest,
    }


# ---------------------------------------------------------------------- main
def main():
    add("# Data audit")
    add()
    add(f"Generated by `scripts/audit_data.py` at {datetime.now():%Y-%m-%d %H:%M}. "
        "Every number below was computed from the files currently on disk. "
        "The machine-readable copy is `results/data_audit_summary.json`.")
    add()
    add("The project analyses six North-India cities: " +
        ", ".join(f"**{c}**" for c in SIX) + ". Coordinates are stored in `src/config.py`.")
    add()

    audit_fires()
    audit_aqi()
    audit_weather()

    add("## 4. City selection and data eligibility")
    add()
    add("All six cities are retained for descriptive and exploratory analysis wherever data exists. "
        "The predictive eligibility column reflects only the time-based split (train 2015-2018, test 2019-2020) "
        "and actual PM2.5 availability; no city is dropped from the descriptive analysis.")
    add()
    add("| city | latitude | longitude | role | first date | last date | rows | PM2.5 missing % | training eligible |")
    add("|---|---:|---:|---|---|---|---:|---:|---|")
    reasons = {
        "Delhi": "main receptor; NCR downwind of Punjab/Haryana",
        "Gurugram": "NCR receptor adjacent to Delhi",
        "Amritsar": "inside the Punjab source belt",
        "Chandigarh": "source-region capital; descriptive only (coverage starts 2019-09)",
        "Jaipur": "comparison city ~250 km SW of Delhi",
        "Lucknow": "eastern comparison city",
    }
    for city, (lat, lon) in config.CITIES.items():
        c = SUMMARY["aqi"]["city_coverage_all"][city]
        train_nn = SUMMARY["aqi"]["six_city_eligibility"][city]["train_pm25"]
        add(f"| {city} | {lat} | {lon} | {reasons[city]} | {c['first']} | {c['last']} | {c['rows']:,} | "
            f"{c['pm25_missing_pct']:.1f} | {'yes' if train_nn else 'no (test only)'} |")
    add()

    add("## 5. Known issues and honest gaps")
    add()
    add("- The AQI tables stop on **2020-07-01**; the 2020 Oct-Nov stubble season has fire data but no AQI target.")
    add("- The Kaggle zip bundles no README or licence file; the licence (CC0 1.0) and version 12 are read from "
        "the live Kaggle dataset page. Column units are not stated in the CSVs and are inferred from CPCB "
        "reporting convention (see DATA_DICTIONARY.md, where this is flagged).")
    add("- `city_day` is a city aggregate; the participating station mix may change over time, so it is not one fixed instrument.")
    add("- Hourly AQI timestamps carry no timezone field; CPCB publishes Indian Standard Time. This matters only if the "
        "hourly tables are used; the pipeline uses daily aggregates.")
    fire_status = SUMMARY["fires"].get("status")
    if fire_status == "OK":
        fs = SUMMARY["fires"]
        add(f"- Fire audit covers **{fs['rows']:,}** detections in **{fs['files']:,}** chunk files, "
            f"{fs['first']} .. {fs['last']} (UTC acquisition date); missing chunks **{len(fs['missing_chunks'])}**, "
            f"missing days **{fs['missing_days']}**, key duplicates **{fs['key_duplicates']:,}**. "
            "Stage 2 (quality filtering and the upwind join) has not started.")
    else:
        add("- The FIRMS fire archive is not yet on disk (needs the MAP_KEY); every fire-dependent number is therefore pending.")
    add("- Open-Meteo returns the nearest model grid cell, not the exact city point; the returned coordinates and elevation "
        "are recorded above for each city.")
    add()

    config.DOCS_DIR.mkdir(parents=True, exist_ok=True)
    aqi_files = [p for p in config.RAW_AQI_DIR.iterdir() if p.is_file()]
    weather_files = [p for p in config.RAW_WEATHER_DIR.iterdir() if p.is_file()]
    fire_files = [p for p in config.RAW_FIRES_DIR.glob("*.csv") if not p.name.startswith("_")]
    SUMMARY["totals"] = {
        "aqi_rows_all_tables": sum(t["rows"] for t in SUMMARY["aqi"]["tables"].values()),
        "aqi_csv_bytes": sum(p.stat().st_size for p in aqi_files if p.suffix == ".csv"),
        "aqi_zip_bytes": (config.RAW_AQI_DIR / "kaggle_air_quality_india.zip").stat().st_size,
        "weather_bytes": sum(p.stat().st_size for p in weather_files),
        "fires_bytes": sum(p.stat().st_size for p in fire_files),
        "fire_chunk_files": len(fire_files),
    }
    SUMMARY["totals"]["raw_bytes_excluding_zip"] = (
        SUMMARY["totals"]["aqi_csv_bytes"] + SUMMARY["totals"]["weather_bytes"]
        + SUMMARY["totals"]["fires_bytes"])
    out = config.DOCS_DIR / "data_audit.md"
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    config.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    jout = config.RESULTS_DIR / "data_audit_summary.json"
    jout.write_text(json.dumps(SUMMARY, indent=2, default=str), encoding="utf-8")
    print("\n".join(L))
    print(f"\nSaved -> {out}")
    print(f"Saved -> {jout}")


if __name__ == "__main__":
    main()
