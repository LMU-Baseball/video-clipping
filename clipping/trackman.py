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
