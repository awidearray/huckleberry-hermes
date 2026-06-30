"""Formatting helpers: epoch -> local time, durations, volumes, and event serialization.

These operate on plain attributes (``.start``, ``.duration``, ``.amount`` …) so they work
with the library's pydantic models without importing them, and stay trivially unit-testable.
"""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

OZ_TO_ML = 29.5735295625
_MILLIS_THRESHOLD = 100_000_000_000


def normalize_epoch(value: int | float) -> float:
    """Return unix seconds, treating values >= 1e11 as milliseconds (lib convention)."""
    seconds = float(value)
    if abs(seconds) >= _MILLIS_THRESHOLD:
        return seconds / 1000.0
    return seconds


def epoch_to_local_iso(value: int | float | None, tz: ZoneInfo) -> str | None:
    """Convert a Firestore epoch value to an ISO 8601 string in ``tz``."""
    if value is None:
        return None
    return datetime.fromtimestamp(normalize_epoch(value), timezone.utc).astimezone(tz).isoformat()


def format_duration(seconds: int | float | None) -> str | None:
    """Human duration: ``2h 5m``, ``45m``, ``30s``. ``None`` passes through."""
    if seconds is None:
        return None
    total = int(round(float(seconds)))
    if total < 0:
        return "-" + (format_duration(-total) or "0s")
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}h {minutes}m" if minutes else f"{hours}h"
    if minutes:
        return f"{minutes}m {secs}s" if secs else f"{minutes}m"
    return f"{secs}s"


def to_ml(amount: float, units: str) -> float:
    return amount * OZ_TO_ML if units == "oz" else amount


def to_oz(amount: float, units: str) -> float:
    return amount if units == "oz" else amount / OZ_TO_ML


def format_volume(ml: float) -> str:
    """Render a millilitre volume with its ounce equivalent."""
    return f"{round(ml, 1):g} ml ({round(ml / OZ_TO_ML, 2):g} oz)"


def sleep_event(item, tz: ZoneInfo) -> dict:
    start_iso = epoch_to_local_iso(item.start, tz)
    duration = item.duration
    end_iso = epoch_to_local_iso(normalize_epoch(item.start) + float(duration), tz) if duration is not None else None
    return {
        "type": "sleep",
        "start": start_iso,
        "end": end_iso,
        "duration_seconds": duration,
        "duration": format_duration(duration),
    }


def feed_event(item, tz: ZoneInfo) -> dict:
    mode = item.mode
    base = {"type": f"feed:{mode}", "start": epoch_to_local_iso(item.start, tz)}
    if mode == "bottle":
        ml = to_ml(float(item.amount), item.units)
        base.update(
            {
                "bottle_type": item.bottleType,
                "amount": item.amount,
                "units": item.units,
                "amount_ml": round(ml, 1),
                "amount_oz": round(ml / OZ_TO_ML, 2),
            }
        )
    elif mode == "breast":
        left = float(item.leftDuration or 0)
        right = float(item.rightDuration or 0)
        base.update(
            {
                "last_side": item.lastSide,
                "left_seconds": item.leftDuration,
                "right_seconds": item.rightDuration,
                "total_seconds": left + right,
                "duration": format_duration(left + right),
            }
        )
    elif mode == "solids":
        foods = [entry.created_name for entry in (item.foods or {}).values()]
        reactions = [name for name, present in (item.reactions or {}).items() if present]
        base.update({"foods": foods, "reactions": reactions})
    if getattr(item, "notes", None):
        base["notes"] = item.notes
    return base


def diaper_event(item, tz: ZoneInfo) -> dict:
    event = {
        "type": "diaper",
        "start": epoch_to_local_iso(item.start, tz),
        "mode": item.mode,
        "color": item.color,
        "consistency": item.consistency,
        "rash": item.diaperRash,
    }
    if item.isPotty:
        event["potty"] = True
        event["how_it_happened"] = item.howItHappened
    if item.notes:
        event["notes"] = item.notes
    return event


def pump_event(item, tz: ZoneInfo) -> dict:
    left = float(item.leftAmount or 0)
    right = float(item.rightAmount or 0)
    total_ml = to_ml(left + right, item.units)
    return {
        "type": "pump",
        "start": epoch_to_local_iso(item.start, tz),
        "left": item.leftAmount,
        "right": item.rightAmount,
        "units": item.units,
        "total_ml": round(total_ml, 1),
        "total_oz": round(total_ml / OZ_TO_ML, 2),
        "duration": format_duration(item.duration),
    }


def activity_event(item, tz: ZoneInfo) -> dict:
    return {
        "type": f"activity:{item.mode}",
        "start": epoch_to_local_iso(item.start, tz),
        "duration_seconds": item.duration,
        "duration": format_duration(item.duration),
        "notes": item.notes,
    }


def growth_event(item, tz: ZoneInfo) -> dict:
    return {
        "type": "growth",
        "start": epoch_to_local_iso(item.start, tz),
        "weight": item.weight,
        "weight_units": item.weightUnits,
        "height": item.height,
        "height_units": item.heightUnits,
        "head": item.head,
        "head_units": item.headUnits,
    }


def health_event(item, tz: ZoneInfo) -> dict:
    """Render a health entry (the growth | medication | temperature union)."""
    when = epoch_to_local_iso(item.start, tz)
    if item.mode == "temperature":
        return {"type": "temperature", "start": when, "temperature": item.amount, "units": item.units}
    if item.mode == "medication":
        return {
            "type": "medication",
            "start": when,
            "medication": item.medication_name,
            "amount": item.amount,
            "units": item.units,
            "notes": item.notes,
        }
    return growth_event(item, tz)
