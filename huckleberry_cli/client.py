"""Async wrapper around py-huckleberry-api: auth, child resolution, actions, queries."""

from __future__ import annotations

import asyncio
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import aiohttp
from huckleberry_api import HuckleberryAPI
from huckleberry_api.firebase_types import FirebaseSleepDetails
from huckleberry_api.models import SolidsFoodReference

from . import render, summarize

ENV_EMAIL = "HUCKLEBERRY_EMAIL"
ENV_PASSWORD = "HUCKLEBERRY_PASSWORD"
ENV_TIMEZONE = "HUCKLEBERRY_TIMEZONE"
ENV_CHILD = "HUCKLEBERRY_CHILD"

_LISTENER_TIMEOUT_SECONDS = 20.0


class ConfigError(Exception):
    """Raised for missing/invalid configuration the user must fix (credentials, tz, child)."""


def resolve_timezone(explicit: str | None) -> ZoneInfo:
    """Resolve the IANA timezone from flag, env, or the OS, else raise a clear error."""
    name = explicit or os.environ.get(ENV_TIMEZONE)
    if not name:
        name = _detect_system_timezone()
    if not name:
        raise ConfigError(
            f"timezone is required; set {ENV_TIMEZONE} (e.g. America/Los_Angeles) or pass --timezone"
        )
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError as exc:
        raise ConfigError(f"unknown timezone {name!r}: {exc}") from exc


def _detect_system_timezone() -> str | None:
    localtime = Path("/etc/localtime")
    if not localtime.is_symlink():
        return None
    target = str(localtime.resolve())
    marker = "zoneinfo/"
    index = target.rfind(marker)
    return target[index + len(marker) :] if index != -1 else None


def _require_credentials() -> tuple[str, str]:
    email = os.environ.get(ENV_EMAIL)
    password = os.environ.get(ENV_PASSWORD)
    if not email or not password:
        raise ConfigError(
            f"missing credentials; set {ENV_EMAIL} and {ENV_PASSWORD} in the environment"
        )
    return email, password


class HuckleberryClient:
    """Authenticated session bound to a single child. Use as an async context manager."""

    def __init__(self, tz: ZoneInfo, child_selector: str | None) -> None:
        self.tz = tz
        self._child_selector = child_selector or os.environ.get(ENV_CHILD)
        self._session: aiohttp.ClientSession | None = None
        self._api: HuckleberryAPI | None = None
        self._user = None
        self.child_uid: str | None = None
        self.child_name: str | None = None
        self._child_error: str | None = None

    async def __aenter__(self) -> "HuckleberryClient":
        email, password = _require_credentials()
        self._session = aiohttp.ClientSession()
        self._api = HuckleberryAPI(
            email=email, password=password, timezone=str(self.tz), websession=self._session
        )
        await self._api.authenticate()
        await self._resolve_child()
        return self

    async def __aexit__(self, *_exc) -> None:
        if self._api is not None:
            await self._api.stop_all_listeners()
        if self._session is not None:
            await self._session.close()

    @property
    def api(self) -> HuckleberryAPI:
        assert self._api is not None
        return self._api

    def child(self) -> dict:
        return {"cid": self.child_uid, "name": self.child_name}

    def now(self) -> datetime:
        return datetime.now(self.tz)

    # -- child resolution ------------------------------------------------------

    async def _resolve_child(self) -> None:
        user = await self.api.get_user()
        if user is None or not user.childList:
            raise ConfigError("no children found on this Huckleberry account")
        self._user = user
        refs = user.childList

        if self._child_selector:
            selector = self._child_selector.strip().lower()
            for ref in refs:
                if ref.cid == self._child_selector or (ref.nickname or "").strip().lower() == selector:
                    self.child_uid = ref.cid
                    self.child_name = ref.nickname or await self._child_display_name(ref.cid)
                    return
            available = ", ".join(f"{r.nickname or '?'} ({r.cid})" for r in refs)
            raise ConfigError(f"no child matches {self._child_selector!r}; available: {available}")

        if len(refs) == 1:
            self.child_uid = refs[0].cid
            self.child_name = refs[0].nickname or await self._child_display_name(refs[0].cid)
            return

        # Ambiguous with no selector: defer the error so discovery commands still work.
        available = ", ".join(f"{r.nickname or '?'} ({r.cid})" for r in refs)
        self._child_error = f"multiple children; choose one with --child or {ENV_CHILD}: {available}"

    def ensure_child(self) -> None:
        """Raise if no single child is resolved (called before child-scoped commands)."""
        if self.child_uid is None:
            raise ConfigError(self._child_error or "no child resolved")

    async def _child_display_name(self, cid: str) -> str | None:
        doc = await self.api.get_child(cid)
        return doc.childsName if doc is not None else None

    async def list_children(self) -> list[dict]:
        user = self._user or await self.api.get_user()
        result = []
        for ref in user.childList:
            doc = await self.api.get_child(ref.cid)
            result.append(
                {
                    "cid": ref.cid,
                    "nickname": ref.nickname,
                    "name": doc.childsName if doc is not None else None,
                    "birthdate": doc.birthdate if doc is not None else None,
                }
            )
        return result

    async def whoami(self) -> dict:
        user = self._user or await self.api.get_user()
        return {
            "email": user.email,
            "firstname": user.firstname,
            "lastname": user.lastname,
            "children": [{"cid": r.cid, "nickname": r.nickname} for r in user.childList],
        }

    # -- live timer status -----------------------------------------------------

    async def status(self) -> dict:
        """Read current live sleep + feed timer state via one-shot Firestore snapshots."""
        loop = asyncio.get_running_loop()
        captured: dict[str, object] = {}
        sleep_ready = asyncio.Event()
        feed_ready = asyncio.Event()

        def on_sleep(data) -> None:
            captured["sleep"] = data
            loop.call_soon_threadsafe(sleep_ready.set)

        def on_feed(data) -> None:
            captured["feed"] = data
            loop.call_soon_threadsafe(feed_ready.set)

        await self.api.setup_sleep_listener(self.child_uid, on_sleep)
        await self.api.setup_feed_listener(self.child_uid, on_feed)
        try:
            async with asyncio.timeout(_LISTENER_TIMEOUT_SECONDS):
                await asyncio.gather(sleep_ready.wait(), feed_ready.wait())
        except TimeoutError:
            pass
        finally:
            await self.api.stop_all_listeners()

        return {
            "sleep": _render_sleep_timer(captured.get("sleep")),
            "nursing": _render_feed_timer(captured.get("feed")),
        }

    # -- live timer controls ---------------------------------------------------

    async def sleep_timer(self, action: str) -> dict:
        await getattr(self.api, f"{action}_sleep")(self.child_uid)
        return {"timer": "sleep", "action": action}

    async def nursing_timer(self, action: str, side: str | None = None) -> dict:
        if action == "start":
            await self.api.start_nursing(self.child_uid, side=side or "left")
        elif action == "resume":
            await self.api.resume_nursing(self.child_uid, side=side)
        elif action == "switch":
            await self.api.switch_nursing_side(self.child_uid)
        else:
            await getattr(self.api, f"{action}_nursing")(self.child_uid)
        return {"timer": "nursing", "action": action, "side": side}

    # -- explicit-time logging -------------------------------------------------

    async def log_sleep(self, start: datetime, end: datetime, notes: str | None) -> dict:
        details = FirebaseSleepDetails(notes=notes) if notes else None
        await self.api.log_sleep(self.child_uid, start_time=start, end_time=end, details=details)
        return {"logged": "sleep", "start": start.isoformat(), "end": end.isoformat()}

    async def log_nursing(
        self, start: datetime, end: datetime, side: str, left_seconds: float | None, right_seconds: float | None
    ) -> dict:
        await self.api.log_nursing(
            self.child_uid,
            start_time=start,
            end_time=end,
            side=side,
            left_duration=left_seconds,
            right_duration=right_seconds,
        )
        return {"logged": "nursing", "start": start.isoformat(), "end": end.isoformat(), "side": side}

    async def log_bottle(self, at: datetime, amount: float, bottle_type: str, units: str) -> dict:
        await self.api.log_bottle(
            self.child_uid, start_time=at, amount=amount, bottle_type=bottle_type, units=units
        )
        return {"logged": "bottle", "at": at.isoformat(), "amount": amount, "units": units, "type": bottle_type}

    async def log_pump(
        self,
        at: datetime,
        total: float | None,
        left: float | None,
        right: float | None,
        duration_seconds: float | None,
        units: str,
        notes: str | None,
    ) -> dict:
        await self.api.log_pump(
            self.child_uid,
            start_time=at,
            total_amount=total,
            left_amount=left,
            right_amount=right,
            duration=duration_seconds,
            units=units,
            notes=notes,
        )
        return {"logged": "pump", "at": at.isoformat(), "total": total, "left": left, "right": right, "units": units}

    async def log_diaper(
        self,
        at: datetime,
        mode: str,
        pee_amount: str | None,
        poo_amount: str | None,
        color: str | None,
        consistency: str | None,
        rash: bool,
        notes: str | None,
    ) -> dict:
        await self.api.log_diaper(
            self.child_uid,
            start_time=at,
            mode=mode,
            pee_amount=pee_amount,
            poo_amount=poo_amount,
            color=color,
            consistency=consistency,
            diaper_rash=rash,
            notes=notes,
        )
        return {"logged": "diaper", "at": at.isoformat(), "mode": mode}

    async def log_potty(
        self,
        at: datetime,
        mode: str,
        how_it_happened: str,
        pee_amount: str | None,
        poo_amount: str | None,
        color: str | None,
        consistency: str | None,
        notes: str | None,
    ) -> dict:
        await self.api.log_potty(
            self.child_uid,
            start_time=at,
            mode=mode,
            how_it_happened=how_it_happened,
            pee_amount=pee_amount,
            poo_amount=poo_amount,
            color=color,
            consistency=consistency,
            notes=notes,
        )
        return {"logged": "potty", "at": at.isoformat(), "mode": mode, "how": how_it_happened}

    async def log_growth(
        self, at: datetime, weight: float | None, height: float | None, head: float | None, units: str
    ) -> dict:
        if weight is None and height is None and head is None:
            raise ConfigError("log-growth needs at least one of --weight, --height, --head")
        await self.api.log_growth(
            self.child_uid, start_time=at, weight=weight, height=height, head=head, units=units
        )
        return {"logged": "growth", "at": at.isoformat(), "weight": weight, "height": height, "head": head, "units": units}

    async def log_activity(self, mode: str, start: datetime, duration_seconds: float | None, notes: str | None) -> dict:
        await self.api.log_activity(
            self.child_uid, mode=mode, start_time=start, duration=duration_seconds, notes=notes
        )
        return {"logged": "activity", "mode": mode, "start": start.isoformat()}

    async def log_solids(
        self, at: datetime, food_names: list[str], reaction: str | None, notes: str | None
    ) -> dict:
        references = await self._resolve_foods(food_names)
        await self.api.log_solids(
            self.child_uid, start_time=at, foods=references, reaction=reaction, notes=notes or ""
        )
        return {
            "logged": "solids",
            "at": at.isoformat(),
            "foods": [{"name": r.name, "source": r.source} for r in references],
            "reaction": reaction,
        }

    async def _resolve_foods(self, names: list[str]) -> list[SolidsFoodReference]:
        curated = {f.name.strip().lower(): f for f in await self.api.list_solids_curated_foods()}
        custom = {f.name.strip().lower(): f for f in await self.api.list_solids_custom_foods(self.child_uid)}
        references: list[SolidsFoodReference] = []
        for raw in names:
            key = raw.strip().lower()
            if key in custom:
                food = custom[key]
                references.append(SolidsFoodReference(id=food.id, source="custom", name=food.name, amount=""))
            elif key in curated:
                food = curated[key]
                references.append(SolidsFoodReference(id=food.id, source="curated", name=food.name, amount=""))
            else:
                created = await self.api.create_solids_custom_food(self.child_uid, name=raw.strip())
                references.append(
                    SolidsFoodReference(id=created.id, source="custom", name=created.name, amount="")
                )
        return references

    async def foods_curated(self) -> list[dict]:
        foods = await self.api.list_solids_curated_foods()
        return [{"id": f.id, "name": f.name, "allergen": f.is_common_allergen} for f in foods]

    async def foods_custom(self, include_archived: bool) -> list[dict]:
        foods = await self.api.list_solids_custom_foods(self.child_uid, include_archived=include_archived)
        return [{"id": f.id, "name": f.name, "archived": f.archived} for f in foods]

    async def add_food(self, name: str, image: str) -> dict:
        created = await self.api.create_solids_custom_food(self.child_uid, name=name, image=image)
        return {"created": {"id": created.id, "name": created.name}}

    # -- queries ---------------------------------------------------------------

    async def summary(self, start: datetime, end: datetime) -> dict:
        sleep = await self.api.list_sleep_intervals(self.child_uid, start, end)
        feeds = await self.api.list_feed_intervals(self.child_uid, start, end)
        diapers = await self.api.list_diaper_intervals(self.child_uid, start, end)
        pump = await self.api.list_pump_intervals(self.child_uid, start, end)
        activities = await self.api.list_activity_intervals(self.child_uid, start, end)
        health = await self.api.list_health_entries(self.child_uid, start, end)
        latest = await self.api.get_latest_growth(self.child_uid)
        return summarize.build_summary(
            start=start,
            end=end,
            tz=self.tz,
            sleep=sleep,
            feeds=feeds,
            diapers=diapers,
            pump=pump,
            activities=activities,
            health=health,
            latest_growth=latest,
        )

    async def sleep_log(self, start: datetime, end: datetime) -> list[dict]:
        items = await self.api.list_sleep_intervals(self.child_uid, start, end)
        return [render.sleep_event(i, self.tz) for i in items]

    async def feed_log(self, start: datetime, end: datetime) -> list[dict]:
        items = await self.api.list_feed_intervals(self.child_uid, start, end)
        return [render.feed_event(i, self.tz) for i in items]

    async def diaper_log(self, start: datetime, end: datetime) -> list[dict]:
        items = await self.api.list_diaper_intervals(self.child_uid, start, end)
        return [render.diaper_event(i, self.tz) for i in items]

    async def pump_log(self, start: datetime, end: datetime) -> list[dict]:
        items = await self.api.list_pump_intervals(self.child_uid, start, end)
        return [render.pump_event(i, self.tz) for i in items]

    async def activity_log(self, start: datetime, end: datetime) -> list[dict]:
        items = await self.api.list_activity_intervals(self.child_uid, start, end)
        return [render.activity_event(i, self.tz) for i in items]

    async def health_log(self, start: datetime, end: datetime) -> list[dict]:
        items = await self.api.list_health_entries(self.child_uid, start, end)
        return [render.health_event(i, self.tz) for i in items]

    async def growth_latest(self) -> dict | None:
        latest = await self.api.get_latest_growth(self.child_uid)
        return render.growth_event(latest, self.tz) if latest is not None else None


def _render_sleep_timer(data) -> dict:
    if data is None or data.timer is None:
        return {"active": False, "known": data is not None}
    timer = data.timer
    return {
        "known": True,
        "active": timer.active,
        "paused": timer.paused,
        "started_epoch": timer.timerStartTime,
    }


def _render_feed_timer(data) -> dict:
    if data is None or data.timer is None:
        return {"active": False, "known": data is not None}
    timer = data.timer
    return {
        "known": True,
        "active": timer.active,
        "paused": timer.paused,
        "active_side": timer.activeSide,
        "left_seconds": timer.leftDuration,
        "right_seconds": timer.rightDuration,
    }
