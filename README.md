# LMU Baseball Video Clipping Engine

Cuts a 3-second clip of every Trackman-logged pitch from three continuous camera
angles (`cf`, `dugout1`, `dugout3`), uploads the clips to AWS S3, and writes a
per-game catalog that a frontend can query.

Because the cameras record **continuously** and Trackman provides absolute
pitch-by-pitch timestamps, finding each pitch is a **video-sync problem, not a
computer-vision problem** — clip positions are pure arithmetic, so the output is
reliable and frame-accurate without any ML.

## Where this fits

This repository is the **producer** in a two-part system:

- **This repo (`video-clipping`)** — takes raw game video + the Trackman CSV,
  cuts the clips, and uploads them to S3 with a catalog. No UI.
- **`streamlit-dashboards` (separate repo)** — the **consumer**. It reads the
  catalog and gives coaches a filterable, watchable site. No video processing.

The two meet only at the S3 bucket and the catalog. That decoupling means the
engine can run and be tested without any frontend.

## How it works

```
Inputs:  Trackman CSV  +  one anchor per camera (video timecode of 1st pitch)  +  raw video files
   │
   ▼
Compute:  for each pitch → videoTime = anchor + (pitchTime − firstPitchTime)
   │
   ▼
Cut:      ffmpeg extracts a 3s clip (1s pre-roll + 3s) × 3 angles per pitch
   │
   ▼
Output:   clips → S3      +      one per-game Parquet catalog row per pitch
```

- **S3 clip layout:** `s3://{bucket}/{season}/{game_id}/{pitch_uid}/{angle}.mp4`
- **Catalog:** one Parquet file per game at
  `catalog/{season}/{game_id}.parquet`. Each row is a pitch with its Trackman
  metadata (pitcher, batter, pitch type, velo, spin, result, count, inning) plus
  the S3 **keys** of its three clips. The catalog stores keys, not presigned
  URLs — the frontend mints presigned URLs at view time (they expire).

## Status

Under active development. Built module-by-module against the plan in
`docs/superpowers/plans/`. The design spec is in `docs/superpowers/specs/`. The
CLI described below is the target interface and lands with the final tasks.

## Prerequisites

- Python 3.11+
- **ffmpeg** on your PATH (`ffmpeg -version` to check) — a system binary, not a
  pip dependency
- AWS credentials configured (`aws configure`) with write access to the clips
  bucket

## Install

Install the dependencies (pandas, pyarrow, boto3) and pytest. On a machine with
Windows Long Path support enabled:

    pip install -e ".[dev]"

If `pip install -e .` fails with a long-path error (Windows Long Path support
disabled), you don't need the editable install — the test suite is configured to
import the package directly. Install the runtime deps individually instead:

    pip install "pandas>=2.0" "pyarrow>=14.0" "boto3>=1.34" "pytest>=8.0"

## Run one game

1. Have the raw footage available locally (e.g. the SanDisk drive).
2. Note the video **timecode of the first pitch** in each of the three angles.
3. Write a game config JSON (see `tests/fixtures/game_config_sample.json`):

   ```json
   {
     "game_id": "2026-03-01-LMU-vs-USD",
     "season": "2026",
     "bucket": "lmu-baseball-clips",
     "trackman_csv": "path/to/trackman.csv",
     "videos":  { "cf": "D:/footage/cf.mp4", "dugout1": "...", "dugout3": "..." },
     "anchors": { "cf": "00:04:12", "dugout1": "00:04:15", "dugout3": "00:04:10" },
     "pre_roll": 1.0,
     "duration": 3.0
   }
   ```

4. Run:

       python -m clipping run --config path/to/game.json --work-dir clips_out

Clips upload to `s3://<bucket>/<season>/<game_id>/<pitch_uid>/<angle>.mp4` and
the catalog to `s3://<bucket>/catalog/<season>/<game_id>.parquet`.

## Calibrating a new venue

Trackman column names can vary by export. If parsing fails, check the CSV header
against `DEFAULT_COLUMNS` in `clipping/trackman.py` and pass an override map.
Before batching a whole season, run one test game and spot-check that clips are
centered on the pitch; adjust `pre_roll` / `duration` in the config if needed.

## Development

- Run tests: `python -m pytest`
- The engine is organized as small single-purpose modules under `clipping/`:
  `timecodes`, `trackman`, `sync`, `clipper`, `uploader`, `catalog`, `config`,
  `pipeline`, `cli`. Tests live in `tests/`, one module per source module.
- See `CLAUDE.md` for design invariants and contributor conventions.
