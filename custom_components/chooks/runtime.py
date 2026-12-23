"""Native HA actions and SQLite-backed attendance."""
import asyncio
from datetime import timedelta
import logging
import time

import voluptuous as vol
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.event import async_track_time_interval

from .store import Scan, Store, UNSET

_LOGGER = logging.getLogger(__name__)
EVENT = "chooks_registry_updated"
DOMAIN = "chooks"
ACTION = "record_visit"
SCAN_SCHEMA = vol.Schema({
    vol.Required("event_id"): str,
    vol.Required("tag"): vol.All(str, lambda tag: tag.removeprefix("rfid:")),
    vol.Required("reader"): str,
    vol.Required("bay"): str,
    vol.Optional("source", default="physical"): vol.In(("physical", "diagnostic", "emulated")),
    vol.Required("timestamp"): vol.Any(int, vol.All(str, vol.Match(r"^[0-9]+$"), vol.Coerce(int))),
})


class Registry:
    def __init__(self, hass):
        self.hass = hass
        self.store = Store(hass.config.path("chooks", "chooks.db"), hass.config.time_zone)
        self.lock = asyncio.Lock()
        self.backup_locked = False
        self.unsubs = []
        self.hens = {}
        self.closed = False

    async def db(self, method, *args):
        return await self.hass.async_add_executor_job(method, *args)

    async def start(self):
        await self.db(self.store.initialize)
        await self.refresh()
        self.unsubs.append(async_track_time_interval(self.hass, self.refresh, timedelta(minutes=1)))

    def register_action(self):
        self.hass.services.async_register(
            DOMAIN, ACTION, self.record_visit, schema=SCAN_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )
        self.unsubs.append(lambda: self.hass.services.async_remove(DOMAIN, ACTION))

    def close(self):
        self.closed = True
        for unsub in self.unsubs:
            unsub()
        self.unsubs.clear()

    async def project(self):
        rows = await self.db(self.store.snapshot, int(time.time()))
        self.hens = {row["tag"]: row for row in rows}
        self.hass.bus.async_fire(EVENT)

    async def refresh(self, _now=None):
        async with self.lock:
            if not self.closed:
                await self.project()

    async def record_visit(self, call):
        try:
            scan = Scan.parse(call.data, call.data["reader"], int(time.time()))
        except (KeyError, ValueError, TypeError) as exc:
            raise ServiceValidationError(str(exc)) from exc
        async with self.lock:
            if self.closed:
                raise HomeAssistantError("Chooks unavailable; retry")
            try:
                inserted = await self.db(self.store.record, scan)
            except Exception as exc:
                _LOGGER.exception("Could not persist scan %s; reader must retry", scan.event_id)
                raise HomeAssistantError("Scan not committed; retry") from exc
            if inserted:
                try:
                    await self.project()
                except Exception:
                    _LOGGER.exception("Scan committed; projection will refresh")
            # A replay, including a deleted-era event, is also acknowledged.
            return {"event_id": scan.event_id}

    async def edit(self, tag, name, printed_tag=None, birthday=UNSET):
        async with self.lock:
            if self.closed:
                return False
            if printed_tag is None:
                changed = await self.db(self.store.rename, tag, name)
            else:
                changed = await self.db(self.store.edit, tag, name, printed_tag, birthday)
            if changed:
                await self.project()
            return changed

    async def retire(self, tag):
        async with self.lock:
            if self.closed:
                return False
            changed = await self.db(self.store.retire, tag, int(time.time()))
            if changed:
                await self.project()
            return changed

    async def delete(self, chicken_id):
        async with self.lock:
            if self.closed:
                return False
            changed = await self.db(self.store.delete, chicken_id, int(time.time()))
            if changed:
                await self.project()
            return changed

    async def pause_for_backup(self):
        if not self.backup_locked:
            await self.lock.acquire()
            self.backup_locked = True

    def resume_after_backup(self):
        if self.backup_locked:
            self.backup_locked = False
            self.lock.release()
