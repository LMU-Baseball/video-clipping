# CLAUDE.md

Guidance for working in this repository.

## What this is

The **LMU Baseball video clipping engine**. It cuts a 3-second clip of every
Trackman-logged pitch from three continuous camera angles, uploads the clips to
AWS S3, and writes a per-game catalog that a separate frontend queries.

This repo is **one system in a polyrepo**: it is the *producer* (video → clips +
catalog). A separate `streamlit-dashboards` repo is the *consumer* (catalog →
coach-facing site). The two meet only at the S3 bucket + catalog. Do not add
frontend/UI code here.

## Core design (read before changing logic)

- **It is a video-sync problem, not computer vision.** Cameras record
  continuously and Trackman gives absolute pitch timestamps, so clip positions
  are pure arithmetic: `videoTime = anchor + (pitchTime − firstPitchTime)`. One
  operator-supplied anchor per camera per game. Do not add ML/pitch detection.
- **Three camera angles**, keyed exactly: `cf`, `dugout1`, `dugout3`.
- **Clip window:** 1.0s pre-roll before the pitch, 3.0s total duration (both
  configurable per game).
- **The catalog stores S3 object keys, not presigned URLs.** Presigned URLs
  expire; the frontend mints them at view time.
- **One Parquet catalog file per game** (`catalog/{season}/{game_id}.parquet`) to
  avoid read-modify-write races. S3 clip layout:
  `s3://{bucket}/{season}/{game_id}/{pitch_uid}/{angle}.mp4`.
- Cutting runs **locally** on the machine with the footage; only clips + catalog
  are uploaded.

## Layout

- `clipping/` — the engine package (flat layout at repo root). One module per
  responsibility: `timecodes`, `trackman` (parse CSV → `Pitch`), `sync`,
  `clipper` (ffmpeg), `uploader` (S3), `catalog` (Parquet), `config`, `pipeline`,
  `cli`. Keep each module single-purpose; do not merge them.
- `tests/` — pytest tests, one module per source module. `tests/conftest.py`
  provides a `FakeS3Client` fixture (`s3_client`).
- `docs/superpowers/specs/` — the design spec. `docs/superpowers/plans/` — the
  implementation plan. **Follow the plan; it is the source of truth for tasks.**

## Commands

- Run tests: `python -m pytest`
- Run the engine for one game: `python -m clipping run --config path/to/game.json`

## Environment gotchas (important)

- **Do NOT run `pip install -e .`** on the current dev machine — Windows Long
  Path support is disabled and the editable install fails. Tests still run
  because pytest is configured with `pythonpath = ["."]`.
- For the same reason, **`moto` is not used**; S3 is tested with the in-repo
  `FakeS3Client` fixture, not real AWS or moto.
- `ffmpeg` must be on PATH (it is a system binary, not a pip dependency).

## Conventions

- **TDD:** failing test first, watch it fail, minimal implementation, watch it
  pass, commit. Frequent, small commits.
- Match the existing code's style and module boundaries. Prefer small focused
  files over large ones.
- Trackman column names can vary by export; the parser uses a `DEFAULT_COLUMNS`
  map in `clipping/trackman.py` that can be overridden — verify against a real
  CSV before batching a season.
