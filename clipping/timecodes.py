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
