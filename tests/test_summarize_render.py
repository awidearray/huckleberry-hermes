"""Summaries and rendering, exercised against the REAL py-huckleberry-api models."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from huckleberry_api.firebase_types import (
    FirebaseActivityIntervalData,
    FirebaseBottleFeedIntervalData,
    FirebaseBreastFeedIntervalData,
    FirebaseDiaperData,
    FirebaseGrowthData,
    FirebaseMedicationData,
    FirebasePumpIntervalData,
    FirebaseSleepIntervalData,
    FirebaseSolidsFeedIntervalData,
    FirebaseTemperatureData,
    SolidsFoodEntry,
)

from huckleberry_cli import render, summarize

TZ = ZoneInfo("America/Los_Angeles")
# 2025-06-30 12:00:00 -07:00  == 1751310000 (UTC seconds)
T = 1751310000


def test_format_duration():
    assert render.format_duration(0) == "0s"
    assert render.format_duration(45) == "45s"
    assert render.format_duration(60) == "1m"
    assert render.format_duration(90) == "1m 30s"
    assert render.format_duration(3600) == "1h"
    assert render.format_duration(3660) == "1h 1m"
    assert render.format_duration(7500) == "2h 5m"
    assert render.format_duration(None) is None


def test_volume_conversions():
    assert round(render.to_ml(1, "oz"), 4) == 29.5735
    assert render.to_ml(100, "ml") == 100
    assert round(render.to_oz(29.5735295625, "ml"), 4) == 1.0


def test_epoch_normalization_and_local_iso():
    assert render.normalize_epoch(T * 1000) == T  # millis collapse to seconds
    iso = render.epoch_to_local_iso(T, TZ)
    assert iso.startswith("2025-06-30T12:00:00")
    assert iso.endswith("-07:00")


def test_sleep_summary_totals():
    sleeps = [
        FirebaseSleepIntervalData(start=T, duration=3600, offset=420),
        FirebaseSleepIntervalData(start=T + 7200, duration=1800, offset=420),
    ]
    s = summarize.summarize_sleep(sleeps)
    assert s["count"] == 2
    assert s["total_seconds"] == 5400
    assert s["total"] == "1h 30m"
    assert s["longest"] == "1h"


def test_feed_summary_mixed_units_and_modes():
    feeds = [
        FirebaseBottleFeedIntervalData(mode="bottle", start=T, bottleType="Formula", amount=120, units="ml", offset=420),
        FirebaseBottleFeedIntervalData(mode="bottle", start=T, bottleType="Breast Milk", amount=4, units="oz", offset=420),
        FirebaseBreastFeedIntervalData(mode="breast", start=T, lastSide="left", leftDuration=300, rightDuration=240, offset=420),
        FirebaseSolidsFeedIntervalData(
            mode="solids",
            start=T,
            offset=420,
            foods={"f1": SolidsFoodEntry(id="f1", created_name="Banana", source="curated")},
        ),
    ]
    f = summarize.summarize_feeds(feeds)
    assert f["bottle"]["count"] == 2
    # 120 ml + 4 oz(=118.29 ml) = 238.29 ml
    assert f["bottle"]["total_ml"] == round(120 + 4 * render.OZ_TO_ML, 1)
    assert f["nursing"]["count"] == 1
    assert f["nursing"]["total_seconds"] == 540
    assert f["solids"]["count"] == 1
    assert f["solids"]["foods"] == ["Banana"]


def test_diaper_summary_both_counts_wet_and_dirty():
    diapers = [
        FirebaseDiaperData(mode="pee", start=T, offset=420),
        FirebaseDiaperData(mode="poo", start=T, offset=420),
        FirebaseDiaperData(mode="both", start=T, offset=420),
        FirebaseDiaperData(mode="dry", start=T, offset=420),
    ]
    d = summarize.summarize_diapers(diapers)
    assert d == {"total": 4, "pee": 1, "poo": 1, "both": 1, "dry": 1, "wet": 2, "dirty": 2}


def test_pump_summary():
    pumps = [
        FirebasePumpIntervalData(start=T, entryMode="leftright", leftAmount=60, rightAmount=40, units="ml", offset=420),
        FirebasePumpIntervalData(start=T, entryMode="total", leftAmount=1, rightAmount=1, units="oz", offset=420),
    ]
    p = summarize.summarize_pump(pumps)
    assert p["count"] == 2
    assert p["total_ml"] == round(100 + 2 * render.OZ_TO_ML, 1)


def test_activity_summary():
    acts = [
        FirebaseActivityIntervalData(mode="tummyTime", start=T, offset=420, duration=600),
        FirebaseActivityIntervalData(mode="bath", start=T, offset=420, duration=900),
        FirebaseActivityIntervalData(mode="tummyTime", start=T, offset=420, duration=300),
    ]
    a = summarize.summarize_activities(acts)
    assert a["count"] == 3
    assert a["by_mode"] == {"tummyTime": 2, "bath": 1}
    assert a["total_seconds"] == 1800


def test_health_summary_and_render():
    entries = [
        FirebaseTemperatureData(mode="temperature", start=T, offset=420, amount=100.4, units="F"),
        FirebaseTemperatureData(mode="temperature", start=T + 100, offset=420, amount=99.1, units="F"),
        FirebaseMedicationData(mode="medication", start=T, offset=420, medication_name="Tylenol", amount=2.5, units="ml"),
    ]
    h = summarize.summarize_health(entries, TZ)
    assert h["temperature_count"] == 2
    assert h["medication_count"] == 1
    assert h["highest_temperature"]["temperature"] == 100.4

    temp_ev = render.health_event(entries[0], TZ)
    assert temp_ev["type"] == "temperature" and temp_ev["temperature"] == 100.4
    med_ev = render.health_event(entries[2], TZ)
    assert med_ev["type"] == "medication" and med_ev["medication"] == "Tylenol"
    # growth flows through health_event too
    growth = FirebaseGrowthData(mode="growth", start=T, offset=420, weight=5.2, weightUnits="kg")
    assert render.health_event(growth, TZ)["type"] == "growth"


def test_build_summary_headline():
    start = datetime(2026, 6, 30, 0, 0, tzinfo=TZ)
    end = datetime(2026, 6, 30, 14, 30, tzinfo=TZ)
    out = summarize.build_summary(
        start=start,
        end=end,
        tz=TZ,
        sleep=[FirebaseSleepIntervalData(start=T, duration=3600, offset=420)],
        feeds=[FirebaseBottleFeedIntervalData(mode="bottle", start=T, bottleType="Formula", amount=120, units="ml", offset=420)],
        diapers=[FirebaseDiaperData(mode="both", start=T, offset=420)],
        pump=[],
        activities=[],
        health=[FirebaseTemperatureData(mode="temperature", start=T, offset=420, amount=100.4, units="F")],
        latest_growth=FirebaseGrowthData(mode="growth", start=T, offset=420, weight=5.2, weightUnits="kg"),
    )
    assert "Sleep: 1h" in out["headline"]
    assert "1 bottle(s)" in out["headline"]
    assert "1 wet, 1 dirty" in out["headline"]
    assert "Highest temp: 100.4°F" in out["headline"]
    assert out["health"]["temperature_count"] == 1
    assert out["latest_growth"]["weight"] == 5.2
    assert out["range"]["start"].startswith("2026-06-30T00:00")


def test_event_renderers():
    bottle = FirebaseBottleFeedIntervalData(mode="bottle", start=T, bottleType="Formula", amount=4, units="oz", offset=420)
    ev = render.feed_event(bottle, TZ)
    assert ev["type"] == "feed:bottle"
    assert ev["amount_ml"] == round(4 * render.OZ_TO_ML, 1)

    sleep = FirebaseSleepIntervalData(start=T, duration=5400, offset=420)
    sev = render.sleep_event(sleep, TZ)
    assert sev["duration"] == "1h 30m"
    assert sev["end"] > sev["start"]

    diaper = FirebaseDiaperData(mode="poo", start=T, offset=420, color="yellow", consistency="solid")
    dev = render.diaper_event(diaper, TZ)
    assert dev["mode"] == "poo" and dev["color"] == "yellow"
