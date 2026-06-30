"""Parse human/agent-supplied time expressions into timezone-aware datetimes.

The agent (or a person) may phrase a time many ways. We accept, case-insensitively:

* ``now`` / empty           -> the current moment
* relative offsets          -> ``3h ago``, ``-90m``, ``1h30m ago``, ``in 20m``, ``+2h``
* clock times (today)       -> ``9am``, ``9:30 am``, ``13:00``, ``1:05 pm``
* ISO 8601                  -> ``2026-06-30``, ``2026-06-30T13:00``, ``2026-06-30T13:00:00-07:00``
* unix epoch                -> ``1751304000`` (seconds) or ``1751304000000`` (milliseconds)

Naive inputs are interpreted in the configured timezone. Everything returns an
aware ``datetime`` in that timezone so the library's ``.timestamp()`` is unambiguous.
"""

from __future__ import annotations

import re
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

# Single duration token, e.g. "90m", "1.5h", "2d", "45s".
_DURATION_TOKEN = re.compile(r"(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>[smhdw])", re.IGNORECASE)
_UNIT_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}

# Clock time like "9am", "9:30 am", "13:00", "1:05 pm".
_CLOCK = re.compile(
    r"^(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?(?::(?P<second>\d{2}))?\s*(?P<ampm>am|pm)?$",
    re.IGNORECASE,
)

_PURE_NUMBER = re.compile(r"^\d+(?:\.\d+)?$")
_MILLIS_THRESHOLD = 100_000_000_000  # values at/above this are treated as milliseconds


def _duration_seconds(text: str) -> float:
    """Sum every duration token in ``text``, rejecting any leftover text.

    The unit is a single letter, so a spelled-out unit would otherwise match on its
    first letter and silently drop the rest ("2 months" -> 2 minutes). We require the
    whole string (after removing tokens) to be blank, turning ambiguous phrasings into a
    clean error instead of a plausible-but-wrong time.
    """
    total = 0.0
    matched = False
    for match in _DURATION_TOKEN.finditer(text):
        matched = True
        total += float(match.group("value")) * _UNIT_SECONDS[match.group("unit").lower()]
    if not matched:
        raise ValueError(f"no duration found in {text!r}")
    if _DURATION_TOKEN.sub(" ", text).strip():
        raise ValueError(
            f"ambiguous duration {text!r}; use compact units like '90m', '1h30m', '2d', '1.5h'"
        )
    return total


def parse_instant(text: str | None, tz: ZoneInfo, now: datetime | None = None) -> datetime:
    """Parse a single point in time. Returns an aware datetime in ``tz``."""
    reference = now if now is not None else datetime.now(tz)
    if text is None:
        return reference
    raw = text.strip()
    if raw == "" or raw.lower() == "now":
        return reference
    lowered = raw.lower()

    # Relative: "<duration> ago", leading "-", "in <duration>", leading "+".
    if lowered.endswith(" ago"):
        return reference - timedelta(seconds=_duration_seconds(lowered[:-4]))
    if lowered.startswith("in "):
        return reference + timedelta(seconds=_duration_seconds(lowered[3:]))
    if lowered.startswith("-"):
        return reference - timedelta(seconds=_duration_seconds(lowered[1:]))
    if lowered.startswith("+"):
        return reference + timedelta(seconds=_duration_seconds(lowered[1:]))

    # Pure number -> unix epoch (seconds or milliseconds).
    if _PURE_NUMBER.match(raw):
        value = float(raw)
        if value >= _MILLIS_THRESHOLD:
            value /= 1000.0
        return datetime.fromtimestamp(value, tz)

    # ISO 8601 (date or datetime; naive gets the configured zone attached).
    iso_candidate = raw.replace(" ", "T", 1) if ("T" not in raw and ":" in raw and "-" in raw) else raw
    parsed = _try_fromisoformat(iso_candidate) or _try_fromisoformat(raw)
    if parsed is not None:
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=tz)

    # Clock time today.
    clock = _CLOCK.match(raw)
    if clock:
        hour = int(clock.group("hour"))
        minute = int(clock.group("minute") or 0)
        second = int(clock.group("second") or 0)
        ampm = (clock.group("ampm") or "").lower()
        if ampm == "pm" and hour != 12:
            hour += 12
        elif ampm == "am" and hour == 12:
            hour = 0
        if hour > 23 or minute > 59 or second > 59:
            raise ValueError(f"invalid clock time: {text!r}")
        return datetime.combine(reference.date(), time(hour, minute, second), tzinfo=tz)

    raise ValueError(
        f"unrecognized time {text!r}; use 'now', '3h ago', '-90m', '9:30am', "
        f"an ISO timestamp like 2026-06-30T13:00, or a unix epoch"
    )


def _try_fromisoformat(text: str) -> datetime | None:
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


# Named ranges -> number of seconds back from "now".
_NAMED_RANGE_SECONDS = {
    "24h": 86400,
    "48h": 172800,
    "72h": 259200,
    "7d": 604800,
    "week": 604800,
    "14d": 1209600,
    "30d": 2592000,
    "month": 2592000,
}


def parse_range(
    name: str | None,
    tz: ZoneInfo,
    *,
    start: str | None = None,
    end: str | None = None,
    now: datetime | None = None,
) -> tuple[datetime, datetime]:
    """Resolve a query window into ``(start, end)`` aware datetimes in ``tz``.

    Explicit ``start``/``end`` win. Otherwise a named range is used; ``today`` and
    ``yesterday`` are calendar-day windows, the rest are rolling windows ending now.
    """
    reference = now if now is not None else datetime.now(tz)

    if start is not None or end is not None:
        if start is None:
            raise ValueError("a custom range needs --start")
        start_dt = parse_instant(start, tz, reference)
        end_dt = parse_instant(end, tz, reference) if end is not None else reference
        if end_dt < start_dt:
            raise ValueError("--end is before --start")
        return start_dt, end_dt

    key = (name or "today").strip().lower()
    midnight_today = datetime.combine(reference.date(), time(0, 0, 0), tzinfo=tz)

    if key == "today":
        return midnight_today, reference
    if key == "yesterday":
        return midnight_today - timedelta(days=1), midnight_today
    if key in _NAMED_RANGE_SECONDS:
        return reference - timedelta(seconds=_NAMED_RANGE_SECONDS[key]), reference

    raise ValueError(
        f"unknown range {name!r}; use today, yesterday, 24h, 48h, 72h, 7d, 14d, 30d, "
        f"or pass --start/--end"
    )
