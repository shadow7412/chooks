"""Authenticated UI commands and integration-owned frontend resources."""
import hashlib
import logging
from pathlib import Path
import time
from uuid import uuid4

import probatio
import voluptuous as vol
from homeassistant.components import frontend, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.components.lovelace.const import LOVELACE_DATA, MODE_STORAGE
from homeassistant.core import callback

from . import DOMAIN
from .store import TAG, EVENT as EVENT_ID
from .runtime import EVENT
from .reader_management import UpdateError, readers as discover_readers

_LOGGER = logging.getLogger(__name__)
CARD = "/chooks/frontend/attendance.js"
PANEL = "/chooks/frontend/manage.js"
PANEL_PATH = "chooks"
REGISTERED = "chooks_interface_registered"


def registry_or_error(hass, connection, msg):
    registry = hass.data.get(DOMAIN)
    if registry is None or registry.closed:
        connection.send_error(msg["id"], "not_loaded", "Chooks is not loaded")
        return None
    return registry


@websocket_api.websocket_command({"type": "chooks/snapshot"})
@websocket_api.async_response
async def snapshot(hass, connection, msg):
    registry = registry_or_error(hass, connection, msg)
    if registry is None:
        return
    async with registry.lock:
        rows = await registry.db(registry.store.snapshot, int(time.time()))
    connection.send_result(msg["id"], rows)


@websocket_api.websocket_command({"type": "chooks/subscribe"})
@callback
def subscribe(hass, connection, msg):
    if registry_or_error(hass, connection, msg) is None:
        return

    @callback
    def notify(_event):
        connection.send_event(msg["id"], {})

    connection.subscriptions[msg["id"]] = hass.bus.async_listen(EVENT, notify)
    connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command({"type": "chooks/history", "tag": str, "offset": int})
@websocket_api.async_response
async def history(hass, connection, msg):
    if not TAG.fullmatch(msg["tag"]) or msg["offset"] < 0:
        connection.send_error(msg["id"], "invalid_format", "Invalid tag or page")
        return
    registry = registry_or_error(hass, connection, msg)
    if registry is None:
        return
    async with registry.lock:
        page = await registry.db(registry.store.history, msg["tag"], msg["offset"])
    connection.send_result(msg["id"], page)


@websocket_api.require_admin
@websocket_api.websocket_command({
    "type": "chooks/edit", "tag": str, "name": str, "printed_tag": str, vol.Optional("birthday"): vol.Any(str,None),
})
@websocket_api.async_response
async def edit(hass, connection, msg):
    if not TAG.fullmatch(msg["tag"]):
        connection.send_error(msg["id"], "invalid_format", "Invalid RFID tag")
        return
    registry = registry_or_error(hass, connection, msg)
    if registry is None:
        return
    try:
        changed = await registry.edit(msg["tag"], msg["name"], msg["printed_tag"],
                                      **({"birthday":msg["birthday"]} if "birthday" in msg else {}))
    except ValueError as exc:
        connection.send_error(msg["id"], "invalid_format", str(exc))
        return
    if not changed:
        connection.send_error(msg["id"], "not_found", "Chicken not found")
        return
    connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command({
    "type": "chooks/retire", "tag": str, "confirm": str,
})
@websocket_api.async_response
async def retire(hass, connection, msg):
    if not TAG.fullmatch(msg["tag"]) or msg["confirm"] != msg["tag"]:
        connection.send_error(msg["id"], "invalid_format", "Confirm the exact RFID tag")
        return
    registry = registry_or_error(hass, connection, msg)
    if registry is None:
        return
    if not await registry.retire(msg["tag"]):
        connection.send_error(msg["id"], "not_found", "Chicken not found")
        return
    connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command({"type": "chooks/delete", "chicken_id": int, "confirm": int})
@websocket_api.async_response
async def delete(hass, connection, msg):
    if msg["chicken_id"] <= 0 or msg["confirm"] != msg["chicken_id"]:
        connection.send_error(msg["id"], "invalid_format", "Confirm the exact chicken ID")
        return
    registry = registry_or_error(hass, connection, msg)
    if registry is None:
        return
    if not await registry.delete(msg["chicken_id"]):
        connection.send_error(msg["id"], "not_found", "Chicken not found")
        return
    connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command({"type": "chooks/retired"})
@websocket_api.async_response
async def retired(hass, connection, msg):
    registry = registry_or_error(hass, connection, msg)
    if registry is None:
        return
    async with registry.lock:
        rows = await registry.db(registry.store.retired)
    connection.send_result(msg["id"], rows)


@websocket_api.require_admin
@websocket_api.websocket_command({
    "type": "chooks/report", "kind": str, "start": str, "end": str,
    "offset": int, "export": bool,
})
@websocket_api.async_response
async def report(hass, connection, msg):
    registry = registry_or_error(hass, connection, msg)
    if registry is None:
        return
    if msg["offset"] < 0:
        connection.send_error(msg["id"], "invalid_format", "Invalid offset")
        return
    try:
        async with registry.lock:
            result = await registry.db(registry.store.report, msg["kind"], msg["start"],
                                       msg["end"], None if msg.get("export") else msg["offset"])
    except (ValueError, OverflowError) as exc:
        connection.send_error(msg["id"], "invalid_format", str(exc))
        return
    connection.send_result(msg["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command({"type": "chooks/readers"})
@callback
def readers(hass, connection, msg):
    registry = registry_or_error(hass, connection, msg)
    if registry is not None:
        connection.send_result(msg["id"], {"automatic_updates":registry.reader_manager.automatic_updates,
            "readers":registry.reader_manager.rows()})


@websocket_api.require_admin
@websocket_api.websocket_command({"type": "chooks/reader_update", "reader_id": str,
    probatio.Optional("update", default=False): bool,
    probatio.Optional("recover", default=False): bool})
@websocket_api.async_response
async def reader_update(hass, connection, msg):
    registry = registry_or_error(hass, connection, msg)
    if registry is None:
        return
    try:
        await registry.reader_manager.configure(msg["reader_id"], msg["update"], msg["recover"])
    except UpdateError as exc:
        connection.send_error(msg["id"], "update_blocked", str(exc))
        return
    connection.send_result(msg["id"])




@websocket_api.require_admin
@websocket_api.websocket_command({"type": "chooks/reader_policy", "automatic_updates": bool})
@websocket_api.async_response
async def reader_policy(hass, connection, msg):
    registry = registry_or_error(hass, connection, msg)
    if registry is None:
        return
    try:
        await registry.reader_manager.configure_policy(msg["automatic_updates"])
    except Exception:
        connection.send_error(msg["id"], "policy_not_saved", "Automatic update setting could not be saved")
        return
    connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command({"type": "chooks/emulate", "reader_id": str, "tag": str, "record": bool})
@websocket_api.async_response
async def emulate(hass, connection, msg):
    registry = registry_or_error(hass, connection, msg)
    if registry is None:
        return
    if not TAG.fullmatch(msg["tag"]):
        connection.send_error(msg["id"], "invalid_format", "Use RFID format 999_000000000001")
        return
    row = next((row for row in discover_readers(hass) if row["id"] == msg["reader_id"]), None)
    if not row or not row["online"] or not row["allow_actions"] or not row["actions"].get("emulate"):
        connection.send_error(msg["id"], "not_available", "Reader offline or emulation is not supported")
        return
    request = uuid4().hex
    expected = f"chooks_bay_{row['bay']}_emulated_{request}"
    try:
        response = await hass.services.async_call("esphome", row["actions"]["emulate"],
            {"tag":msg["tag"], "request_id":request, "record":msg["record"]}, blocking=True, return_response=True)
    except Exception:
        # Service delivery may be ambiguous after a connection loss. Never automatically resend.
        connection.send_result(msg["id"], {"event_id":expected, "status":"Delivery unverified; check acknowledgment"})
        return
    if not isinstance(response, dict) or response.get("event_id") != expected:
        connection.send_result(msg["id"], {"event_id":expected, "status":"Reader response not verified"})
        return
    if not response.get("queued"):
        connection.send_error(msg["id"], "not_queued", response.get("error") or "Reader rejected the scan")
        return
    connection.send_result(msg["id"], {"event_id":expected, "status":"Queued; awaiting acknowledgment"})


@websocket_api.require_admin
@websocket_api.websocket_command({"type": "chooks/emulation_status", "event_id": str})
@websocket_api.async_response
async def emulation_status(hass, connection, msg):
    registry = registry_or_error(hass, connection, msg)
    if registry is None:
        return
    if not EVENT_ID.fullmatch(msg["event_id"]):
        connection.send_error(msg["id"], "invalid_format", "Invalid event ID")
        return
    async with registry.lock:
        status = await registry.db(registry.store.emulation_status, msg["event_id"])
    connection.send_result(msg["id"], {"status":status})


async def async_setup_interface(hass):
    directory = Path(__file__).parent / "www"
    # Static routes and websocket handlers stay installed for this Core process.
    # Their commands resolve the current registry each time, including after reload.
    if not hass.data.get(REGISTERED):
        await hass.http.async_register_static_paths([
            StaticPathConfig(CARD, str(directory / "attendance.js"), False),
            StaticPathConfig(PANEL, str(directory / "manage.js"), False),
            StaticPathConfig("/chooks/frontend/shared.js", str(directory / "shared.js"), False),
        ])
        for command in (snapshot, subscribe, history, edit, retire, delete, retired, report, readers, reader_update, reader_policy, emulate, emulation_status):
            websocket_api.async_register_command(hass, command)
        hass.data[REGISTERED] = True

    def version():
        return hashlib.sha256(b"".join(
            (directory / name).read_bytes()
            for name in ("attendance.js", "manage.js", "shared.js")
        )).hexdigest()[:12]

    revision = await hass.async_add_executor_job(version)
    card_url = f"{CARD}?v={revision}"
    panel_url = f"{PANEL}?v={revision}"
    # panel_custom.async_register_panel exposes sidebar title/icon, not the
    # explicit visibility flag. Use the frontend's supported registration
    # function with the same custom-panel configuration.
    frontend.async_register_built_in_panel(
        hass, component_name="custom", frontend_url_path=PANEL_PATH,
        sidebar_title="Chooks", sidebar_icon="mdi:egg",
        config={"_panel_custom": {"name": "chooks-manage", "embed_iframe": False,
                                 "trust_external": False, "handle_safe_area": False,
                                 "module_url": panel_url}},
        require_admin=True, show_in_sidebar=False,
    )
    lovelace = hass.data.get(LOVELACE_DATA)
    if lovelace and lovelace.resource_mode == MODE_STORAGE:
        resources = lovelace.resources
        await resources.async_get_info()
        owned = next((row for row in resources.async_items()
                      if row["url"].split("?")[0] == CARD), None)
        if owned is None:
            await resources.async_create_item({"url": card_url, "res_type": "module"})
        elif owned["url"] != card_url or owned["type"] != "module":
            await resources.async_update_item(owned["id"], {"url": card_url, "res_type": "module"})
    else:
        _LOGGER.info("YAML Lovelace resources: add %s as a module", CARD)


async def async_remove_interface(hass):
    frontend.async_remove_panel(hass, PANEL_PATH)
    lovelace = hass.data.get(LOVELACE_DATA)
    if lovelace and lovelace.resource_mode == MODE_STORAGE:
        resources = lovelace.resources
        await resources.async_get_info()
        for row in list(resources.async_items()):
            if row["url"].split("?")[0] == CARD:
                await resources.async_delete_item(row["id"])
