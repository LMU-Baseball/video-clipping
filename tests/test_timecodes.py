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
