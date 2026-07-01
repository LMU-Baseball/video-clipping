# Video Clipping Engine Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a local Python engine that cuts a 3-second clip of every Trackman-logged pitch from three continuous camera angles, uploads the clips to S3, and writes a queryable per-game catalog.

**Architecture:** Because cameras record continuously and Trackman provides absolute timestamps, clip positions are pure arithmetic (`videoTime = anchor + (pitchTime − firstPitchTime)`) — no computer vision. The engine is a set of small single-responsibility modules (parse → sync → cut → upload → catalog) wired by a thin pipeline/CLI. Cutting runs locally on the machine holding the SanDisk footage; only finished clips and a Parquet catalog reach the cloud.

**Tech Stack:** Python 3.11+, pandas + pyarrow (Trackman CSV + Parquet catalog), ffmpeg (system binary, via subprocess), boto3 (S3), pytest + a fake S3 client (tests).

> **Environment note (2026-06-30):** This machine has Windows Long Path support disabled, so `moto` (originally planned for S3 mocking) cannot install. Tasks 6 and 9 instead use a small dict-backed **fake S3 client** defined once in `tests/conftest.py` and exposed as the `s3_client` fixture. It implements exactly the boto3 methods our code calls: `create_bucket`, `upload_file`, `get_object`, `list_objects_v2`. Also note `pip install -e .` may fail for the same long-path reason; tests still run because pytest is configured with `pythonpath = ["."]`.

## Global Constraints

- Python **3.11+**.
- **ffmpeg** must be on the system PATH (documented in README; not pip-installed).
- Camera angles are exactly three, keyed: **`cf`**, **`dugout1`**, **`dugout3`**.
- Clip window: **1.0s pre-roll before the pitch, 3.0s total duration** — both configurable per game.
- The catalog stores **S3 object keys, not presigned URLs** (presigned URLs expire; the frontend mints them at view time).
- Catalog is written **one Parquet file per game** (`catalog/{season}/{game_id}.parquet`) to avoid read-modify-write races; the frontend concatenates games.
- Flat package layout: package `clipping/` at repo root, tests in `tests/`.
- TDD: write the failing test first, watch it fail, minimal implementation, watch it pass, commit.

---

## File Structure

- `pyproject.toml` — deps, pytest config (pythonpath).
- `clipping/__init__.py` — package marker.
- `clipping/__main__.py` — `python -m clipping` entrypoint → calls `cli.main`.
- `clipping/timecodes.py` — `timecode_to_seconds`, `seconds_to_timecode`.
- `clipping/trackman.py` — `Pitch` dataclass, `parse_trackman_csv`.
- `clipping/sync.py` — `clip_start_seconds`.
- `clipping/clipper.py` — `build_ffmpeg_command`, `cut_clip`.
- `clipping/uploader.py` — `s3_key`, `upload_file`.
- `clipping/catalog.py` — `build_catalog_row`, `write_catalog`, `read_catalog`.
- `clipping/config.py` — `GameConfig`, `load_config`, `ANGLES`.
- `clipping/pipeline.py` — `run_game`.
- `clipping/cli.py` — `main`, `build_parser`.
- `tests/…` — one test module per source module.
- `tests/fixtures/trackman_sample.csv` — tiny fixture used by multiple tests.

---

## Task 1: Project scaffolding

**Files:**
- Create: `pyproject.toml`
- Create: `clipping/__init__.py`
- Create: `tests/test_smoke.py`

**Interfaces:**
- Consumes: nothing.
- Produces: importable package `clipping`; pytest configured so `import clipping` works without install.

- [ ] **Step 1: Write the failing test**

`tests/test_smoke.py`:
```python
import clipping


def test_package_imports():
    assert clipping is not None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_smoke.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'clipping'`

- [ ] **Step 3: Create package and config**

`clipping/__init__.py`:
```python
"""LMU Baseball video clipping engine."""

__version__ = "0.1.0"
```

`pyproject.toml`:
```toml
[project]
name = "lmu-clipping"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = [
    "pandas>=2.0",
    "pyarrow>=14.0",
    "boto3>=1.34",
]

[project.optional-dependencies]
dev = ["pytest>=8.0"]

[tool.pytest.ini_options]
pythonpath = ["."]
testpaths = ["tests"]
```

- [ ] **Step 4: Install deps and run test to verify it passes**

Run: `pip install -e ".[dev]"` then `python -m pytest tests/test_smoke.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml clipping/__init__.py tests/test_smoke.py
git commit -m "chore: scaffold clipping package and pytest config"
```

---

## Task 2: Timecode helpers

**Files:**
- Create: `clipping/timecodes.py`
- Create: `tests/test_timecodes.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `timecode_to_seconds(tc: str) -> float` — accepts `"HH:MM:SS"`, `"MM:SS"`, or `"HH:MM:SS.mmm"`.
  - `seconds_to_timecode(seconds: float) -> str` — returns `"HH:MM:SS.mmm"`.

- [ ] **Step 1: Write the failing test**

`tests/test_timecodes.py`:
```python
import pytest

from clipping.timecodes import seconds_to_timecode, timecode_to_seconds


def test_hh_mm_ss():
    assert timecode_to_seconds("00:04:12") == 252.0


def test_mm_ss():
    assert timecode_to_seconds("04:12") == 252.0


def test_fractional_seconds():
    assert timecode_to_seconds("00:00:01.500") == 1.5


def test_round_trip():
    assert seconds_to_timecode(252.0) == "00:04:12.000"


def test_rejects_garbage():
    with pytest.raises(ValueError):
        timecode_to_seconds("not-a-time")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_timecodes.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'clipping.timecodes'`

- [ ] **Step 3: Write minimal implementation**

`clipping/timecodes.py`:
```python
"""Convert between HH:MM:SS timecodes and float seconds."""


def timecode_to_seconds(tc: str) -> float:
    parts = tc.strip().split(":")
    if not 2 <= len(parts) <= 3:
        raise ValueError(f"Invalid timecode: {tc!r}")
    try:
        nums = [float(p) for p in parts]
    except ValueError as exc:
        raise ValueError(f"Invalid timecode: {tc!r}") from exc
    seconds = 0.0
    for value in nums:
        seconds = seconds * 60 + value
    return seconds


def seconds_to_timecode(seconds: float) -> str:
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{int(hours):02d}:{int(minutes):02d}:{secs:06.3f}"
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_timecodes.py -v`
Expected: PASS (5 passed)

- [ ] **Step 5: Commit**

```bash
git add clipping/timecodes.py tests/test_timecodes.py
git commit -m "feat: add timecode/seconds conversion helpers"
```

---

## Task 3: Pitch model and Trackman CSV parser

**Files:**
- Create: `clipping/trackman.py`
- Create: `tests/fixtures/trackman_sample.csv`
- Create: `tests/test_trackman.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `Pitch` dataclass with fields: `pitch_uid: str`, `pitch_no: int`, `timestamp: datetime`, `pitcher: str`, `batter: str`, `pitch_type: str`, `velo: float | None`, `spin: float | None`, `result: str`, `balls: int`, `strikes: int`, `inning: int`.
  - `DEFAULT_COLUMNS: dict[str, str]` — maps Pitch field → Trackman CSV column name.
  - `parse_trackman_csv(path: str, columns: dict[str, str] | None = None) -> list[Pitch]` — returns pitches sorted ascending by `timestamp`.

**Note on real Trackman exports:** column names in `DEFAULT_COLUMNS` match a standard export. When wiring the first real CSV, verify the header and override via the `columns` argument if names differ; no other code changes.

- [ ] **Step 1: Write the fixture and failing test**

`tests/fixtures/trackman_sample.csv`:
```csv
PitchNo,PitchUID,Date,Time,Pitcher,Batter,TaggedPitchType,RelSpeed,SpinRate,PitchCall,Balls,Strikes,Inning
2,uid-b,2026-03-01,13:05:30,"Smith, Joe","Doe, Jane",Slider,84.1,2400,StrikeSwinging,0,1,1
1,uid-a,2026-03-01,13:05:00,"Smith, Joe","Doe, Jane",Fastball,92.5,2200,BallCalled,0,0,1
3,uid-c,2026-03-01,13:06:15,"Smith, Joe","Roe, Rich",Fastball,,,InPlay,1,1,1
```

`tests/test_trackman.py`:
```python
from datetime import datetime

from clipping.trackman import parse_trackman_csv

CSV = "tests/fixtures/trackman_sample.csv"


def test_returns_all_pitches():
    pitches = parse_trackman_csv(CSV)
    assert len(pitches) == 3


def test_sorted_by_timestamp():
    pitches = parse_trackman_csv(CSV)
    assert [p.pitch_no for p in pitches] == [1, 2, 3]
    assert pitches[0].timestamp == datetime(2026, 3, 1, 13, 5, 0)


def test_maps_fields():
    first = parse_trackman_csv(CSV)[0]
    assert first.pitch_uid == "uid-a"
    assert first.pitcher == "Smith, Joe"
    assert first.pitch_type == "Fastball"
    assert first.velo == 92.5
    assert first.result == "BallCalled"
    assert first.inning == 1


def test_missing_velo_becomes_none():
    third = parse_trackman_csv(CSV)[2]
    assert third.velo is None
    assert third.spin is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_trackman.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'clipping.trackman'`

- [ ] **Step 3: Write minimal implementation**

`clipping/trackman.py`:
```python
"""Parse Trackman pitch-by-pitch CSV exports into Pitch records."""

from dataclasses import dataclass
from datetime import datetime

import pandas as pd

DEFAULT_COLUMNS = {
    "pitch_uid": "PitchUID",
    "pitch_no": "PitchNo",
    "date": "Date",
    "time": "Time",
    "pitcher": "Pitcher",
    "batter": "Batter",
    "pitch_type": "TaggedPitchType",
    "velo": "RelSpeed",
    "spin": "SpinRate",
    "result": "PitchCall",
    "balls": "Balls",
    "strikes": "Strikes",
    "inning": "Inning",
}


@dataclass
class Pitch:
    pitch_uid: str
    pitch_no: int
    timestamp: datetime
    pitcher: str
    batter: str
    pitch_type: str
    velo: float | None
    spin: float | None
    result: str
    balls: int
    strikes: int
    inning: int


def _opt_float(value) -> float | None:
    return None if pd.isna(value) else float(value)


def parse_trackman_csv(
    path: str, columns: dict[str, str] | None = None
) -> list[Pitch]:
    cols = columns or DEFAULT_COLUMNS
    df = pd.read_csv(path)
    df["_ts"] = pd.to_datetime(
        df[cols["date"]].astype(str) + " " + df[cols["time"]].astype(str)
    )
    df = df.sort_values("_ts").reset_index(drop=True)

    pitches: list[Pitch] = []
    for _, row in df.iterrows():
        pitch_no = int(row[cols["pitch_no"]])
        uid = row.get(cols["pitch_uid"])
        pitches.append(
            Pitch(
                pitch_uid=str(uid) if not pd.isna(uid) else str(pitch_no),
                pitch_no=pitch_no,
                timestamp=row["_ts"].to_pydatetime(),
                pitcher=str(row[cols["pitcher"]]),
                batter=str(row[cols["batter"]]),
                pitch_type=str(row[cols["pitch_type"]]),
                velo=_opt_float(row[cols["velo"]]),
                spin=_opt_float(row[cols["spin"]]),
                result=str(row[cols["result"]]),
                balls=int(row[cols["balls"]]),
                strikes=int(row[cols["strikes"]]),
                inning=int(row[cols["inning"]]),
            )
        )
    return pitches
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_trackman.py -v`
Expected: PASS (4 passed)

- [ ] **Step 5: Commit**

```bash
git add clipping/trackman.py tests/test_trackman.py tests/fixtures/trackman_sample.csv
git commit -m "feat: parse Trackman CSV into sorted Pitch records"
```

---

## Task 4: Sync arithmetic

**Files:**
- Create: `clipping/sync.py`
- Create: `tests/test_sync.py`

**Interfaces:**
- Consumes: `datetime` timestamps from `Pitch`.
- Produces:
  - `clip_start_seconds(pitch_ts, first_ts, anchor_seconds, pre_roll=1.0) -> float` — video-time seconds where the clip should start; never negative (clamped to 0.0).

- [ ] **Step 1: Write the failing test**

`tests/test_sync.py`:
```python
from datetime import datetime

from clipping.sync import clip_start_seconds

FIRST = datetime(2026, 3, 1, 13, 5, 0)


def test_first_pitch_starts_at_anchor_minus_preroll():
    assert clip_start_seconds(FIRST, FIRST, 252.0, pre_roll=1.0) == 251.0


def test_later_pitch_adds_delta():
    later = datetime(2026, 3, 1, 13, 6, 15)  # +75s
    assert clip_start_seconds(later, FIRST, 252.0, pre_roll=1.0) == 326.0


def test_clamps_to_zero():
    assert clip_start_seconds(FIRST, FIRST, 0.5, pre_roll=1.0) == 0.0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_sync.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'clipping.sync'`

- [ ] **Step 3: Write minimal implementation**

`clipping/sync.py`:
```python
"""Map a pitch's absolute timestamp to a start time in the video."""

from datetime import datetime


def clip_start_seconds(
    pitch_ts: datetime,
    first_ts: datetime,
    anchor_seconds: float,
    pre_roll: float = 1.0,
) -> float:
    delta = (pitch_ts - first_ts).total_seconds()
    start = anchor_seconds + delta - pre_roll
    return max(0.0, start)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_sync.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: Commit**

```bash
git add clipping/sync.py tests/test_sync.py
git commit -m "feat: compute clip start seconds from pitch timestamp"
```

---

## Task 5: ffmpeg clipper

**Files:**
- Create: `clipping/clipper.py`
- Create: `tests/test_clipper.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `build_ffmpeg_command(input_path, start, duration, output_path) -> list[str]` — re-encoding, frame-accurate, web-playable args.
  - `cut_clip(input_path, start, duration, output_path, runner=subprocess.run) -> None` — runs the command; raises `RuntimeError` on non-zero exit.

- [ ] **Step 1: Write the failing test**

`tests/test_clipper.py`:
```python
import pytest

from clipping.clipper import build_ffmpeg_command, cut_clip


def test_command_structure():
    cmd = build_ffmpeg_command("in.mp4", 251.0, 3.0, "out.mp4")
    assert cmd[0] == "ffmpeg"
    # -ss before -i for accurate_seek + fast decode
    assert cmd.index("-ss") < cmd.index("-i")
    assert "251.0" in cmd
    assert cmd[cmd.index("-t") + 1] == "3.0"
    assert cmd[cmd.index("-i") + 1] == "in.mp4"
    assert cmd[-1] == "out.mp4"
    assert "libx264" in cmd


def test_cut_clip_invokes_runner():
    calls = {}

    def fake_runner(cmd, capture_output, text):
        calls["cmd"] = cmd

        class R:
            returncode = 0
            stderr = ""

        return R()

    cut_clip("in.mp4", 0.0, 3.0, "out.mp4", runner=fake_runner)
    assert calls["cmd"][0] == "ffmpeg"


def test_cut_clip_raises_on_failure():
    def failing_runner(cmd, capture_output, text):
        class R:
            returncode = 1
            stderr = "boom"

        return R()

    with pytest.raises(RuntimeError, match="boom"):
        cut_clip("in.mp4", 0.0, 3.0, "out.mp4", runner=failing_runner)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_clipper.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'clipping.clipper'`

- [ ] **Step 3: Write minimal implementation**

`clipping/clipper.py`:
```python
"""Extract a single clip from a video using ffmpeg."""

import subprocess


def build_ffmpeg_command(
    input_path: str, start: float, duration: float, output_path: str
) -> list[str]:
    return [
        "ffmpeg",
        "-ss",
        str(start),
        "-i",
        input_path,
        "-t",
        str(duration),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-c:a",
        "aac",
        "-movflags",
        "+faststart",
        "-y",
        output_path,
    ]


def cut_clip(
    input_path: str,
    start: float,
    duration: float,
    output_path: str,
    runner=subprocess.run,
) -> None:
    cmd = build_ffmpeg_command(input_path, start, duration, output_path)
    result = runner(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {result.stderr}")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_clipper.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: Commit**

```bash
git add clipping/clipper.py tests/test_clipper.py
git commit -m "feat: build and run ffmpeg clip extraction"
```

---

## Task 6: S3 uploader

**Files:**
- Create: `clipping/uploader.py`
- Create: `tests/conftest.py` (fake S3 client + `s3_client` fixture — shared with Task 9)
- Create: `tests/test_uploader.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `s3_key(season, game_id, pitch_id, angle) -> str` — returns `"{season}/{game_id}/{pitch_id}/{angle}.mp4"`.
  - `upload_file(client, local_path, bucket, key) -> None` — uploads via the client's `upload_file(Filename, Bucket, Key)` method (real boto3 or the fake).
- Test fixture produced for later tasks:
  - `s3_client` (pytest fixture) → a fresh `FakeS3Client` with methods `create_bucket(Bucket)`, `upload_file(filename, bucket, key)`, `get_object(Bucket, Key)`, `list_objects_v2(Bucket)`.

**Why a fake instead of moto:** moto cannot install on this machine (Windows long paths disabled). The fake implements exactly the four boto3 methods our code touches, so the uploader/pipeline are tested against the same call contract without the dependency.

- [ ] **Step 1: Write the fake S3 client fixture**

`tests/conftest.py`:
```python
"""Shared test fixtures: a minimal in-memory stand-in for a boto3 S3 client."""

import io

import pytest


class FakeS3Client:
    """Implements only the S3 methods the engine calls."""

    def __init__(self):
        self.buckets: set[str] = set()
        self.objects: dict[tuple[str, str], bytes] = {}

    def create_bucket(self, Bucket, **kwargs):
        self.buckets.add(Bucket)

    def upload_file(self, filename, bucket, key, *args, **kwargs):
        with open(filename, "rb") as fh:
            self.objects[(bucket, key)] = fh.read()

    def get_object(self, Bucket, Key):
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}

    def list_objects_v2(self, Bucket, **kwargs):
        contents = [{"Key": k} for (b, k) in self.objects if b == Bucket]
        return {"Contents": contents}


@pytest.fixture
def s3_client():
    return FakeS3Client()
```

- [ ] **Step 2: Write the failing test**

`tests/test_uploader.py`:
```python
from clipping.uploader import s3_key, upload_file


def test_s3_key_scheme():
    assert s3_key("2026", "G1", "uid-a", "cf") == "2026/G1/uid-a/cf.mp4"


def test_upload_puts_object(tmp_path, s3_client):
    s3_client.create_bucket(Bucket="lmu-clips")
    f = tmp_path / "clip.mp4"
    f.write_bytes(b"fake-video")

    upload_file(s3_client, str(f), "lmu-clips", "2026/G1/uid-a/cf.mp4")

    obj = s3_client.get_object(Bucket="lmu-clips", Key="2026/G1/uid-a/cf.mp4")
    assert obj["Body"].read() == b"fake-video"
```

- [ ] **Step 3: Run test to verify it fails**

Run: `python -m pytest tests/test_uploader.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'clipping.uploader'`

- [ ] **Step 4: Write minimal implementation**

`clipping/uploader.py`:
```python
"""Upload finished clips to S3."""


def s3_key(season: str, game_id: str, pitch_id: str, angle: str) -> str:
    return f"{season}/{game_id}/{pitch_id}/{angle}.mp4"


def upload_file(client, local_path: str, bucket: str, key: str) -> None:
    client.upload_file(local_path, bucket, key)
```

- [ ] **Step 5: Run test to verify it passes**

Run: `python -m pytest tests/test_uploader.py -v`
Expected: PASS (2 passed)

- [ ] **Step 6: Commit**

```bash
git add clipping/uploader.py tests/conftest.py tests/test_uploader.py
git commit -m "feat: add S3 key scheme and file upload"
```

---

## Task 7: Catalog builder

**Files:**
- Create: `clipping/catalog.py`
- Create: `tests/test_catalog.py`

**Interfaces:**
- Consumes: `Pitch` from `clipping.trackman`.
- Produces:
  - `build_catalog_row(pitch, season, game_id, bucket, keys: dict[str, str]) -> dict` — `keys` maps each angle (`cf`/`dugout1`/`dugout3`) to its S3 key; output row contains `cf_key`, `dugout1_key`, `dugout3_key`.
  - `write_catalog(rows: list[dict], path: str) -> None` — writes a Parquet file.
  - `read_catalog(path: str) -> pandas.DataFrame` — reads it back.

- [ ] **Step 1: Write the failing test**

`tests/test_catalog.py`:
```python
from datetime import datetime

from clipping.catalog import build_catalog_row, read_catalog, write_catalog
from clipping.trackman import Pitch

PITCH = Pitch(
    pitch_uid="uid-a",
    pitch_no=1,
    timestamp=datetime(2026, 3, 1, 13, 5, 0),
    pitcher="Smith, Joe",
    batter="Doe, Jane",
    pitch_type="Fastball",
    velo=92.5,
    spin=2200.0,
    result="BallCalled",
    balls=0,
    strikes=0,
    inning=1,
)
KEYS = {
    "cf": "2026/G1/uid-a/cf.mp4",
    "dugout1": "2026/G1/uid-a/dugout1.mp4",
    "dugout3": "2026/G1/uid-a/dugout3.mp4",
}


def test_row_has_metadata_and_keys():
    row = build_catalog_row(PITCH, "2026", "G1", "lmu-clips", KEYS)
    assert row["season"] == "2026"
    assert row["game_id"] == "G1"
    assert row["pitch_uid"] == "uid-a"
    assert row["pitcher"] == "Smith, Joe"
    assert row["velo"] == 92.5
    assert row["bucket"] == "lmu-clips"
    assert row["cf_key"] == "2026/G1/uid-a/cf.mp4"
    assert row["dugout3_key"] == "2026/G1/uid-a/dugout3.mp4"


def test_parquet_round_trip(tmp_path):
    row = build_catalog_row(PITCH, "2026", "G1", "lmu-clips", KEYS)
    out = tmp_path / "G1.parquet"
    write_catalog([row], str(out))
    df = read_catalog(str(out))
    assert len(df) == 1
    assert df.iloc[0]["pitch_uid"] == "uid-a"
    assert df.iloc[0]["cf_key"] == "2026/G1/uid-a/cf.mp4"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_catalog.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'clipping.catalog'`

- [ ] **Step 3: Write minimal implementation**

`clipping/catalog.py`:
```python
"""Build and persist the per-game clip catalog (one Parquet per game)."""

import pandas as pd

from clipping.trackman import Pitch


def build_catalog_row(
    pitch: Pitch,
    season: str,
    game_id: str,
    bucket: str,
    keys: dict[str, str],
) -> dict:
    return {
        "season": season,
        "game_id": game_id,
        "pitch_uid": pitch.pitch_uid,
        "pitch_no": pitch.pitch_no,
        "timestamp": pitch.timestamp,
        "pitcher": pitch.pitcher,
        "batter": pitch.batter,
        "pitch_type": pitch.pitch_type,
        "velo": pitch.velo,
        "spin": pitch.spin,
        "result": pitch.result,
        "balls": pitch.balls,
        "strikes": pitch.strikes,
        "inning": pitch.inning,
        "bucket": bucket,
        "cf_key": keys["cf"],
        "dugout1_key": keys["dugout1"],
        "dugout3_key": keys["dugout3"],
    }


def write_catalog(rows: list[dict], path: str) -> None:
    pd.DataFrame(rows).to_parquet(path, index=False)


def read_catalog(path: str) -> pd.DataFrame:
    return pd.read_parquet(path)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_catalog.py -v`
Expected: PASS (2 passed)

- [ ] **Step 5: Commit**

```bash
git add clipping/catalog.py tests/test_catalog.py
git commit -m "feat: build per-game Parquet clip catalog"
```

---

## Task 8: Game configuration

**Files:**
- Create: `clipping/config.py`
- Create: `tests/fixtures/game_config_sample.json`
- Create: `tests/test_config.py`

**Interfaces:**
- Consumes: `timecode_to_seconds` from `clipping.timecodes`.
- Produces:
  - `ANGLES: tuple[str, ...]` = `("cf", "dugout1", "dugout3")`.
  - `GameConfig` dataclass: `game_id: str`, `season: str`, `bucket: str`, `trackman_csv: str`, `videos: dict[str, str]`, `anchors: dict[str, float]`, `pre_roll: float`, `duration: float`.
  - `load_config(path: str) -> GameConfig` — reads JSON; anchors given as timecodes are converted to seconds; validates all three angles present in `videos` and `anchors`.

- [ ] **Step 1: Write the fixture and failing test**

`tests/fixtures/game_config_sample.json`:
```json
{
  "game_id": "2026-03-01-LMU-vs-USD",
  "season": "2026",
  "bucket": "lmu-baseball-clips",
  "trackman_csv": "tests/fixtures/trackman_sample.csv",
  "videos": {
    "cf": "D:/footage/cf.mp4",
    "dugout1": "D:/footage/dugout1.mp4",
    "dugout3": "D:/footage/dugout3.mp4"
  },
  "anchors": {
    "cf": "00:04:12",
    "dugout1": "00:04:15",
    "dugout3": "00:04:10"
  },
  "pre_roll": 1.0,
  "duration": 3.0
}
```

`tests/test_config.py`:
```python
import json

import pytest

from clipping.config import ANGLES, GameConfig, load_config

SAMPLE = "tests/fixtures/game_config_sample.json"


def test_angles_constant():
    assert ANGLES == ("cf", "dugout1", "dugout3")


def test_loads_and_converts_anchors():
    cfg = load_config(SAMPLE)
    assert isinstance(cfg, GameConfig)
    assert cfg.season == "2026"
    assert cfg.anchors["cf"] == 252.0
    assert cfg.anchors["dugout3"] == 250.0
    assert cfg.pre_roll == 1.0


def test_missing_angle_raises(tmp_path):
    data = json.load(open(SAMPLE))
    del data["anchors"]["dugout1"]
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="dugout1"):
        load_config(str(bad))
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_config.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'clipping.config'`

- [ ] **Step 3: Write minimal implementation**

`clipping/config.py`:
```python
"""Per-game configuration loading."""

import json
from dataclasses import dataclass

from clipping.timecodes import timecode_to_seconds

ANGLES: tuple[str, ...] = ("cf", "dugout1", "dugout3")


@dataclass
class GameConfig:
    game_id: str
    season: str
    bucket: str
    trackman_csv: str
    videos: dict[str, str]
    anchors: dict[str, float]
    pre_roll: float
    duration: float


def _anchor_seconds(value) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    return timecode_to_seconds(str(value))


def load_config(path: str) -> GameConfig:
    with open(path) as fh:
        data = json.load(fh)

    videos = data["videos"]
    anchors = {k: _anchor_seconds(v) for k, v in data["anchors"].items()}
    for angle in ANGLES:
        if angle not in videos:
            raise ValueError(f"Missing video for angle: {angle}")
        if angle not in anchors:
            raise ValueError(f"Missing anchor for angle: {angle}")

    return GameConfig(
        game_id=data["game_id"],
        season=data["season"],
        bucket=data["bucket"],
        trackman_csv=data["trackman_csv"],
        videos=videos,
        anchors=anchors,
        pre_roll=float(data.get("pre_roll", 1.0)),
        duration=float(data.get("duration", 3.0)),
    )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_config.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: Commit**

```bash
git add clipping/config.py tests/test_config.py tests/fixtures/game_config_sample.json
git commit -m "feat: load per-game config with anchor timecode conversion"
```

---

## Task 9: Pipeline orchestration

**Files:**
- Create: `clipping/pipeline.py`
- Create: `tests/test_pipeline.py`

**Interfaces:**
- Consumes: `GameConfig`, `ANGLES`, `parse_trackman_csv`, `clip_start_seconds`, `s3_key`, `upload_file`, `build_catalog_row`, `write_catalog`.
- Produces:
  - `run_game(config, s3_client, work_dir, clip_fn=cut_clip) -> str` — for every pitch × every angle: computes start, cuts a clip into `work_dir`, uploads it, records its key; writes the per-game catalog to `work_dir/{game_id}.parquet`, uploads that Parquet to `catalog/{season}/{game_id}.parquet`, and returns the catalog's S3 key. `clip_fn` is injectable for testing.

- [ ] **Step 1: Write the failing test**

`tests/test_pipeline.py` (uses the `s3_client` fixture from `tests/conftest.py`, created in Task 6):
```python
from clipping.catalog import read_catalog
from clipping.config import load_config
from clipping.pipeline import run_game

SAMPLE = "tests/fixtures/game_config_sample.json"


def fake_clip(input_path, start, duration, output_path):
    with open(output_path, "wb") as fh:
        fh.write(b"fake-clip")


def test_run_game_uploads_clips_and_catalog(tmp_path, s3_client):
    cfg = load_config(SAMPLE)
    s3_client.create_bucket(Bucket=cfg.bucket)

    catalog_key = run_game(cfg, s3_client, str(tmp_path), clip_fn=fake_clip)

    # 3 pitches x 3 angles = 9 clip objects, plus 1 catalog object.
    listing = s3_client.list_objects_v2(Bucket=cfg.bucket)
    keys = {o["Key"] for o in listing["Contents"]}
    assert len([k for k in keys if k.endswith(".mp4")]) == 9
    assert catalog_key == "catalog/2026/2026-03-01-LMU-vs-USD.parquet"
    assert catalog_key in keys

    # First pitch clip lands at expected key.
    assert "2026/2026-03-01-LMU-vs-USD/uid-a/cf.mp4" in keys

    # Catalog has one row per pitch with all three angle keys.
    local_catalog = tmp_path / "2026-03-01-LMU-vs-USD.parquet"
    df = read_catalog(str(local_catalog))
    assert len(df) == 3
    assert set(df["cf_key"]) >= {"2026/2026-03-01-LMU-vs-USD/uid-a/cf.mp4"}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_pipeline.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'clipping.pipeline'`

- [ ] **Step 3: Write minimal implementation**

`clipping/pipeline.py`:
```python
"""Orchestrate one game: parse -> cut -> upload -> catalog."""

import os

from clipping.catalog import build_catalog_row, write_catalog
from clipping.clipper import cut_clip
from clipping.config import ANGLES, GameConfig
from clipping.sync import clip_start_seconds
from clipping.trackman import parse_trackman_csv
from clipping.uploader import s3_key, upload_file


def run_game(config: GameConfig, s3_client, work_dir: str, clip_fn=cut_clip) -> str:
    os.makedirs(work_dir, exist_ok=True)
    pitches = parse_trackman_csv(config.trackman_csv)
    if not pitches:
        raise ValueError("No pitches found in Trackman CSV")
    first_ts = pitches[0].timestamp

    rows = []
    for pitch in pitches:
        keys: dict[str, str] = {}
        for angle in ANGLES:
            start = clip_start_seconds(
                pitch.timestamp, first_ts, config.anchors[angle], config.pre_roll
            )
            local_clip = os.path.join(work_dir, f"{pitch.pitch_uid}_{angle}.mp4")
            clip_fn(config.videos[angle], start, config.duration, local_clip)
            key = s3_key(config.season, config.game_id, pitch.pitch_uid, angle)
            upload_file(s3_client, local_clip, config.bucket, key)
            keys[angle] = key
        rows.append(
            build_catalog_row(pitch, config.season, config.game_id, config.bucket, keys)
        )

    local_catalog = os.path.join(work_dir, f"{config.game_id}.parquet")
    write_catalog(rows, local_catalog)
    catalog_key = f"catalog/{config.season}/{config.game_id}.parquet"
    upload_file(s3_client, local_catalog, config.bucket, catalog_key)
    return catalog_key
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_pipeline.py -v`
Expected: PASS (1 passed)

- [ ] **Step 5: Commit**

```bash
git add clipping/pipeline.py tests/test_pipeline.py
git commit -m "feat: orchestrate per-game clip + catalog pipeline"
```

---

## Task 10: CLI entrypoint

**Files:**
- Create: `clipping/cli.py`
- Create: `clipping/__main__.py`
- Create: `tests/test_cli.py`

**Interfaces:**
- Consumes: `load_config`, `run_game`.
- Produces:
  - `build_parser() -> argparse.ArgumentParser` — supports `run --config PATH [--work-dir DIR] [--region REGION]`.
  - `main(argv=None) -> int` — parses args, loads config, creates a boto3 S3 client, calls `run_game`, prints the catalog key, returns 0.

- [ ] **Step 1: Write the failing test**

`tests/test_cli.py`:
```python
from clipping.cli import build_parser, main


def test_parser_reads_run_args():
    args = build_parser().parse_args(
        ["run", "--config", "game.json", "--work-dir", "out"]
    )
    assert args.command == "run"
    assert args.config == "game.json"
    assert args.work_dir == "out"


def test_main_invokes_run_game(monkeypatch, tmp_path):
    captured = {}

    def fake_load_config(path):
        captured["config_path"] = path
        return "CFG"

    def fake_boto_client(service, region_name=None):
        return "S3CLIENT"

    def fake_run_game(cfg, client, work_dir):
        captured["args"] = (cfg, client, work_dir)
        return "catalog/2026/G1.parquet"

    monkeypatch.setattr("clipping.cli.load_config", fake_load_config)
    monkeypatch.setattr("clipping.cli.boto3.client", fake_boto_client)
    monkeypatch.setattr("clipping.cli.run_game", fake_run_game)

    rc = main(["run", "--config", "game.json", "--work-dir", str(tmp_path)])

    assert rc == 0
    assert captured["config_path"] == "game.json"
    assert captured["args"] == ("CFG", "S3CLIENT", str(tmp_path))
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_cli.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'clipping.cli'`

- [ ] **Step 3: Write minimal implementation**

`clipping/cli.py`:
```python
"""Command-line entrypoint for the clipping engine."""

import argparse

import boto3

from clipping.config import load_config
from clipping.pipeline import run_game


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="clipping")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="Cut and upload clips for one game")
    run.add_argument("--config", required=True, help="Path to game config JSON")
    run.add_argument("--work-dir", default="clips_out", help="Local scratch dir")
    run.add_argument("--region", default="us-east-1", help="AWS region")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "run":
        cfg = load_config(args.config)
        client = boto3.client("s3", region_name=args.region)
        catalog_key = run_game(cfg, client, args.work_dir)
        print(f"Catalog written: s3://{cfg.bucket}/{catalog_key}")
    return 0
```

`clipping/__main__.py`:
```python
import sys

from clipping.cli import main

if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_cli.py -v`
Expected: PASS (2 passed)

- [ ] **Step 5: Run the full suite and commit**

Run: `python -m pytest -v`
Expected: PASS (all tests green)

```bash
git add clipping/cli.py clipping/__main__.py tests/test_cli.py
git commit -m "feat: add CLI entrypoint for running a game"
```

---

## Task 11: README and operator runbook

**Files:**
- Modify: `README.md`

**Interfaces:**
- Consumes: everything above.
- Produces: operator-facing docs (no tests — documentation task).

- [ ] **Step 1: Write the README**

Replace `README.md` with:
```markdown
# LMU Baseball Video Clipping Engine

Cuts a 3-second clip of every Trackman-logged pitch from three continuous camera
angles (`cf`, `dugout1`, `dugout3`), uploads them to S3, and writes a per-game
Parquet catalog that a frontend can query.

## Prerequisites

- Python 3.11+
- **ffmpeg** installed and on your PATH (`ffmpeg -version` to check)
- AWS credentials configured (`aws configure`) with write access to the clips bucket

## Install

    pip install -e ".[dev]"

## Run one game

1. Copy the SanDisk footage (or point at it in place).
2. Note the video timecode of the **first pitch** in each of the three angles.
3. Write a game config JSON (see `tests/fixtures/game_config_sample.json`):
   - `videos`: path to each angle's mp4
   - `anchors`: first-pitch timecode per angle (`"HH:MM:SS"`)
   - `trackman_csv`, `game_id`, `season`, `bucket`
4. Run:

       python -m clipping run --config path/to/game.json --work-dir clips_out

Clips upload to `s3://<bucket>/<season>/<game_id>/<pitch_uid>/<angle>.mp4` and the
catalog to `s3://<bucket>/catalog/<season>/<game_id>.parquet`.

## Calibrating a new venue

Trackman column names can vary by export. If parsing fails, check the CSV header
against `DEFAULT_COLUMNS` in `clipping/trackman.py` and pass an override map.
Before batching a season, run one test game and spot-check that clips are
centered on the pitch; adjust `pre_roll`/`duration` in the config if needed.

## Tests

    python -m pytest -v
```

- [ ] **Step 2: Commit**

```bash
git add README.md
git commit -m "docs: operator runbook for the clipping engine"
```

---

## Self-Review Notes

- **Spec coverage:** repo/org structure (spec §Repository) is documentation, not code — captured in the design spec, not this plan. Engine pipeline (§Architecture) → Tasks 3–10. Sync model → Task 4. Catalog/data model → Task 7 (keys not URLs, per spec's presigned-URL note). S3 layout → Task 6. Config/anchors → Task 8. The Streamlit frontend (§Frontend) is intentionally a **separate plan in the `streamlit-dashboards` repo** — noted at plan top.
- **Presigned URLs:** spec mentioned `s3_*_url` columns; this plan stores S3 **keys** instead and mints presigned URLs in the frontend, because presigned URLs expire. This is a deliberate, consistent refinement.
- **Type consistency:** `ANGLES` keys (`cf`/`dugout1`/`dugout3`) are used identically across config, uploader, catalog, and pipeline. `Pitch` fields match between `trackman.py` and `catalog.py`. `run_game`'s `clip_fn` signature matches `cut_clip`'s positional args.
- **Deferred to real data:** exact Trackman column names (Task 3 note) and final `pre_roll`/`duration` calibration (Task 11) — both are operator-verifiable knobs, not code gaps.
