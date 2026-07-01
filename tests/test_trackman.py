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
