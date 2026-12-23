"""Authenticated UI commands and integration-owned frontend resources."""
import hashlib
import logging
import re
from pathlib import Path
import time

import probatio
from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.components.lovelace.const import LOVELACE_DATA, MODE_STORAGE
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr, entity_registry as er

from . import DOMAIN
from .store import TAG
from .runtime import EVENT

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
    "type": "chooks/edit", "tag": str, "name": str, "printed_tag": str,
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
        changed = await registry.edit(msg["tag"], msg["name"], msg["printed_tag"])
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
    """Use HA's configured ESPHome devices, including offline readers."""
    devices = dr.async_get(hass)
    entities = er.async_get(hass)
    rows = []
    for entry in hass.config_entries.async_entries("esphome"):
        candidates = dr.async_entries_for_config_entry(devices, entry.entry_id)
        for device in candidates:
            name = entry.data.get("device_name") or device.name or entry.title
            match = re.fullmatch(r"chooks[- ]bay[- ]([0-9]+)", name, re.IGNORECASE)
            if not match:
                continue
            diagnostics = {}
            actions = {}
            present = False
            for entity in er.async_entries_for_device(entities, device.id):
                if entity.platform != "esphome":
                    continue
                state = hass.states.get(entity.entity_id)
                if state and state.state not in ("unavailable", "unknown"):
                    present = True
                label = (entity.original_name or "").lower()
                for key, search in (("signal", "wifi signal"), ("pending", "pending scans"),
                                    ("frequency", "antenna frequency"), ("uptime", "uptime")):
                    if label == search or label.endswith(" " + search):
                        diagnostics[key] = state.state if state else None
                if entity.domain == "update":
                    actions["update"] = entity.entity_id
                if entity.domain == "button" and label.endswith("measure antenna frequency"):
                    actions["measure"] = entity.entity_id
            rows.append({"id": device.id, "bay": int(match[1]),
                         "name": device.name_by_user or device.name or entry.title,
                         "online": present, "diagnostics": diagnostics, "actions": actions,
                         "allow_actions": bool(entry.options.get("allow_service_calls"))})
    connection.send_result(msg["id"], sorted(rows, key=lambda row: row["bay"]))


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
        for command in (snapshot, subscribe, history, edit, retire, delete, retired, report, readers):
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
    await panel_custom.async_register_panel(
        hass, frontend_url_path=PANEL_PATH, webcomponent_name="chooks-manage",
        sidebar_title="Chooks", sidebar_icon="mdi:food-drumstick",
        module_url=panel_url, require_admin=True,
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
