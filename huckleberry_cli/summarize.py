"""Aggregate typed interval lists into structured + human-readable summaries.

Feed intervals are a discriminated union; we branch on the ``.mode`` attribute
(``breast`` / ``bottle`` / ``solids``) rather than importing the model classes.
"""

from __future__ import annotations

from zoneinfo import ZoneInfo

from .render import OZ_TO_ML, epoch_to_local_iso, format_duration, format_volume, to_ml


def summarize_sleep(intervals: list) -> dict:
    durations = [float(item.duration) for item in intervals if item.duration is not None]
    total = sum(durations)
    last_start = max((float(item.start) for item in intervals), default=None)
    return {
        "count": len(intervals),
        "total_seconds": total,
        "total": format_duration(total) if intervals else "0m",
        "longest_seconds": max(durations, default=0),
        "longest": format_duration(max(durations, default=0)) if durations else None,
        "last_start_epoch": last_start,
    }


def summarize_feeds(intervals: list) -> dict:
    bottle_count = 0
    bottle_ml = 0.0
    nursing_count = 0
    nursing_seconds = 0.0
    left_seconds = 0.0
    right_seconds = 0.0
    solids_count = 0
    solids_foods: list[str] = []

    for item in intervals:
        mode = item.mode
        if mode == "bottle":
            bottle_count += 1
            bottle_ml += to_ml(float(item.amount), item.units)
        elif mode == "breast":
            nursing_count += 1
            left = float(item.leftDuration or 0)
            right = float(item.rightDuration or 0)
            left_seconds += left
            right_seconds += right
            nursing_seconds += left + right
        elif mode == "solids":
            solids_count += 1
            solids_foods.extend(entry.created_name for entry in (item.foods or {}).values())

    return {
        "bottle": {
            "count": bottle_count,
            "total_ml": round(bottle_ml, 1),
            "total_oz": round(bottle_ml / OZ_TO_ML, 2),
            "total": format_volume(bottle_ml) if bottle_count else "0 ml (0 oz)",
        },
        "nursing": {
            "count": nursing_count,
            "total_seconds": nursing_seconds,
            "total": format_duration(nursing_seconds) if nursing_count else "0m",
            "left_seconds": left_seconds,
            "right_seconds": right_seconds,
        },
        "solids": {
            "count": solids_count,
            "foods": solids_foods,
        },
    }


def summarize_diapers(intervals: list) -> dict:
    counts = {"pee": 0, "poo": 0, "both": 0, "dry": 0}
    for item in intervals:
        if item.mode in counts:
            counts[item.mode] += 1
    wet = counts["pee"] + counts["both"]
    dirty = counts["poo"] + counts["both"]
    return {
        "total": len(intervals),
        "pee": counts["pee"],
        "poo": counts["poo"],
        "both": counts["both"],
        "dry": counts["dry"],
        "wet": wet,
        "dirty": dirty,
    }


def summarize_pump(intervals: list) -> dict:
    total_ml = 0.0
    for item in intervals:
        total_ml += to_ml(float(item.leftAmount or 0) + float(item.rightAmount or 0), item.units)
    return {
        "count": len(intervals),
        "total_ml": round(total_ml, 1),
        "total_oz": round(total_ml / OZ_TO_ML, 2),
        "total": format_volume(total_ml) if intervals else "0 ml (0 oz)",
    }


def summarize_activities(intervals: list) -> dict:
    by_mode: dict[str, int] = {}
    total_seconds = 0.0
    for item in intervals:
        by_mode[item.mode] = by_mode.get(item.mode, 0) + 1
        total_seconds += float(item.duration or 0)
    return {
        "count": len(intervals),
        "by_mode": by_mode,
        "total_seconds": total_seconds,
        "total": format_duration(total_seconds) if intervals else "0m",
    }


def summarize_health(entries: list, tz: ZoneInfo) -> dict:
    """Count medication/temperature entries and surface the highest temperature."""
    medications = []
    temperatures = []
    for item in entries:
        if item.mode == "medication":
            medications.append({"medication": item.medication_name, "amount": item.amount, "units": item.units})
        elif item.mode == "temperature":
            temperatures.append({"temperature": item.amount, "units": item.units, "at": epoch_to_local_iso(item.start, tz)})
    highest = max(temperatures, key=lambda t: (t["temperature"] is not None, t["temperature"] or 0), default=None)
    return {
        "medications": medications,
        "medication_count": len(medications),
        "temperatures": temperatures,
        "temperature_count": len(temperatures),
        "highest_temperature": highest,
    }


def build_summary(
    *,
    start,
    end,
    tz: ZoneInfo,
    sleep: list,
    feeds: list,
    diapers: list,
    pump: list,
    activities: list,
    health: list | None = None,
    latest_growth=None,
) -> dict:
    """Assemble the full summary payload, including a one-line headline for chat replies."""
    sleep_s = summarize_sleep(sleep)
    feed_s = summarize_feeds(feeds)
    diaper_s = summarize_diapers(diapers)
    pump_s = summarize_pump(pump)
    activity_s = summarize_activities(activities)

    feed_bits = []
    if feed_s["bottle"]["count"]:
        feed_bits.append(f"{feed_s['bottle']['count']} bottle(s) {feed_s['bottle']['total']}")
    if feed_s["nursing"]["count"]:
        feed_bits.append(f"{feed_s['nursing']['count']} nursing ({feed_s['nursing']['total']})")
    if feed_s["solids"]["count"]:
        feed_bits.append(f"{feed_s['solids']['count']} solids")
    feed_text = ", ".join(feed_bits) if feed_bits else "no feeds"

    headline = (
        f"Sleep: {sleep_s['total']} over {sleep_s['count']} sleep(s). "
        f"Feeds: {feed_text}. "
        f"Diapers: {diaper_s['total']} ({diaper_s['wet']} wet, {diaper_s['dirty']} dirty)."
    )
    if pump_s["count"]:
        headline += f" Pumped: {pump_s['total']}."

    health_s = summarize_health(health or [], tz)
    if health_s["highest_temperature"] is not None:
        temp = health_s["highest_temperature"]
        headline += f" Highest temp: {temp['temperature']}°{temp['units']}."
    if health_s["medication_count"]:
        headline += f" Meds: {health_s['medication_count']}."

    growth = None
    if latest_growth is not None:
        growth = {
            "weight": latest_growth.weight,
            "weight_units": latest_growth.weightUnits,
            "height": latest_growth.height,
            "height_units": latest_growth.heightUnits,
            "head": latest_growth.head,
            "head_units": latest_growth.headUnits,
            "recorded": epoch_to_local_iso(latest_growth.start, tz),
        }

    return {
        "range": {"start": start.isoformat(), "end": end.isoformat()},
        "headline": headline,
        "sleep": sleep_s,
        "feeds": feed_s,
        "diapers": diaper_s,
        "pump": pump_s,
        "activities": activity_s,
        "health": health_s,
        "latest_growth": growth,
    }
