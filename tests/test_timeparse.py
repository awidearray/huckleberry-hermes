"""Time parsing: relative, clock, ISO, epoch, and named ranges."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from huckleberry_cli.timeparse import parse_instant, parse_range

TZ = ZoneInfo("America/Los_Angeles")
NOW = datetime(2026, 6, 30, 14, 30, 0, tzinfo=TZ)


def test_now_and_empty():
    assert parse_instant("now", TZ, NOW) == NOW
    assert parse_instant("", TZ, NOW) == NOW
    assert parse_instant(None, TZ, NOW) == NOW


@pytest.mark.parametrize(
    "text, delta",
    [
        ("3h ago", timedelta(hours=3)),
        ("-90m", timedelta(minutes=90)),
        ("1h30m ago", timedelta(hours=1, minutes=30)),
        ("45s ago", timedelta(seconds=45)),
        ("2d ago", timedelta(days=2)),
        ("1.5h ago", timedelta(hours=1, minutes=30)),
    ],
)
def test_relative_past(text, delta):
    assert parse_instant(text, TZ, NOW) == NOW - delta


def test_relative_future():
    assert parse_instant("in 20m", TZ, NOW) == NOW + timedelta(minutes=20)
    assert parse_instant("+2h", TZ, NOW) == NOW + timedelta(hours=2)


@pytest.mark.parametrize(
    "text, hour, minute",
    [("9am", 9, 0), ("9:30 am", 9, 30), ("13:00", 13, 0), ("1:05 pm", 13, 5), ("12am", 0, 0), ("12pm", 12, 0)],
)
def test_clock_today(text, hour, minute):
    got = parse_instant(text, TZ, NOW)
    assert (got.year, got.month, got.day, got.hour, got.minute) == (2026, 6, 30, hour, minute)
    assert got.tzinfo is TZ


def test_iso_naive_gets_zone():
    got = parse_instant("2026-06-30T13:00", TZ, NOW)
    assert got == datetime(2026, 6, 30, 13, 0, tzinfo=TZ)


def test_iso_with_offset_preserved():
    got = parse_instant("2026-06-30T13:00:00-04:00", TZ, NOW)
    assert got.utcoffset() == timedelta(hours=-4)


def test_iso_date_only():
    got = parse_instant("2026-06-30", TZ, NOW)
    assert (got.hour, got.minute) == (0, 0)


def test_epoch_seconds_and_millis():
    secs = parse_instant("1751304600", TZ, NOW)
    millis = parse_instant("1751304600000", TZ, NOW)
    assert secs == millis
    assert secs.tzinfo is TZ


def test_unrecognized_raises():
    with pytest.raises(ValueError):
        parse_instant("sometime nextish", TZ, NOW)


@pytest.mark.parametrize("text", ["2 months ago", "1 month ago", "3 min ago", "5 days ish ago"])
def test_spelled_out_units_rejected_not_misparsed(text):
    # Regression: "2 months ago" must NOT silently become "2 minutes ago".
    with pytest.raises(ValueError):
        parse_instant(text, TZ, NOW)


def test_compact_forms_still_accepted_after_guard():
    assert parse_instant("-1h30m", TZ, NOW) == NOW - timedelta(hours=1, minutes=30)
    assert parse_instant("in 45s", TZ, NOW) == NOW + timedelta(seconds=45)
    assert parse_instant("-1.5h", TZ, NOW) == NOW - timedelta(hours=1, minutes=30)


def test_range_today():
    start, end = parse_range("today", TZ, now=NOW)
    assert start == datetime(2026, 6, 30, 0, 0, tzinfo=TZ)
    assert end == NOW


def test_range_yesterday():
    start, end = parse_range("yesterday", TZ, now=NOW)
    assert start == datetime(2026, 6, 29, 0, 0, tzinfo=TZ)
    assert end == datetime(2026, 6, 30, 0, 0, tzinfo=TZ)


def test_range_rolling():
    start, end = parse_range("24h", TZ, now=NOW)
    assert end == NOW
    assert start == NOW - timedelta(hours=24)
    start7, _ = parse_range("7d", TZ, now=NOW)
    assert start7 == NOW - timedelta(days=7)


def test_range_custom_overrides_name():
    start, end = parse_range("today", TZ, start="3h ago", end="1h ago", now=NOW)
    assert start == NOW - timedelta(hours=3)
    assert end == NOW - timedelta(hours=1)


def test_range_custom_end_defaults_now():
    start, end = parse_range(None, TZ, start="2h ago", now=NOW)
    assert end == NOW


def test_range_end_before_start_raises():
    with pytest.raises(ValueError):
        parse_range(None, TZ, start="1h ago", end="3h ago", now=NOW)


def test_range_unknown_name_raises():
    with pytest.raises(ValueError):
        parse_range("fortnight", TZ, now=NOW)
