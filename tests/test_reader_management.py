"""Focused reader updater regressions, using the real HA module with fake Device Builder."""
from types import SimpleNamespace
import unittest
from unittest.mock import ANY, AsyncMock, Mock, patch

try:
    import homeassistant
except ImportError:
    manager = None
else:
    from custom_components.chooks import reader_management as manager


YAML = """substitutions:
  bay_number: 1
  wifi_password: !secret wifi_password
  api_key: !secret existing
packages:
  scanner:
    url: https://github.com/shadow7412/chooks.git
    ref: v0.2.0b3 # deployment pin
    refresh: 1min
    files: [firmware/packages/chooks.yaml]
"""
TARGET = "0.2.0b4"
OLD = "0.2.0b3"
HASH = "f" * 64


def row(**overrides):
    return {"id":"bay1","bay":1,"online":True,"allow_actions":True,
            "diagnostics":{"version":OLD,"pending":"0.0"},**overrides}


@unittest.skipIf(manager is None, "HA needed for reader management")
class ReaderTests(unittest.IsolatedAsyncioTestCase):
    def test_exact_ref_edit(self):
        old,new=manager.package_edit(YAML,1,TARGET,OLD)
        self.assertEqual(YAML.replace(old,new), YAML.replace("v0.2.0b3","v0.2.0b4"))
        self.assertIsNone(manager.package_edit(YAML.replace(old,new),1,TARGET,OLD))
        for bad in (YAML.replace("bay_number: 1","bay_number: 2"),
                    YAML.replace("shadow7412","untrusted"),
                    YAML.replace("v0.2.0b3","main"),
                    YAML.replace("v0.2.0b3","v0.2.0b7"),
                    YAML.replace("scanner:","scanner: &alias"),
                    YAML.replace("  scanner:","  scanner: {}\n  scanner:")):
            with self.subTest(bad=bad), self.assertRaises(manager.UpdateError):
                manager.package_edit(bad,1,TARGET,OLD)

    def test_online_and_version_gate(self):
        self.assertIsNone(manager.eligibility(row(),TARGET))
        for item in (row(online=False),row(allow_actions=False),
                     row(diagnostics={"version":OLD,"pending":"2"}),
                     row(diagnostics={"version":None,"pending":"0"}),
                     row(diagnostics={"version":"0.3.0","pending":"0"})):
            self.assertIsNotNone(manager.eligibility(item,TARGET))

    def test_actual_device_name_precedes_old_entry_title(self):
        device = SimpleNamespace(id="bay1",name="Chooks Bay 1",name_by_user=None)
        entry = SimpleNamespace(entry_id="entry",title="chooks",data={"device_name":"chooks"},
                options={"allow_service_calls":True})
        hass = SimpleNamespace(config_entries=SimpleNamespace(async_entries=lambda _: [entry]),
                               states=SimpleNamespace(get=lambda _: SimpleNamespace(state="0")),
                               services=Mock())
        hass.services.has_service.return_value=False
        entity=SimpleNamespace(platform="esphome",domain="sensor",entity_id="sensor.pending",
                               original_name="Pending Scans")
        with patch.object(manager.dr,"async_get"),patch.object(manager.er,"async_get"), \
             patch.object(manager.dr,"async_entries_for_config_entry",return_value=[device]), \
             patch.object(manager.er,"async_entries_for_device",return_value=[entity]):
            rows=manager.readers(hass)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["bay"],1)
        self.assertEqual(rows[0]["name"],"Chooks Bay 1")
        self.assertIsNone(rows[0]["diagnostics"]["version"])

    async def test_builder_rolls_back_validation_failure_only_on_own_hash(self):
        builder=object.__new__(manager.Builder)
        builder.device=AsyncMock(return_value={"configuration":"chooks.yaml"})
        builder.assert_idle=AsyncMock(return_value=[])
        edited={"yaml":YAML.replace(OLD,TARGET),"sha256":"e"*64}
        builder.call=AsyncMock(side_effect=[{"yaml":YAML,"sha256":HASH},{"sha256":"e"*64},
            {"success":False}, edited, {"sha256":HASH}])
        with self.assertRaisesRegex(manager.UpdateError,"original pin restored"):
            await builder.prepare(row(),TARGET)
        edit=builder.call.await_args_list[1].args[1]
        rollback=builder.call.await_args_list[4].args[1]
        self.assertEqual(edit["expected_hash"],HASH)
        self.assertEqual(rollback["expected_hash"],"e"*64)
        self.assertEqual(rollback["edits"],[{"old_text":edit["edits"][0]["new_text"],"new_text":edit["edits"][0]["old_text"]}])
        # User edited a different setting after the ref edit: do not restore anything.
        builder.call=AsyncMock(side_effect=[{"yaml":YAML,"sha256":HASH},{"sha256":"e"*64},
            {"success":False},{"yaml":edited["yaml"]+"# user save","sha256":"d"*64}])
        with self.assertRaisesRegex(manager.UpdateError,"could not be safely restored"):
            await builder.prepare(row(),TARGET)
        self.assertEqual(builder.call.await_count,4)
        # A CAS conflict on rollback is also a blocker, never a second blind edit.
        builder.call=AsyncMock(side_effect=[{"yaml":YAML,"sha256":HASH},{"sha256":"e"*64},
            {"success":False},edited,manager.UpdateError("conflict")])
        with self.assertRaisesRegex(manager.UpdateError,"could not be safely restored"):
            await builder.prepare(row(),TARGET)
        self.assertEqual(builder.call.await_count,5)
        # If original CAS write failed, no rollback is attempted.
        builder.call=AsyncMock(side_effect=[{"yaml":YAML,"sha256":HASH},manager.UpdateError("conflict")])
        with self.assertRaisesRegex(manager.UpdateError,"not verified"):
            await builder.prepare(row(),TARGET)
        self.assertEqual(builder.call.await_count,2)

    async def test_hash_failure_after_validation_blocks_unsafe_rollback(self):
        builder=object.__new__(manager.Builder)
        builder.device=AsyncMock(return_value={"configuration":"chooks.yaml"})
        builder.assert_idle=AsyncMock(return_value=[])
        changed={"yaml":YAML.replace(OLD,TARGET)+"# user edit","sha256":"d"*64}
        builder.call=AsyncMock(side_effect=[{"yaml":YAML,"sha256":HASH},{"sha256":"e"*64},
            {"success":True},changed,changed])
        with self.assertRaisesRegex(manager.UpdateError,"Configuration changed.*could not be safely restored"):
            await builder.prepare(row(),TARGET)
        self.assertEqual(builder.call.await_count,5)

    async def test_build_verification_rejects_changed_hash(self):
        builder=object.__new__(manager.Builder)
        builder.device=AsyncMock(return_value={"configuration":"chooks.yaml","expected_config_hash":"deadbeef"})
        builder.assert_idle=AsyncMock(return_value=[{"job_id":"c","status":"completed","exit_code":0,"job_type":"compile","created_at":"2026"}])
        builder.call=AsyncMock(return_value={"yaml":YAML.replace(OLD,TARGET),"sha256":HASH})
        config={"configuration":"chooks.yaml","config_hash":HASH,"compile_job":"c","target":TARGET}
        self.assertEqual(await builder.verify_build(row(),config),"deadbeef")
        builder.call.return_value={"yaml":YAML.replace(OLD,TARGET),"sha256":"e"*64}
        with self.assertRaises(manager.UpdateError):
            await builder.verify_build(row(),config)

    async def test_compile_then_recheck_queue_then_upload_and_exact_version(self):
        controller=object.__new__(manager.ReaderManager)
        import asyncio
        controller.lock=asyncio.Lock()
        controller.hass=Mock()
        controller.save=AsyncMock()
        controller.target=TARGET
        controller.closed=False
        controller.auto_stop=set()
        settings={"auto":True}
        controller.entries={"bay1":settings, "bay2":{"auto":True}}
        builder=Mock(prepare=AsyncMock(return_value=("chooks.yaml",HASH)),
                     compile=AsyncMock(return_value={"job_id":"c"}),
                     verify_build=AsyncMock(return_value="deadbeef"),
                     upload=AsyncMock(return_value={"job_id":"u","configuration":"chooks.yaml"}))
        builder.job=AsyncMock(return_value={"configuration":"chooks.yaml","status":"completed","exit_code":0})
        with patch.object(manager,"Builder",return_value=builder),patch.object(manager,"readers",return_value=[row()]) as discovery:
            await controller.tick()
            self.assertEqual(settings["status"],"compiling")
            builder.upload.assert_not_awaited()
            await controller.tick()
            self.assertEqual(settings["status"],"ready")
            discovery.return_value=[row(diagnostics={"version":OLD,"pending":"4"})]
            await controller.tick()
            builder.upload.assert_not_awaited()
            discovery.return_value=[row(online=False)]
            await controller.tick()
            builder.upload.assert_not_awaited()
            discovery.return_value=[row()]
            await controller.tick()
            self.assertEqual(settings["status"],"uploading")
            builder.upload.assert_awaited_once_with("chooks.yaml",guard=ANY)
            await controller.tick()
            self.assertEqual(settings["status"],"verifying") # upload success != version confirmation
            self.assertIn("not yet verified",settings["message"])
            discovery.return_value=[row(diagnostics={"version":TARGET,"pending":"0"})]
            await controller.tick()
            self.assertEqual(settings["status"],"complete")

    async def test_interrupted_submission_and_failure_not_retried(self):
        controller=object.__new__(manager.ReaderManager)
        import asyncio
        controller.lock=asyncio.Lock()
        controller.hass=Mock()
        controller.save=AsyncMock()
        controller.target=TARGET
        controller.closed=False
        controller.auto_stop=set()
        settings={"auto":True,"status":"submitting_upload","target":TARGET}
        controller.entries={"bay1":settings}
        with patch.object(manager,"Builder") as builder,patch.object(manager,"readers",return_value=[row()]):
            await controller.tick()
            self.assertEqual(settings["status"],"uncertain")
            await controller.tick()
            builder.assert_not_called()
            settings.update(status="failed")
            await controller.tick()
            builder.assert_not_called()


    async def test_opt_out_before_compile_finishes_prevents_upload_but_manual_continues(self):
        import asyncio
        for manual in (False,True):
            with self.subTest(manual=manual):
                controller=object.__new__(manager.ReaderManager)
                controller.lock=asyncio.Lock()
                controller.hass=Mock()
                controller.save=AsyncMock()
                controller.target=TARGET
                controller.closed=False
                controller.auto_stop=set()
                settings={"auto":True,"requested":manual}
                controller.entries={"bay1":settings}
                builder=Mock(prepare=AsyncMock(return_value=("chooks.yaml",HASH)),
                    compile=AsyncMock(return_value={"job_id":"c"}),
                    verify_build=AsyncMock(return_value="deadbeef"),
                    upload=AsyncMock(return_value={"job_id":"u","configuration":"chooks.yaml"}),
                    job=AsyncMock(return_value={"configuration":"chooks.yaml","status":"completed","exit_code":0}))
                with patch.object(manager,"Builder",return_value=builder),patch.object(manager,"readers",return_value=[row()]):
                    await controller.tick()
                    self.assertEqual(settings["status"],"compiling")
                    await controller.configure("bay1",auto=False)
                    await controller.tick()
                    if manual:
                        self.assertEqual(settings["status"],"ready")
                        await controller.tick()
                        builder.upload.assert_awaited_once()
                    else:
                        self.assertEqual(settings["status"],"cancelled")
                        await controller.tick()
                        builder.upload.assert_not_awaited()

    async def test_opt_out_while_ready_verification_is_in_flight_latches_before_upload(self):
        import asyncio
        controller=object.__new__(manager.ReaderManager)
        controller.lock=asyncio.Lock()
        controller.hass=Mock()
        controller.save=AsyncMock()
        controller.target=TARGET
        controller.closed=False
        controller.auto_stop=set()
        settings={"auto":True,"status":"ready","target":TARGET,"configuration":"chooks.yaml","manual":False}
        controller.entries={"bay1":settings}
        started, finish=asyncio.Event(),asyncio.Event()
        async def verify(*args):
            started.set()
            await finish.wait()
            return "deadbeef"
        builder=Mock(verify_build=AsyncMock(side_effect=verify),upload=AsyncMock())
        with patch.object(manager,"Builder",return_value=builder),patch.object(manager,"readers",return_value=[row()]):
            tick=asyncio.create_task(controller.tick())
            await started.wait()
            disable=asyncio.create_task(controller.configure("bay1",auto=False))
            await asyncio.sleep(0)
            self.assertIn("bay1",controller.auto_stop)
            finish.set()
            await tick
            await disable
            self.assertFalse(settings["auto"])
            self.assertEqual(settings["status"],"cancelled")
            builder.upload.assert_not_awaited()


    async def test_ota_transport_rechecks_guard_after_websocket_handshake(self):
        builder=object.__new__(manager.Builder)
        builder.ws_url="http://builder/ws"
        ws=AsyncMock()
        ws.receive_json.return_value={"requires_auth":False}
        context=AsyncMock()
        context.__aenter__.return_value=ws
        builder.session=Mock(ws_connect=Mock(return_value=context))
        with self.assertRaises(manager.UploadHeld):
            await builder.upload("chooks.yaml",guard=lambda:False)
        ws.send_json.assert_not_awaited()
