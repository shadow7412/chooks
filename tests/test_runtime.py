"""Exercise integration code against real HA import/schema APIs, mocked MQTT transport."""
import asyncio
import json
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

try:
    import homeassistant
except ImportError:
    Registry = None
else:
    from homeassistant.components.mqtt import button, sensor, text
    from custom_components.chooks.runtime import Registry
from custom_components.chooks.discovery import config_messages, total_messages
from custom_components.chooks import backup

TAG = "999_000000000001"


@unittest.skipIf(Registry is None, "Install Home Assistant and paho-mqtt to run integration API tests")
class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.hass = SimpleNamespace(config=SimpleNamespace(path=lambda *parts: str(Path(self.temp.name).joinpath(*parts)), time_zone="Australia/Melbourne"), data={})
        self.hass.async_add_executor_job = asyncio.to_thread
        self.hass.bus = SimpleNamespace(async_fire=Mock())
        self.registry = Registry(self.hass)
        self.hass.data["chooks"] = self.registry
        self.sent = []
        self.ack_commits = []

        async def publish(hass, topic, payload, qos, retain):
            if topic.endswith("/ack"):
                with closing(sqlite3.connect(self.registry.store.path)) as db:
                    self.ack_commits.append(db.execute("SELECT COUNT(*) FROM sightings").fetchone()[0])
            self.sent.append((topic, payload, retain))

        self.patch = patch.multiple("custom_components.chooks.runtime.mqtt", async_publish=AsyncMock(side_effect=publish), is_connected=Mock(return_value=True), async_subscribe=AsyncMock(return_value=lambda: None), async_subscribe_connection_status=Mock(return_value=lambda: None))
        self.patch.start()
        self.addCleanup(self.patch.stop)
        timer = patch("custom_components.chooks.runtime.async_track_time_interval", return_value=lambda: None)
        timer.start()
        self.addCleanup(timer.stop)
        await self.registry.start()
        self.addCleanup(self.registry.close)
        self.now = int(time.time())

    def message(self, sequence=1, retain=False):
        return SimpleNamespace(topic="chooks/readers/r/scan", payload=json.dumps({"event_id":f"r_nonce_{sequence}","tag":TAG,"bay":"bay_1","timestamp":self.now}), retain=retain)

    async def test_commit_before_ack_retry_and_alias(self):
        await self.registry.on_scan(self.message())
        await self.registry.on_scan(self.message())
        self.assertEqual(self.ack_commits, [1, 1])
        self.assertEqual(len(await self.registry.db(self.registry.store.snapshot, self.now)), 1)
        await self.registry.on_command(SimpleNamespace(topic=f"chooks/command/{TAG}/rename", payload="Hen Solo", retain=False))
        names = [json.loads(payload)["name"] for topic,payload,retain in self.sent if topic.endswith("_name/config") and payload]
        self.assertEqual(names[-1], "Hen Solo Name")
        await self.registry.on_command(SimpleNamespace(topic=f"chooks/command/{TAG}/delete", payload="DELETE", retain=False))
        self.assertEqual(await self.registry.db(self.registry.store.snapshot, self.now), [])
        self.assertIn((f"homeassistant/text/chooks_{TAG}_name/config","",True),self.sent)

    async def test_backup_freezes_database_and_ack(self):
        await backup.async_pre_backup(self.hass)
        task = asyncio.create_task(self.registry.on_scan(self.message()))
        await asyncio.sleep(0.05)
        self.assertFalse(task.done())
        self.assertEqual(self.ack_commits, [])
        # Simulated config-folder copy while writes are frozen.
        copy = Path(self.temp.name) / "snapshot.db"
        copy.write_bytes(self.registry.store.path.read_bytes())
        with closing(sqlite3.connect(copy)) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sightings").fetchone()[0], 0)
        await backup.async_post_backup(self.hass)
        await asyncio.wait_for(task, 2)
        self.assertEqual(self.ack_commits, [1])

    async def test_failed_durable_write_is_not_acknowledged(self):
        with patch.object(self.registry.store, "record", side_effect=sqlite3.OperationalError("test failure")):
            with self.assertLogs("custom_components.chooks.runtime", level="ERROR"):
                await self.registry.on_scan(self.message())
        self.assertEqual(self.ack_commits, [])
        await self.registry.on_scan(self.message())
        self.assertEqual(self.ack_commits, [1])

    async def test_retained_scan_and_command_ignored(self):
        with self.assertLogs("custom_components.chooks.runtime", level="WARNING"):
            await self.registry.on_scan(self.message(retain=True))
        self.assertEqual(self.ack_commits, [])
        await self.registry.on_scan(self.message())
        with self.assertLogs("custom_components.chooks.runtime", level="WARNING"):
            await self.registry.on_command(SimpleNamespace(topic=f"chooks/command/{TAG}/delete", payload="DELETE", retain=True))
        self.assertTrue(await self.registry.db(self.registry.store.snapshot, self.now))

    async def test_actual_ha_mqtt_discovery_schemas(self):
        modules = {"sensor":sensor, "text":text, "button":button}
        configs = list(config_messages({"tag":TAG,"name":"Test"}))
        configs.extend((topic,payload) for topic,payload in total_messages([]) if topic.endswith("/config"))
        for topic,payload in configs:
            with self.subTest(topic=topic):
                modules[topic.split("/")[1]].DISCOVERY_SCHEMA(json.loads(payload))
