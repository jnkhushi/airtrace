"""Download real hourly weather from the Open-Meteo archive API (no key).

One JSON file per city is written to data/raw/weather/<city>.json.
If the API fails after retries the script exits non-zero; it never writes
placeholder data.

Usage:
    python scripts/download_weather.py [--force]
"""

import argparse
import json
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import config

API_URL = "https://archive-api.open-meteo.com/v1/archive"
HOURLY_VARS = [
    "temperature_2m",
    "relative_humidity_2m",
    "wind_speed_10m",
    "wind_direction_10m",
    "precipitation",
]


def fetch_city(name: str, lat: float, lon: float, attempts: int = 3) -> dict:
    params = {
        "latitude": lat,
        "longitude": lon,
        "start_date": config.WEATHER_START,
        "end_date": config.WEATHER_END,
        "hourly": ",".join(HOURLY_VARS),
        "wind_speed_unit": "kmh",
        "timezone": "Asia/Kolkata",
    }
    last_error = None
    for attempt in range(1, attempts + 1):
        try:
            resp = requests.get(API_URL, params=params, timeout=120)
            if resp.status_code != 200:
                raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:300]}")
            data = resp.json()
            if "hourly" not in data or "time" not in data["hourly"]:
                raise RuntimeError(f"unexpected response keys: {list(data)[:8]}")
            n = len(data["hourly"]["time"])
            if n == 0:
                raise RuntimeError("API returned zero hourly rows")
            return data
        except Exception as exc:  # network / rate limit / malformed JSON
            last_error = exc
            wait = 5 * attempt
            print(f"  attempt {attempt}/{attempts} failed: {exc}; retrying in {wait}s")
            if attempt < attempts:
                time.sleep(wait)
    raise RuntimeError(f"{name}: Open-Meteo failed after {attempts} attempts: {last_error}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="re-download existing files")
    args = parser.parse_args()

    config.RAW_WEATHER_DIR.mkdir(parents=True, exist_ok=True)
    for city, (lat, lon) in config.CITIES.items():
        out = config.RAW_WEATHER_DIR / f"{city}.json"
        if out.exists() and not args.force:
            print(f"{city}: exists, skipping ({out.stat().st_size:,} bytes)")
            continue
        print(f"{city}: downloading {config.WEATHER_START}..{config.WEATHER_END} hourly ...")
        data = fetch_city(city, lat, lon)
        # Store the raw response untouched, plus the request coordinates.
        data["_request"] = {"city": city, "latitude": lat, "longitude": lon,
                            "start": config.WEATHER_START, "end": config.WEATHER_END,
                            "hourly": HOURLY_VARS, "timezone": "Asia/Kolkata"}
        out.write_text(json.dumps(data), encoding="utf-8")
        n = len(data["hourly"]["time"])
        print(f"{city}: {n:,} hourly rows -> {out} ({out.stat().st_size:,} bytes)")
        time.sleep(1)  # be polite to the free API
    return 0


if __name__ == "__main__":
    sys.exit(main())
