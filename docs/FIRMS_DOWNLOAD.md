# NASA FIRMS fire data - how to download

The fire archive is the only dataset that needs your personal key. The download
is scripted; you only have to supply the key once.

## What is requested (fixed in `src/config.py`)

| Setting | Value |
|---|---|
| Product | `VIIRS_SNPP_SP` - Suomi-NPP VIIRS 375 m, **standard processing** archive |
| Region (west, south, east, north) | `70.0, 24.0, 84.0, 34.5` |
| Dates | `2015-01-01` to `2020-12-31` (2,192 days) |
| Request size | 5 days per call (hard FIRMS limit) -> 439 calls |
| Save location | `data/raw/fires/` |
| File names produced | `firms_VIIRS_SNPP_SP_YYYY-MM-DD_5d.csv` + `_download_manifest.csv` |

The box contains the full 300 km disk around every selected city, including the
Pakistani Punjab side (wind in Oct-Nov frequently comes from the north-west).

Why this product: VIIRS has 375 m pixels (MODIS is 1 km) and a **categorical
low/nominal/high confidence** class (the numeric 0-100 convention is MODIS).
Stage 2 keeps nominal and high. A `type == 0` (presumed vegetation) filter is
**provisional and not applied**; every row reports `version=2`, which does not
establish the within-collection product version, so v3 is expected but **NOT
VERIFIED**. The with/without comparison is deferred to Stage 3 (D31).
Acquisition times are UTC and are shifted to IST before being assigned to a
day; both rules are in `docs/DATASET_METHODOLOGY.md`.

## Step 1 - get the MAP_KEY (free, 1 minute)

1. Open https://firms.modaps.eosdis.nasa.gov/api/map_key/
2. Enter your email address. The 32-character key is shown immediately (and
   e-mailed). Keep it private; do not paste it into chat, commit it, or write
   it into any project file. The downloader has a legacy `--key` option, but the
   approved Airtrace workflow prohibits it because command-line keys can appear
   in shell history and the process list. Use only `FIRMS_MAP_KEY`.

## Step 2 - run the downloader

PowerShell (from the project root):

```powershell
$env:FIRMS_MAP_KEY = "PUT_YOUR_32_CHARACTER_KEY_HERE"
python scripts/download_fires.py
```

Command Prompt:

```bat
set FIRMS_MAP_KEY=PUT_YOUR_32_CHARACTER_KEY_HERE
python scripts/download_fires.py
```

Git Bash:

```bash
export FIRMS_MAP_KEY=PUT_YOUR_32_CHARACTER_KEY_HERE
python scripts/download_fires.py
```

Do not use the legacy `--key` option. After the download finishes, clear the
variable from the same shell:

The script walks the range in 5-day chunks and waits 1.5 s between calls (the
API allows 5,000 transactions per 10 minutes). Before any request it proves
that the 439 chunks cover 2,192 days exactly once (no gaps, no overlap).
Running it twice resumes: an existing chunk is skipped **only if it passes the
same schema validation as a fresh response**; an invalid or partial file is
re-downloaded. Every file is written to `<name>.part` and atomically renamed,
so a killed process cannot leave a truncated file that looks complete.

Each response is validated before it is saved:

* header must be the documented FIRMS 14-column web schema
  (`latitude, longitude, bright_ti4, scan, track, acq_date, acq_time,
  satellite, instrument, confidence, version, bright_ti5, frp, daynight`)
  or the 29-field ML schema;
* every data row must have exactly the header's field count;
* `confidence` must be categorical **L/N/H** (numeric values are rejected as
  the wrong product);
* for the web schema, `satellite` must be `N` and `instrument` must be `VIIRS`;
* HTML or error bodies are rejected.

Every attempt is appended to `_download_manifest.csv` with columns
`chunk_start, chunk_end, rows, bytes, status, detail`. Failures use status
`request_error`, `http_<code>`, `invalid_response` or `invalid_key`; `detail`
never contains the MAP_KEY (it is replaced by `<MAP_KEY>` if it ever appears
in an exception message).

Exit codes: `0` all chunks present and valid; `1` some requests failed (rerun
resumes); `2` key missing/not 32 characters; `3` FIRMS rejected the key;
`4` a response did not match the documented schema (stops immediately rather
than saving bad data).

Typical line (format only; counts are printed by the script from the real
response):

```
[1/439] 2015-01-01..2015-01-05: N detections -> firms_VIIRS_SNPP_SP_2015-01-01_5d.csv
```

## Step 3 - verify

PowerShell:

```powershell
(Get-ChildItem "data\raw\fires" -Filter "firms_*.csv" | Measure-Object).Count   # expect 439
python scripts/audit_data.py
```

`docs/data_audit.md` then reports the measured total, per-year counts, date
range, geographic extent, confidence distribution, FRP statistics, duplicates,
missing chunks/days, manifest failures, file sizes and the corpus SHA-256.
Per-file sizes and SHA-256 are written to `results/fire_file_hashes.csv`;
machine-readable totals are in `results/data_audit_summary.json`.

## If the API rejects the key

`Invalid MAP_KEY` means the key is wrong or was reset; request a new one.
`HTTP 400` on a specific chunk usually means that day is not in the archive yet
for this product; rerun later - the script records the failure and continues.

## Manual alternative (no script)

If you prefer the FIRMS web interface:

1. Sign in at https://firms.modaps.eosdis.nasa.gov/download/ (free account).
2. Request area: **CSV**, product **VIIRS S-NPP 375 m (standard processing)**,
   area `70, 24, 84, 34.5`, dates `2015-01-01` to `2020-12-31`.
3. Download the archive, unzip it, and put every `.csv` into `data/raw/fires/`.
   Any file names are fine - the ETL reads all `*.csv` in that folder.
   Do not edit the files; keep the raw downloads untouched.
