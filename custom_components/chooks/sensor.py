"""Native HA entities backed by the integration's SQLite projection."""
from datetime import datetime

from homeassistant.components.sensor import SensorEntity, SensorDeviceClass, SensorStateClass
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo

from . import DOMAIN
from .runtime import EVENT

FIELDS = {
    "scans": ("Visits", {"_attr_icon": "mdi:counter", "_attr_state_class": SensorStateClass.TOTAL}),
    "first_seen": ("First seen", {"_attr_device_class": SensorDeviceClass.TIMESTAMP}),
    "last_seen": ("Last seen", {"_attr_device_class": SensorDeviceClass.TIMESTAMP}),
    "last_bay": ("Last bay", {"_attr_icon": "mdi:home-outline"}),
    "days_seen": ("Days attended", {}),
    "days_elapsed": ("Days registered", {}),
    "attendance": ("Attendance", {"_attr_native_unit_of_measurement": "%", "_attr_state_class": SensorStateClass.MEASUREMENT, "_attr_suggested_display_precision": 1}),
    "status": ("Status", {"_attr_device_class": SensorDeviceClass.ENUM, "_attr_options": ["green", "yellow", "red"]}),
}
TOTALS = {"registered_chooks": "Registered Chooks", "total_visits": "Total Visits"}


class ChooksSensor(SensorEntity):
    _attr_should_poll = False

    def __init__(self, tag, field, label, value, extra):
        self.tag = tag
        self.field = field
        self._attr_unique_id = f"chooks_{tag}_{field}"
        self.entity_id = f"sensor.{self._attr_unique_id}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, "registry")}, name="Chooks", model="RFID Chicken Registry")
        for key, setting in extra.items():
            setattr(self, key, setting)
        self.update_value(label, value)

    @callback
    def update_value(self, label, value):
        self._attr_name = label
        self._attr_native_value = datetime.fromisoformat(value) if self.field in ("first_seen", "last_seen") else value
        if getattr(self, 'hass', None) is not None:
            self.async_write_ha_state()
            registry = er.async_get(self.hass)
            entity = registry.async_get(self.entity_id)
            if entity and entity.original_name != label:
                registry.async_update_entity(self.entity_id, original_name=label)


async def async_setup_entry(hass, entry, async_add_entities):
    registry = hass.data[DOMAIN]
    entities = {}

    @callback
    def update(_event=None):
        rows = registry.hens
        desired = {
            ("registry", "registered_chooks"): (TOTALS["registered_chooks"], len(rows), {}),
            ("registry", "total_visits"): (TOTALS["total_visits"], sum(row["scans"] for row in rows.values()), {}),
        }
        for tag, row in rows.items():
            for field, (title, extra) in FIELDS.items():
                desired[f"hen_{row['id']}", field] = (f"{row['name']} {title}", row[field], extra)
        new = []
        for key, (label, value, extra) in desired.items():
            if key in entities:
                entities[key].update_value(label, value)
            else:
                sensor = entities[key] = ChooksSensor(*key, label, value, extra)
                new.append(sensor)
        entity_registry = er.async_get(hass)
        for key in entities.keys() - desired.keys():
            sensor = entities.pop(key)
            entity_id = entity_registry.async_get_entity_id("sensor", DOMAIN, sensor.unique_id)
            if entity_id:
                entity_registry.async_remove(entity_id)
            elif sensor.hass is not None:
                hass.async_create_task(sensor.async_remove())
        if new:
            async_add_entities(new)

    entry.async_on_unload(hass.bus.async_listen(EVENT, update))
    update()
