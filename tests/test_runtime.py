"""Actual HA action schema and durable ACK semantics without a broker."""
import asyncio
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

try:
    import homeassistant
except ImportError:
    Registry = None
else:
    from homeassistant.core import SupportsResponse
    from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
    from custom_components.chooks.runtime import Registry, SCAN_SCHEMA
    from custom_components.chooks.sensor import ChooksSensor, FIELDS
from custom_components.chooks import backup

TAG = "999_000000000001"


@unittest.skipIf(Registry is None, "Install Home Assistant to run integration API tests")
class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.hass = SimpleNamespace(config=SimpleNamespace(path=lambda *parts: str(Path(self.temp.name).joinpath(*parts)), time_zone="Australia/Melbourne"), data={})
        self.hass.async_add_executor_job = asyncio.to_thread
        self.hass.bus = SimpleNamespace(async_fire=Mock())
        self.hass.services = SimpleNamespace(async_register=Mock(), async_remove=Mock())
        self.registry = Registry(self.hass)
        self.hass.data["chooks"] = self.registry
        timer = patch("custom_components.chooks.runtime.async_track_time_interval", return_value=lambda: None)
        timer.start()
        self.addCleanup(timer.stop)
        await self.registry.start()
        self.registry.register_action()
        self.addCleanup(self.registry.close)
        self.now = int(time.time())

    def call(self, sequence=1, **overrides):
        data = {"event_id": f"r_nonce_{sequence}", "tag": TAG, "reader": "r", "bay": "bay_1", "timestamp": str(self.now)}
        data.update(overrides)
        return SimpleNamespace(data=SCAN_SCHEMA(data))

    def count(self):
        with closing(sqlite3.connect(self.registry.store.path)) as db:
            return db.execute("SELECT COUNT(*) FROM sightings").fetchone()[0]

    async def test_commit_before_ack_retry_and_alias(self):
        self.hass.services.async_register.assert_called_once_with(
            "chooks", "record_visit", self.registry.record_visit,
            schema=SCAN_SCHEMA, supports_response=SupportsResponse.ONLY
        )
        self.assertEqual(await self.registry.record_visit(self.call(tag="rfid:" + TAG)), {"event_id": "r_nonce_1"})
        self.assertEqual(self.count(), 1)
        self.assertEqual(await self.registry.record_visit(self.call()), {"event_id": "r_nonce_1"})
        self.assertEqual(self.count(), 1)
        await self.registry.edit(TAG, "Hen Solo", "18", "2024-02-29")
        self.assertEqual(self.registry.hens[TAG]["name"], "Hen Solo")
        self.assertEqual(self.registry.hens[TAG]["printed_tag"], "18")
        self.assertEqual(self.registry.hens[TAG]["birthday"], "2024-02-29")
        await self.registry.retire(TAG)
        self.assertEqual(self.registry.hens, {})
        self.assertEqual(await self.registry.record_visit(self.call()), {"event_id": "r_nonce_1"})
        self.assertEqual(self.count(), 1)

    async def test_backup_freezes_database_and_ack(self):
        await backup.async_pre_backup(self.hass)
        task = asyncio.create_task(self.registry.record_visit(self.call()))
        await asyncio.sleep(0.05)
        self.assertFalse(task.done())
        self.assertEqual(self.count(), 0)
        await backup.async_post_backup(self.hass)
        self.assertEqual(await asyncio.wait_for(task, 2), {"event_id": "r_nonce_1"})
        self.assertEqual(self.count(), 1)

    async def test_failed_durable_write_is_not_acknowledged(self):
        with patch.object(self.registry.store, "record", side_effect=sqlite3.OperationalError("test failure")):
            with self.assertLogs("custom_components.chooks.runtime", level="ERROR"), self.assertRaises(HomeAssistantError):
                await self.registry.record_visit(self.call())
        self.assertEqual(self.count(), 0)
        self.assertEqual(await self.registry.record_visit(self.call()), {"event_id": "r_nonce_1"})
        self.assertEqual(self.count(), 1)

    async def test_invalid_scan_and_closed_registry(self):
        with self.assertRaises(ServiceValidationError):
            await self.registry.record_visit(self.call(tag="invalid"))
        self.assertEqual(self.count(), 0)
        self.registry.close()
        self.hass.services.async_remove.assert_called_once_with("chooks", "record_visit")
        with self.assertRaises(HomeAssistantError):
            await self.registry.record_visit(self.call())

    async def test_diagnostic_and_recorded_emulation_share_durable_ack(self):
        diagnostic_id="r_emulated_"+"1"*32
        recorded_id="r_emulated_"+"2"*32
        diagnostic=self.call(event_id=diagnostic_id, source="diagnostic")
        self.assertEqual(await self.registry.record_visit(diagnostic), {"event_id":diagnostic_id})
        self.assertEqual(await self.registry.record_visit(diagnostic), {"event_id":diagnostic_id})
        self.assertEqual(self.count(),0)
        self.assertEqual(self.registry.hens,{})
        self.assertEqual(self.registry.store.emulation_status(diagnostic_id),"diagnostic acknowledged")
        recorded=self.call(event_id=recorded_id, source="emulated")
        self.assertEqual(await self.registry.record_visit(recorded), {"event_id":recorded_id})
        self.assertEqual(await self.registry.record_visit(recorded), {"event_id":recorded_id})
        self.assertEqual(self.count(),1)
        self.assertEqual(self.registry.hens[TAG]["scans"],1)
        self.assertEqual(self.registry.store.emulation_status(recorded_id),"emulated visit recorded")
        self.assertEqual(self.registry.store.history(TAG,0)["visits"][0]["source"],"emulated")

    async def test_native_sensor_fields(self):
        await self.registry.record_visit(self.call())
        row = self.registry.hens[TAG]
        for field, (label, extra) in FIELDS.items():
            sensor = ChooksSensor(TAG, field, label, row[field], extra)
            self.assertEqual(sensor.unique_id, f"chooks_{TAG}_{field}")
            self.assertEqual(sensor.name, label)
            self.assertIsNotNone(sensor.native_value)
