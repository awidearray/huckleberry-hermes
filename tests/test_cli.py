"""CLI dispatch: argument parsing + time conversion route to the right client method.

Uses a recording fake client so these run fully offline (no network/credentials).
"""

import asyncio
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from huckleberry_cli import cli

TZ = ZoneInfo("America/Los_Angeles")
NOW = datetime(2026, 6, 30, 14, 30, 0, tzinfo=TZ)


class FakeClient:
    """Records every coroutine call made by `_dispatch`."""

    def __init__(self):
        self.tz = TZ
        self.calls = []

    def now(self):
        return NOW

    def __getattr__(self, name):
        async def recorder(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            return {"called": name, "args": list(args), "kwargs": kwargs}

        return recorder


def dispatch(argv):
    args = cli.build_parser().parse_args(argv)
    fake = FakeClient()
    result = asyncio.run(cli._dispatch(fake, args))
    return fake, result


def test_log_bottle_parses_relative_time():
    fake, _ = dispatch(["log-bottle", "--amount", "120", "--at", "30m ago"])
    name, args, _ = fake.calls[0]
    assert name == "log_bottle"
    assert args[0] == NOW - timedelta(minutes=30)
    assert args[1] == 120.0
    assert args[2] == "Formula"
    assert args[3] == "ml"


def test_log_bottle_oz_and_type():
    fake, _ = dispatch(["log-bottle", "--amount", "4", "--units", "oz", "--type", "Breast Milk"])
    _, args, _ = fake.calls[0]
    assert args[1] == 4.0 and args[2] == "Breast Milk" and args[3] == "oz"


def test_log_sleep_explicit_times():
    fake, _ = dispatch(["log-sleep", "--start", "13:00", "--end", "15:00"])
    name, args, _ = fake.calls[0]
    assert name == "log_sleep"
    assert args[0] == datetime(2026, 6, 30, 13, 0, tzinfo=TZ)
    assert args[1] == datetime(2026, 6, 30, 15, 0, tzinfo=TZ)


def test_log_nursing_minutes_to_seconds():
    fake, _ = dispatch(["log-nursing", "--start", "13:00", "--end", "14:00", "--left-min", "10", "--right-min", "5"])
    name, args, _ = fake.calls[0]
    assert name == "log_nursing"
    assert args[2] == "left"          # default side
    assert args[3] == 600.0           # left seconds
    assert args[4] == 300.0           # right seconds


def test_log_pump_minutes():
    fake, _ = dispatch(["log-pump", "--total", "100", "--minutes", "15"])
    name, args, _ = fake.calls[0]
    assert name == "log_pump"
    # signature: (at, total, left, right, duration_seconds, units, notes)
    assert args[1] == 100.0
    assert args[4] == 900.0


def test_log_activity_minutes():
    fake, _ = dispatch(["log-activity", "--mode", "tummyTime", "--minutes", "30"])
    name, args, _ = fake.calls[0]
    assert name == "log_activity"
    assert args[0] == "tummyTime"
    assert args[2] == 1800.0


def test_log_solids_splits_and_trims():
    fake, _ = dispatch(["log-solids", "--foods", "banana, rice ,oats,"])
    name, args, _ = fake.calls[0]
    assert name == "log_solids"
    assert args[1] == ["banana", "rice", "oats"]


def test_summary_today_range():
    fake, _ = dispatch(["summary", "--range", "today"])
    name, args, _ = fake.calls[0]
    assert name == "summary"
    assert args[0] == datetime(2026, 6, 30, 0, 0, tzinfo=TZ)
    assert args[1] == NOW


def test_sleep_log_custom_range():
    fake, _ = dispatch(["sleep-log", "--start", "3h ago", "--end", "1h ago"])
    name, args, _ = fake.calls[0]
    assert name == "sleep_log"
    assert args[0] == NOW - timedelta(hours=3)
    assert args[1] == NOW - timedelta(hours=1)


def test_sleep_timer_action():
    fake, _ = dispatch(["sleep", "start"])
    assert fake.calls[0][0] == "sleep_timer"
    assert fake.calls[0][1] == ("start",)


def test_nursing_timer_side():
    fake, _ = dispatch(["nursing", "start", "--side", "right"])
    name, args, kwargs = fake.calls[0]
    assert name == "nursing_timer"
    assert args == ("start",)
    assert kwargs == {"side": "right"}


def test_diaper_flags():
    fake, _ = dispatch(["log-diaper", "--mode", "both", "--pee", "medium", "--poo", "big", "--rash"])
    name, args, _ = fake.calls[0]
    assert name == "log_diaper"
    # signature: (at, mode, pee, poo, color, consistency, rash, notes)
    assert args[1] == "both" and args[2] == "medium" and args[3] == "big" and args[6] is True


def test_discovery_routes():
    assert dispatch(["children"])[0].calls[0][0] == "list_children"
    assert dispatch(["whoami"])[0].calls[0][0] == "whoami"
    assert dispatch(["status"])[0].calls[0][0] == "status"


def test_main_missing_credentials_json(monkeypatch, capsys):
    for var in ("HUCKLEBERRY_EMAIL", "HUCKLEBERRY_PASSWORD", "HUCKLEBERRY_CHILD"):
        monkeypatch.delenv(var, raising=False)
    code = cli.main(["--timezone", "UTC", "summary"])
    assert code == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["error_type"] == "ConfigError"
    assert "credentials" in payload["error"]
