"""Exercise actual HA websocket decorators and resource lifecycle."""
import asyncio
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, skipIf
from unittest.mock import AsyncMock, Mock, patch

try:
    import homeassistant
except ImportError:
    interface = None
else:
    from homeassistant.exceptions import Unauthorized
    from custom_components.chooks import interface

TAG = "999_000000000001"

@skipIf(interface is None, "HA needed for interface tests")
class InterfaceTests(IsolatedAsyncioTestCase):
    async def test_resource_registration_and_removal(self):
        rows = []
        async def create(data):
            rows.append({"id": "card", "url": data["url"], "type": data["res_type"]})
        async def remove(item_id):
            rows[:] = [item for item in rows if item["id"] != item_id]
        resources = SimpleNamespace(async_get_info=AsyncMock(), async_items=lambda: rows,
                                    async_create_item=AsyncMock(side_effect=create),
                                    async_update_item=AsyncMock(), async_delete_item=AsyncMock(side_effect=remove))
        hass = SimpleNamespace(data={interface.LOVELACE_DATA: SimpleNamespace(resource_mode=interface.MODE_STORAGE, resources=resources)},
                               http=SimpleNamespace(async_register_static_paths=AsyncMock()),
                               async_add_executor_job=asyncio.to_thread)
        with patch.object(interface.websocket_api, "async_register_command") as register, \
             patch.object(interface.frontend, "async_register_built_in_panel") as panel, \
             patch.object(interface.frontend, "async_remove_panel") as remove_panel:
            await interface.async_setup_interface(hass)
            self.assertEqual(register.call_count, 13)
            self.assertEqual(len(rows), 1)
            self.assertTrue(panel.call_args.kwargs["require_admin"])
            self.assertFalse(panel.call_args.kwargs["show_in_sidebar"])
            self.assertEqual(panel.call_args.kwargs["sidebar_icon"],"mdi:egg")
            self.assertEqual(panel.call_args.kwargs["frontend_url_path"],"chooks")
            self.assertTrue(panel.call_args.kwargs["config"]["_panel_custom"]["module_url"].startswith(interface.PANEL+"?v="))
            self.assertTrue(rows[0]["url"].startswith(interface.CARD+"?v="))
            await interface.async_remove_interface(hass)
            self.assertEqual(rows, [])
            remove_panel.assert_called_once_with(hass, interface.PANEL_PATH)
            await interface.async_setup_interface(hass)
            self.assertEqual(hass.http.async_register_static_paths.await_count, 1)
            self.assertEqual(register.call_count, 13)

    async def test_admin_commands_reject_regular_user(self):
        connection = Mock(user=SimpleNamespace(is_admin=False))
        for command in (interface.edit, interface.delete, interface.retire, interface.retired, interface.history, interface.report, interface.readers, interface.reader_update, interface.reader_policy, interface.emulate, interface.emulation_status):
            with self.subTest(command=command.__name__), self.assertRaises(Unauthorized):
                command(Mock(), connection, {"id": 1, "tag": TAG, "confirm": TAG})
        connection.send_result.assert_not_called()

    async def test_confirmed_admin_edit_delete(self):
        tasks = []
        def schedule(coro, *_args, **_kwargs):
            tasks.append(asyncio.create_task(coro))
        registry = SimpleNamespace(closed=False, edit=AsyncMock(return_value=True),
                                   delete=AsyncMock(return_value=True), retire=AsyncMock(return_value=True))
        hass = SimpleNamespace(data={"chooks": registry}, async_create_background_task=schedule)
        connection = Mock(user=SimpleNamespace(is_admin=True))
        interface.edit(hass, connection, {"id": 1, "tag":TAG, "name":"Hen", "printed_tag":"12"})
        await tasks.pop()
        registry.edit.assert_awaited_once_with(TAG,"Hen","12")
        for birthday in ("2024-02-29",None):
            interface.edit(hass,connection,{"id":4,"tag":TAG,"name":"Hen","printed_tag":"12","birthday":birthday})
            await tasks.pop()
            registry.edit.assert_awaited_with(TAG,"Hen","12",birthday=birthday)
        interface.delete(hass, connection, {"id": 2,"chicken_id":1,"confirm":2})
        await tasks.pop()
        registry.delete.assert_not_awaited()
        interface.delete(hass, connection, {"id": 3,"chicken_id":1,"confirm":1})
        await tasks.pop()
        registry.delete.assert_awaited_once_with(1)
        self.assertEqual(connection.send_result.call_count, 4)


    async def test_emulation_requires_online_reader_and_matching_response(self):
        tasks=[]
        def schedule(coro,*_args,**_kwargs):
            tasks.append(asyncio.create_task(coro))
        async def reply(domain, service, data, **kwargs):
            self.assertEqual((domain,service),("esphome","chooks_bay_1_chooks_emulate_scan"))
            self.assertEqual(data["tag"],TAG)
            self.assertFalse(data["record"])
            return {"queued":True,"event_id":"chooks_bay_1_emulated_"+data["request_id"]}
        hass=SimpleNamespace(data={"chooks":SimpleNamespace(closed=False)},async_create_background_task=schedule,
                             services=SimpleNamespace(async_call=AsyncMock(side_effect=reply)))
        connection=Mock(user=SimpleNamespace(is_admin=True))
        reader={"id":"reader","bay":1,"online":True,"allow_actions":True,
                "actions":{"emulate":"chooks_bay_1_chooks_emulate_scan"}}
        with patch.object(interface,"discover_readers",return_value=[reader]):
            interface.emulate(hass,connection,{"id":1,"reader_id":"reader","tag":TAG,"record":False})
            await tasks.pop()
            self.assertEqual(connection.send_result.call_args.args[1]["status"],"Queued; awaiting acknowledgment")
            reader["online"]=False
            interface.emulate(hass,connection,{"id":2,"reader_id":"reader","tag":TAG,"record":False})
            await tasks.pop()
            connection.send_error.assert_called_once()
            self.assertEqual(hass.services.async_call.await_count,1)


    async def test_global_policy_admin_command_has_no_reader_id(self):
        tasks=[]
        def schedule(coro,*_args,**_kwargs):
            tasks.append(asyncio.create_task(coro))
        reader_manager=SimpleNamespace(configure_policy=AsyncMock(),automatic_updates=True,rows=lambda:[{"id":"bay1"}])
        hass=SimpleNamespace(data={"chooks":SimpleNamespace(closed=False,reader_manager=reader_manager)},
                             async_create_background_task=schedule)
        connection=Mock(user=SimpleNamespace(is_admin=True))
        interface.reader_policy(hass,connection,{"id":1,"automatic_updates":True})
        await tasks.pop()
        reader_manager.configure_policy.assert_awaited_once_with(True)
        interface.readers(hass,connection,{"id":2})
        connection.send_result.assert_called_with(2,{"automatic_updates":True,"readers":[{"id":"bay1"}]})
