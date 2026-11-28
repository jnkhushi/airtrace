"""Download the NASA FIRMS VIIRS active-fire archive for the study region.

FIRMS requires a free 32-character MAP_KEY and allows at most 5 days per
request, so this script walks the date range in 5-day chunks and writes one
CSV per chunk to data/raw/fires/. Existing valid chunks are skipped, so an
interrupted download can be resumed.

Every response is validated before it is written: the header must be one of
the two documented FIRMS schemas, every row must have the header's field
count, VIIRS confidence must be categorical (L/N/H), and for the web schema
the satellite must be N and the instrument VIIRS. Files are written atomically,
so a partial file can never be mistaken for a complete chunk. The key is never
printed, logged, written to the manifest or stored in the project.

Get a key (instant, by email): https://firms.modaps.eosdis.nasa.gov/api/map_key/

Usage (PowerShell):
    $env:FIRMS_MAP_KEY = "your32charactermapkey"
    python scripts/download_fires.py

or:
    python scripts/download_fires.py --key your32charactermapkey
"""

import argparse
import csv
import io
import os
import sys
import time
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import config

BASE = "https://firms.modaps.eosdis.nasa.gov/api/area/csv"

# Documented web-service schema for VIIRS 375 m (order as documented).
WEB_COLUMNS = (
    "latitude", "longitude", "bright_ti4", "scan", "track", "acq_date",
    "acq_time", "satellite", "instrument", "confidence", "version",
    "bright_ti5", "frp", "daynight",
)
# Full ML schema column names needed to recognise it (lower-cased).
ML_REQUIRED = {"lat", "lon", "yyyymmdd", "hhmm", "confidence", "frp"}
VALID_CONFIDENCE = {"L", "N", "H"}


def daterange_chunks(start: date, end: date, step: int):
    d = start
    while d <= end:
        chunk_end = min(d + timedelta(days=step - 1), end)
        yield d, chunk_end
        d = chunk_end + timedelta(days=1)


def redact(text: str, key: str) -> str:
    return text.replace(key, "<MAP_KEY>") if key else text


def parse_and_validate(body: str, key: str) -> dict:
    """Validate a FIRMS CSV response. Raise ValueError if it is not one.

    Returns {"rows": int, "kind": "web"|"ml", "columns": [...]}.
    The returned details never contain the MAP_KEY.
    """
    text = body.lstrip("\ufeff")
    stripped = text.lstrip()
    if not stripped:
        raise ValueError("empty response body")
    probe = stripped[:300].lower()
    if probe.startswith("<!doctype") or probe.startswith("<html"):
        raise ValueError("HTML response, not CSV")
    if probe.startswith("invalid"):
        raise ValueError(redact(stripped.splitlines()[0][:120], key))

    reader = csv.reader(io.StringIO(text))
    try:
        header = next(reader)
    except StopIteration:
        raise ValueError("no CSV header")
    header = [h.strip().lstrip("\ufeff") for h in header]
    norm = [h.lower() for h in header]
    idx = {}
    for i, name in enumerate(norm):
        idx.setdefault(name, i)

    is_web = all(c in idx for c in WEB_COLUMNS)
    is_ml = ML_REQUIRED.issubset(idx)
    if not (is_web or is_ml):
        raise ValueError("unexpected columns: " + ", ".join(header[:20]))

    width = len(header)
    conf_i = idx["confidence"]
    sat_i = idx.get("satellite")
    inst_i = idx.get("instrument")
    rows = 0
    bad_width = 0
    conf_counts = Counter()
    satellites = set()
    instruments = set()
    for rec in reader:
        if not rec or all(not c.strip() for c in rec):
            continue
        if len(rec) != width:
            bad_width += 1
            continue
        rows += 1
        conf_counts[rec[conf_i].strip().upper()] += 1
        if sat_i is not None:
            satellites.add(rec[sat_i].strip())
        if inst_i is not None:
            instruments.add(rec[inst_i].strip())

    if bad_width:
        raise ValueError(f"{bad_width} data rows do not match the {width}-column header")
    if rows and not set(conf_counts) <= VALID_CONFIDENCE:
        raise ValueError(
            "confidence is not categorical L/N/H: "
            + ", ".join(f"{k!r}={v}" for k, v in sorted(conf_counts.items()))
            + " (wrong product?)"
        )
    if is_web and rows:
        if satellites != {"N"}:
            raise ValueError(f"satellite values {sorted(satellites)} are not Suomi-NPP 'N'")
        if instruments != {"VIIRS"}:
            raise ValueError(f"instrument values {sorted(instruments)} are not 'VIIRS'")

    return {"rows": rows, "kind": "web" if is_web else "ml", "columns": header}


def validate_existing(path: Path, key: str) -> dict:
    try:
        body = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"unreadable: {type(exc).__name__}")
    return parse_and_validate(body, key)


def write_atomic(path: Path, body: str) -> None:
    tmp = path.with_name(path.name + ".part")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(body)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--key", default=os.environ.get("FIRMS_MAP_KEY", ""),
                    help="FIRMS MAP_KEY (preferred: set env FIRMS_MAP_KEY)")
    ap.add_argument("--delay", type=float, default=1.5,
                    help="seconds between requests (API allows 5000 transactions/10 min)")
    args = ap.parse_args()

    key = args.key.strip()
    if len(key) != 32:
        print("ERROR: a 32-character FIRMS MAP_KEY is required.")
        print("Request one at https://firms.modaps.eosdis.nasa.gov/api/map_key/ then run:")
        print('  $env:FIRMS_MAP_KEY = "<key>"; python scripts/download_fires.py')
        return 2

    config.RAW_FIRES_DIR.mkdir(parents=True, exist_ok=True)
    w, s, e, n = config.FIRES_BBOX
    area = f"{w},{s},{e},{n}"
    source = config.FIRMS_SOURCE
    start = date.fromisoformat(config.FIRES_START)
    end = date.fromisoformat(config.FIRES_END)
    chunks = list(daterange_chunks(start, end, config.FIRMS_DAYS_PER_REQUEST))

    # Fail before any request if the chunking does not exactly cover the period.
    covered = []
    prev_end = None
    for a, b in chunks:
        if (b - a).days + 1 > config.FIRMS_DAYS_PER_REQUEST:
            raise SystemExit("chunk longer than the API limit")
        if prev_end is not None and a != prev_end + timedelta(days=1):
            raise SystemExit("gap or overlap in chunk plan")
        covered.extend(a + timedelta(n) for n in range((b - a).days + 1))
        prev_end = b
    expected_days = (end - start).days + 1
    if len(covered) != expected_days or len(set(covered)) != expected_days \
            or covered[0] != start or covered[-1] != end:
        raise SystemExit("chunk plan does not cover the requested period exactly")

    print(f"Source {source}; bbox {area}; {start}..{end} "
          f"({expected_days:,} days, {len(chunks)} chunks of <= {config.FIRMS_DAYS_PER_REQUEST} days)")
    print(f"Output {config.RAW_FIRES_DIR}")

    manifest_path = config.RAW_FIRES_DIR / "_download_manifest.csv"
    manifest_exists = manifest_path.exists()
    manifest = open(manifest_path, "a", newline="", encoding="utf-8")
    writer = csv.writer(manifest)
    if not manifest_exists:
        writer.writerow(["chunk_start", "chunk_end", "rows", "bytes", "status", "detail"])
        manifest.flush()

    done = skipped = failed = 0
    try:
        for i, (a, b) in enumerate(chunks, 1):
            days = (b - a).days + 1
            out = config.RAW_FIRES_DIR / f"firms_{source}_{a.isoformat()}_{days}d.csv"

            if out.exists() and out.stat().st_size > 0:
                try:
                    info = validate_existing(out, key)
                except ValueError as exc:
                    print(f"[{i}/{len(chunks)}] {a}: existing file invalid ({exc}); re-downloading")
                else:
                    skipped += 1
                    continue

            url = f"{BASE}/{key}/{source}/{area}/{days}/{a.isoformat()}"
            try:
                resp = requests.get(url, timeout=180)
            except requests.RequestException as exc:
                failed += 1
                detail = redact(f"{type(exc).__name__}: {exc}", key)[:300]
                print(f"[{i}/{len(chunks)}] {a} REQUEST FAILED: {detail}")
                writer.writerow([a, b, 0, 0, "request_error", detail])
                manifest.flush()
                time.sleep(args.delay)
                continue

            body = resp.text
            probe = body[:300].lstrip().lower()
            if probe.startswith("invalid") and "map_key" in probe:
                detail = redact(body[:300].replace("\n", " "), key)
                print(f"[{i}/{len(chunks)}] {a} FAILED: {detail[:160]}")
                writer.writerow([a, b, 0, 0, "invalid_key", detail])
                manifest.flush()
                print("ERROR: FIRMS rejected the MAP_KEY. Request a new key and rerun.")
                return 3
            if resp.status_code != 200:
                failed += 1
                detail = redact(body[:300].replace("\n", " "), key)
                print(f"[{i}/{len(chunks)}] {a} FAILED HTTP {resp.status_code}: {detail[:160]}")
                writer.writerow([a, b, 0, 0, f"http_{resp.status_code}", detail])
                manifest.flush()
                if resp.status_code in (401, 403) or "invalid map_key" in body[:200].lower():
                    print("ERROR: FIRMS rejected the MAP_KEY. Request a new key and rerun.")
                    return 3
                time.sleep(args.delay)
                continue

            try:
                info = parse_and_validate(body, key)
            except ValueError as exc:
                detail = redact(str(exc), key)[:300]
                print(f"[{i}/{len(chunks)}] {a} INVALID RESPONSE: {detail}")
                writer.writerow([a, b, 0, len(body.encode("utf-8")), "invalid_response", detail])
                manifest.flush()
                print("ERROR: response format does not match the documented FIRMS schemas; "
                      "stopping so the problem is investigated instead of saving bad data.")
                return 4

            write_atomic(out, body)
            nbytes = out.stat().st_size
            writer.writerow([a, b, info["rows"], nbytes, "ok", info["kind"] + "_schema"])
            manifest.flush()
            done += 1
            print(f"[{i}/{len(chunks)}] {a}..{b}: {info['rows']:,} detections -> {out.name}")
            time.sleep(args.delay)
    finally:
        manifest.close()

    print(f"\nDownloaded {done} chunks, skipped {skipped} valid existing, {failed} failed.")
    print(f"Raw files in {config.RAW_FIRES_DIR}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
