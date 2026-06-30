"""`hb` — command-line interface to Huckleberry, built for an LLM agent to call.

Every command prints exactly one JSON object to stdout:

    success: {"ok": true,  "command": "...", "child": {...}, "result": ...}
    failure: {"ok": false, "command": "...", "error": "...", "error_type": "..."}

Exit code is 0 on success, 1 on a handled failure, 2 on argument-parsing errors.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from huckleberry_api.firebase_types import (
    ActivityMode,
    BottleType,
    DiaperMode,
    FeedSide,
    PooColor,
    PooConsistency,
    PottyResult,
    VolumeUnits,
)

from .client import HuckleberryClient, resolve_timezone
from .timeparse import parse_instant, parse_range


def _literal_values(alias) -> list[str]:
    """Extract the allowed strings from a typing.Literal alias for argparse choices."""
    return list(alias.__args__)


# Commands that don't need a specific child resolved.
_DISCOVERY_COMMANDS = {"children", "whoami", "foods-curated"}
_AMOUNT_CHOICES = ["little", "medium", "big"]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hb", description="Huckleberry baby-tracker CLI (JSON output)."
    )
    parser.add_argument("--child", help="Child nickname or id (overrides HUCKLEBERRY_CHILD).")
    parser.add_argument("--timezone", help="IANA timezone (overrides HUCKLEBERRY_TIMEZONE).")
    parser.add_argument("--pretty", action="store_true", help="Indent JSON output.")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_range(p: argparse.ArgumentParser) -> None:
        p.add_argument("--range", default="today", help="today|yesterday|24h|48h|72h|7d|14d|30d")
        p.add_argument("--start", help="Custom range start (overrides --range).")
        p.add_argument("--end", help="Custom range end (defaults to now when --start given).")

    # discovery / status
    sub.add_parser("children", help="List children on the account.")
    sub.add_parser("whoami", help="Show the logged-in account and its children.")
    sub.add_parser("status", help="Current live sleep/nursing timer state.")

    # summary + logs
    add_range(sub.add_parser("summary", help="Aggregated summary for a range."))
    for name in ("sleep-log", "feed-log", "diaper-log", "pump-log", "activity-log", "health-log"):
        add_range(sub.add_parser(name, help=f"List {name.split('-')[0]} events in a range."))

    # live sleep timer
    sleep = sub.add_parser("sleep", help="Drive the live sleep timer.")
    sleep.add_argument("action", choices=["start", "pause", "resume", "cancel", "complete"])

    # live nursing timer
    nursing = sub.add_parser("nursing", help="Drive the live nursing timer.")
    nursing.add_argument("action", choices=["start", "pause", "resume", "switch", "cancel", "complete"])
    nursing.add_argument("--side", choices=_literal_values(FeedSide), default=None)

    # explicit-time logging
    log_sleep = sub.add_parser("log-sleep", help="Log a completed sleep with explicit times.")
    log_sleep.add_argument("--start", required=True)
    log_sleep.add_argument("--end", required=True)
    log_sleep.add_argument("--notes")

    log_nursing = sub.add_parser("log-nursing", help="Log a completed nursing session.")
    log_nursing.add_argument("--start", required=True)
    log_nursing.add_argument("--end", required=True)
    log_nursing.add_argument("--side", choices=_literal_values(FeedSide), default="left")
    log_nursing.add_argument("--left-min", type=float, help="Minutes on the left side.")
    log_nursing.add_argument("--right-min", type=float, help="Minutes on the right side.")

    log_bottle = sub.add_parser("log-bottle", help="Log a bottle feed.")
    log_bottle.add_argument("--amount", type=float, required=True)
    log_bottle.add_argument("--type", dest="bottle_type", choices=_literal_values(BottleType), default="Formula")
    log_bottle.add_argument("--units", choices=_literal_values(VolumeUnits), default="ml")
    log_bottle.add_argument("--at", default="now")

    log_pump = sub.add_parser("log-pump", help="Log a pumping session.")
    log_pump.add_argument("--total", type=float, help="Total amount (split evenly L/R).")
    log_pump.add_argument("--left", type=float)
    log_pump.add_argument("--right", type=float)
    log_pump.add_argument("--minutes", type=float, help="Duration in minutes.")
    log_pump.add_argument("--units", choices=_literal_values(VolumeUnits), default="ml")
    log_pump.add_argument("--at", default="now")
    log_pump.add_argument("--notes")

    log_solids = sub.add_parser("log-solids", help="Log a solids meal (foods by name).")
    log_solids.add_argument("--foods", required=True, help="Comma-separated food names.")
    log_solids.add_argument("--reaction", choices=["LOVED", "MEH", "HATED", "ALLERGIC"], default=None)
    log_solids.add_argument("--at", default="now")
    log_solids.add_argument("--notes")

    log_diaper = sub.add_parser("log-diaper", help="Log a diaper change.")
    log_diaper.add_argument("--mode", choices=_literal_values(DiaperMode), required=True)
    log_diaper.add_argument("--pee", choices=_AMOUNT_CHOICES, default=None)
    log_diaper.add_argument("--poo", choices=_AMOUNT_CHOICES, default=None)
    log_diaper.add_argument("--color", choices=_literal_values(PooColor), default=None)
    log_diaper.add_argument("--consistency", choices=_literal_values(PooConsistency), default=None)
    log_diaper.add_argument("--rash", action="store_true")
    log_diaper.add_argument("--at", default="now")
    log_diaper.add_argument("--notes")

    log_potty = sub.add_parser("log-potty", help="Log a potty event.")
    log_potty.add_argument("--mode", choices=_literal_values(DiaperMode), required=True)
    log_potty.add_argument("--how", dest="how", choices=_literal_values(PottyResult), required=True)
    log_potty.add_argument("--pee", choices=_AMOUNT_CHOICES, default=None)
    log_potty.add_argument("--poo", choices=_AMOUNT_CHOICES, default=None)
    log_potty.add_argument("--color", choices=_literal_values(PooColor), default=None)
    log_potty.add_argument("--consistency", choices=_literal_values(PooConsistency), default=None)
    log_potty.add_argument("--at", default="now")
    log_potty.add_argument("--notes")

    log_growth = sub.add_parser("log-growth", help="Log growth measurements.")
    log_growth.add_argument("--weight", type=float)
    log_growth.add_argument("--height", type=float)
    log_growth.add_argument("--head", type=float)
    log_growth.add_argument("--units", choices=["metric", "imperial"], default="metric")
    log_growth.add_argument("--at", default="now")

    log_activity = sub.add_parser("log-activity", help="Log an activity (tummy time, bath, …).")
    log_activity.add_argument("--mode", choices=_literal_values(ActivityMode), required=True)
    log_activity.add_argument("--start", default="now")
    log_activity.add_argument("--minutes", type=float, help="Duration in minutes.")
    log_activity.add_argument("--notes")

    sub.add_parser("growth-latest", help="Latest recorded growth measurements.")
    sub.add_parser("foods-curated", help="List the curated solids food catalog.")
    foods_custom = sub.add_parser("foods-custom", help="List custom solids foods.")
    foods_custom.add_argument("--include-archived", action="store_true")
    add_food = sub.add_parser("add-food", help="Create a custom solids food.")
    add_food.add_argument("--name", required=True)
    add_food.add_argument("--image", default="")

    return parser


async def _dispatch(client: HuckleberryClient, args: argparse.Namespace):
    cmd = args.command
    tz = client.tz
    now = client.now()

    def minutes_to_seconds(value):
        return value * 60 if value is not None else None

    if cmd == "children":
        return await client.list_children()
    if cmd == "whoami":
        return await client.whoami()
    if cmd == "foods-curated":
        return await client.foods_curated()

    if cmd == "status":
        return await client.status()
    if cmd == "foods-custom":
        return await client.foods_custom(args.include_archived)
    if cmd == "add-food":
        return await client.add_food(args.name, args.image)
    if cmd == "growth-latest":
        return await client.growth_latest()

    if cmd == "summary":
        start, end = parse_range(args.range, tz, start=args.start, end=args.end, now=now)
        return await client.summary(start, end)
    if cmd in {"sleep-log", "feed-log", "diaper-log", "pump-log", "activity-log", "health-log"}:
        start, end = parse_range(args.range, tz, start=args.start, end=args.end, now=now)
        method = {
            "sleep-log": client.sleep_log,
            "feed-log": client.feed_log,
            "diaper-log": client.diaper_log,
            "pump-log": client.pump_log,
            "activity-log": client.activity_log,
            "health-log": client.health_log,
        }[cmd]
        return await method(start, end)

    if cmd == "sleep":
        return await client.sleep_timer(args.action)
    if cmd == "nursing":
        return await client.nursing_timer(args.action, side=args.side)

    if cmd == "log-sleep":
        return await client.log_sleep(
            parse_instant(args.start, tz, now), parse_instant(args.end, tz, now), args.notes
        )
    if cmd == "log-nursing":
        return await client.log_nursing(
            parse_instant(args.start, tz, now),
            parse_instant(args.end, tz, now),
            args.side,
            minutes_to_seconds(args.left_min),
            minutes_to_seconds(args.right_min),
        )
    if cmd == "log-bottle":
        return await client.log_bottle(
            parse_instant(args.at, tz, now), args.amount, args.bottle_type, args.units
        )
    if cmd == "log-pump":
        return await client.log_pump(
            parse_instant(args.at, tz, now),
            args.total,
            args.left,
            args.right,
            minutes_to_seconds(args.minutes),
            args.units,
            args.notes,
        )
    if cmd == "log-solids":
        foods = [name for name in (f.strip() for f in args.foods.split(",")) if name]
        return await client.log_solids(parse_instant(args.at, tz, now), foods, args.reaction, args.notes)
    if cmd == "log-diaper":
        return await client.log_diaper(
            parse_instant(args.at, tz, now),
            args.mode,
            args.pee,
            args.poo,
            args.color,
            args.consistency,
            args.rash,
            args.notes,
        )
    if cmd == "log-potty":
        return await client.log_potty(
            parse_instant(args.at, tz, now),
            args.mode,
            args.how,
            args.pee,
            args.poo,
            args.color,
            args.consistency,
            args.notes,
        )
    if cmd == "log-growth":
        return await client.log_growth(
            parse_instant(args.at, tz, now), args.weight, args.height, args.head, args.units
        )
    if cmd == "log-activity":
        return await client.log_activity(
            args.mode, parse_instant(args.start, tz, now), minutes_to_seconds(args.minutes), args.notes
        )

    raise ValueError(f"unhandled command {cmd!r}")


async def _run(args: argparse.Namespace) -> dict:
    tz = resolve_timezone(args.timezone)
    async with HuckleberryClient(tz, args.child) as client:
        if args.command not in _DISCOVERY_COMMANDS:
            client.ensure_child()
        result = await _dispatch(client, args)
        return {"ok": True, "command": args.command, "child": client.child(), "result": result}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    indent = 2 if args.pretty else None
    try:
        payload = asyncio.run(_run(args))
        exit_code = 0
    except Exception as exc:  # single agent-facing JSON boundary
        payload = {
            "ok": False,
            "command": args.command,
            "error": str(exc),
            "error_type": type(exc).__name__,
        }
        exit_code = 1
    print(json.dumps(payload, indent=indent, default=str))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
