"""MQTT ingestion and projection. ACK only after a committed SQLite transaction."""
import asyncio
from datetime import timedelta
import json
import logging
import time

from homeassistant.components import mqtt
from homeassistant.helpers.event import async_track_time_interval

from .discovery import config_messages, removal_messages, state_messages
from .store import Scan, Store, TAG

_LOGGER = logging.getLogger(__name__)
EVENT = "chooks_registry_updated"


class Registry:
    def __init__(self, hass):
        self.hass = hass
        self.store = Store(hass.config.path("chooks", "chooks.db"), hass.config.time_zone)
        self.lock = asyncio.Lock()
        self.backup_locked = False
        self.unsubs = []
        self.cache = {}
        self.removed = set()
        self.hens = {}
        self.closed = False

    async def db(self, method, *args):
        return await self.hass.async_add_executor_job(method, *args)

    async def start(self):
        await self.db(self.store.initialize)
        for topic, callback in (("chooks/readers/+/scan", self.on_scan),
                                ("chooks/command/+/+", self.on_command),
                                ("homeassistant/status", self.on_birth)):
            self.unsubs.append(await mqtt.async_subscribe(self.hass, topic, callback, qos=1))
        self.unsubs.append(mqtt.async_subscribe_connection_status(self.hass, self.on_connection))
        self.unsubs.append(async_track_time_interval(self.hass, self.refresh, timedelta(minutes=1)))
        await self.refresh(force=True)

    def close(self):
        self.closed = True
        for unsub in self.unsubs:
            unsub()
        self.unsubs.clear()

    def notify(self):
        self.hass.bus.async_fire(EVENT)

    async def publish(self, topic, payload, retain=True, force=False):
        if retain and not force and self.cache.get(topic) == payload:
            return
        if not mqtt.is_connected(self.hass):
            raise ConnectionError("MQTT disconnected")
        await mqtt.async_publish(self.hass, topic, payload, qos=1, retain=retain)
        if retain:
            if payload:
                self.cache[topic] = payload
            else:
                self.cache.pop(topic, None)

    async def project(self, tag=None, force=False):
        rows = await self.db(self.store.snapshot, int(time.time()), tag)
        if tag is None:
            self.hens.clear()
        for hen in rows:
            self.hens[hen["tag"]] = hen
            for topic, payload in (*config_messages(hen), *state_messages(hen)):
                await self.publish(topic, payload, force=force)
        await self.project_totals(force=force)
        return rows

    async def project_totals(self, force=False):
        from .discovery import total_messages
        for topic, payload in total_messages(self.hens.values()):
            await self.publish(topic, payload, force=force)

    async def remove_projection(self, tag):
        for topic, payload in removal_messages(tag):
            await self.publish(topic, payload, force=True)
        self.removed.add(tag)
        self.hens.pop(tag, None)

    async def refresh(self, _now=None, *, force=False):
        async with self.lock:
            if self.closed:
                return
            try:
                for tag in await self.db(self.store.inactive_tags):
                    if force or tag not in self.removed:
                        await self.remove_projection(tag)
                await self.project(force=force)
            except Exception:
                self.cache.clear()
                _LOGGER.exception("Could not refresh Chooks MQTT entities; will retry")
            self.notify()

    async def on_connection(self, connected):
        if connected:
            await self.refresh(force=True)

    async def on_birth(self, message):
        if message.payload == "online":
            await self.refresh(force=True)

    async def on_scan(self, message):
        if message.retain:
            _LOGGER.warning("Ignored retained RFID scan")
            return
        try:
            if len(message.payload) > 1024:
                raise ValueError("Oversized scan")
            reader = message.topic.split("/")[2]
            scan = Scan.parse(json.loads(message.payload), reader, int(time.time()))
        except (ValueError, IndexError, TypeError):
            _LOGGER.warning("Invalid scan on %s", message.topic)
            return
        async with self.lock:
            if self.closed:
                return
            try:
                inserted = await self.db(self.store.record, scan)
            except Exception:
                _LOGGER.exception("Could not persist scan %s; reader must retry", scan.event_id)
                return
            if inserted:
                self.notify()
            try:
                # Even duplicates need ACK: the reader might have missed the previous one.
                await self.publish(f"chooks/readers/{scan.reader}/ack", scan.event_id, retain=False)
                if inserted:
                    self.removed.discard(scan.tag)
                    await self.project(scan.tag)
            except Exception:
                self.cache.clear()
                _LOGGER.exception("Scan committed; MQTT projection/ACK failed")

    async def edit(self, tag, name, printed_tag=None):
        async with self.lock:
            if self.closed:
                return False
            if printed_tag is None:
                changed = await self.db(self.store.rename, tag, name)
            else:
                changed = await self.db(self.store.edit, tag, name, printed_tag)
            if changed:
                self.notify()
                try:
                    await self.project(tag)
                except Exception:
                    self.cache.clear()
                    _LOGGER.exception("Edit committed; MQTT projection will retry")
            return changed

    async def delete(self, tag):
        async with self.lock:
            if self.closed:
                return False
            changed = await self.db(self.store.delete, tag, int(time.time()))
            if changed:
                self.notify()
                try:
                    await self.remove_projection(tag)
                    await self.project_totals()
                except Exception:
                    self.cache.clear()
                    _LOGGER.exception("Delete committed; MQTT projection will retry")
            return changed

    async def on_command(self, message):
        if message.retain:
            _LOGGER.warning("Ignored retained chicken command")
            return
        _, _, tag, action = message.topic.split("/")
        if not TAG.fullmatch(tag):
            return
        try:
            if action == "rename" and len(message.payload) <= 64:
                await self.edit(tag, message.payload)
            elif action == "delete" and message.payload == "DELETE":
                await self.delete(tag)
        except Exception:
            _LOGGER.exception("Chooks command failed for %s", tag)

    async def pause_for_backup(self):
        # Executor operations are complete before acquiring; all connections are closed.
        if not self.backup_locked:
            await self.lock.acquire()
            self.backup_locked = True

    def resume_after_backup(self):
        if self.backup_locked:
            self.backup_locked = False
            self.lock.release()
