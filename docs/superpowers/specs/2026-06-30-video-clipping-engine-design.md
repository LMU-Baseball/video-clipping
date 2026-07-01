# LMU Baseball Video Clipping Engine — Design Spec

**Date:** 2026-06-30
**Author:** Bradley Haskell
**Status:** Approved design → ready for implementation planning

## Summary

Build a video clipping engine that automatically cuts 3-second clips of every
pitch in an LMU game from three continuous camera angles (center field, 1st-base
dugout, 3rd-base dugout), using Trackman pitch-by-pitch timestamps for
alignment. Clips are uploaded to AWS S3 and cataloged with their Trackman
metadata so coaches can filter and watch them in a web frontend.

Because the cameras record **continuously** and Trackman provides absolute
timestamps, this is a **video-sync problem, not a computer-vision problem**. No
ML detection is required — clip positions are pure arithmetic.

## Goals

- Cut a 3-second clip of every pitch, for all three camera angles, per game.
- Tag each clip with its Trackman metadata (pitcher, batter, pitch type, velo,
  result, count, inning, date, game).
- Store clips in S3 and expose a queryable, frontend-agnostic **clip catalog**.
- Let coaches filter clips by player, pitch type/result, and game/date, then
  play them with the ability to switch between the three angles.

## Non-Goals (V1)

- Computer-vision pitch detection (Trackman timestamps make this unnecessary).
- Cloud-side video processing (cutting happens locally; see Architecture).
- A purpose-built React/Next.js app (Streamlit is the V1 frontend).
- Opponent advance-scouting views (the data supports it later; not built now).
- Recovering or integrating the "Paw" app (a later, optional consumer).

## Context & Constraints

- **Recording:** Three cameras record continuously from before first pitch until
  the game ends. Each produces one long mp4 per game. Because recording is
  continuous, the offset between "video time" and "Trackman time" is **constant**
  for the whole game — so a single anchor per camera suffices.
- **Source data:** Trackman CSV with pitch-by-pitch absolute timestamps.
- **Raw footage:** Stored on a SanDisk external drive, accessible from a local
  computer capable of running ffmpeg.
- **Cloud:** LMU Baseball has an AWS account (S3 available).
- **Team scale:** One or two analysts; a handful of coach users. Internal tool.
- **Author's stack:** Comfortable with Python and Streamlit; not React.

## Repository / Organization Structure

Use a **GitHub Organization** (e.g. `LMU-Baseball-Analytics`) with **one repo per
system** (polyrepo), not one mega-repo and not personal repos.

| Repo | Purpose | Stack |
|------|---------|-------|
| `video-clipping` (this repo) | The clipping engine | Python + ffmpeg + boto3 |
| `streamlit-dashboards` | Existing analytics dashboards | Streamlit |
| `the-paw` (if recovered) | Inherited web app | TBD (existing) |
| Clip browser | Streamlit clip frontend — lives as a page inside `streamlit-dashboards` | Streamlit |

**Rationale:** An org enables clean succession — the next director receives
transferred ownership rather than depending on a personal account. This directly
prevents a repeat of the current "the Paw died when its owner left" problem.
Per-repo permissions let coaches/analysts get appropriate access. Separate repos
match the systems' differing runtimes, dependencies, and deploy lifecycles.

## Architecture

### Pipeline overview

```
Inputs:  Trackman CSV  +  per-camera anchor (video time of 1st pitch)  +  raw video paths (SanDisk)
   │
   ▼
Compute:  for each pitch → videoTime = anchor + (pitchTime − firstPitchTime)
   │
   ▼
Cut:      ffmpeg extracts a 3s clip × 3 angles per pitch
   │
   ▼
Output:   clips → S3      +      one metadata row per pitch → catalog
```

The operator runs the engine locally on the machine that has the SanDisk
footage. Only the finished clips (~5–10 GB/game) are uploaded — raw footage
(tens of GB/game) never leaves the local machine. This is the cheapest and
fastest model and matches how the footage physically exists.

### The sync model

- The engine needs **one anchor per camera per game**: the video timestamp
  (e.g. `00:04:12`) at which the first pitch of the game is thrown, for each
  angle. The operator enters these three values.
- For every subsequent pitch:
  `videoTime = anchor + (pitchTrackmanTime − firstPitchTrackmanTime)`.
- This is frame-accurate over a game because both clocks run in real time; the
  operator calibrates exact anchor semantics on a test game before batch runs.

### Modules (each has a single responsibility)

- `trackman` — parse the Trackman CSV into pitch records.
- `sync` — compute each pitch's video time from the per-camera anchors.
- `clipper` — wrap ffmpeg to extract a clip given (video file, start, duration).
- `uploader` — upload clips to S3 via boto3 using the key scheme below.
- `catalog` — write one metadata row per pitch (Trackman fields + 3 S3 URLs).
- `cli` / `config` — thin orchestration; accepts game inputs and anchors, runs
  the pipeline for one game.

### Clip window

Default window: ~1 second before the pitch to ~2 seconds after (3 seconds
total), configurable. Exact anchor semantics (what the Trackman timestamp marks
relative to the desired clip start) are calibrated on a test game.

## Data Model — The Clip Catalog

The catalog is the **decoupled core** of the system. Each pitch is one row:

- **Trackman metadata:** pitcher, batter, pitch type, velocity, spin, result,
  balls/strikes count, inning, date, game id (plus other useful Trackman fields).
- **Clip references:** `s3_cf_url`, `s3_dugout1_url`, `s3_dugout3_url`.

**Storage (V1):** a single **Parquet (or SQLite) catalog file in S3** — no
database server to run or pay for. Tens of thousands of pitches per season are
trivial for pandas, and Streamlit filters them in-memory instantly.

**Growth path:** if the catalog outgrows a file, promote to managed Postgres
(AWS RDS). The schema stays identical, so the frontend does not change.

### S3 layout

```
s3://lmu-baseball-clips/{season}/{gameId}/{pitchId}/{angle}.mp4
```

- Bucket is **private**.
- Clips are served via **presigned URLs** so footage is not publicly accessible.

## Frontend (V1)

A **Streamlit clip browser**, implemented as a page in the
`streamlit-dashboards` repo:

- Loads the catalog from S3.
- Provides filters for **player**, **pitch type / result**, and **game / date**.
- Shows a results **table**; clicking a row plays the clip via `st.video` using a
  presigned URL.
- A **3-way angle toggle** (CF / dugout-1 / dugout-3) switches angles for the
  selected pitch.

Streamlit is chosen because it fully supports this use case (filterable table +
video playback), leverages the author's existing skills, and ships in days for a
small internal audience. Its limitations (polish, heavy concurrency, auth) do not
materially affect a handful of internal coach users.

**Decoupling principle:** the frontend is only a *consumer* of the catalog. The
Paw (if recovered) or a future React app can read the same catalog without
changes to the engine. The web-app decision therefore blocks nothing, and the
Paw is never on the critical path.

## Access & Security

- S3 bucket private; clips accessed only through presigned URLs.
- AWS credentials for the engine (upload) and the frontend (read) managed via
  standard AWS IAM; scope each to least privilege.
- Streamlit app access restricted to the team (mechanism to be finalized —
  simple password/auth acceptable for V1).

## Open Questions (to resolve with coaches — not blockers)

- Exact filter set and any situational filters (e.g. two-strike counts, RISP).
- Whether opponent advance-scouting views are wanted (data already supports it).
- Final clip window timing, calibrated on a test game.
- Frontend auth mechanism.

## Build Order

1. Engine + catalog working on a single **test game**.
2. **Verify** the sync is frame-accurate (visual check on known pitches).
3. **Batch** the full season.
4. Build the **Streamlit clip browser**.
5. **Paw integration** if/when the app is recovered (optional).
