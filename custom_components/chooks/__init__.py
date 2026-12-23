"""Chooks: local RFID attendance registry."""
DOMAIN = "chooks"


async def async_setup_entry(hass, entry):
    from homeassistant.components import mqtt
    from homeassistant.exceptions import ConfigEntryNotReady
    from .runtime import Registry

    if not await mqtt.async_wait_for_mqtt_client(hass):
        raise ConfigEntryNotReady("Waiting for the MQTT integration")
    registry = Registry(hass)
    hass.data[DOMAIN] = registry
    try:
        await registry.start()
    except Exception:
        registry.close()
        hass.data.pop(DOMAIN, None)
        raise
    return True


async def async_unload_entry(hass, entry):
    registry = hass.data.pop(DOMAIN, None)
    if registry:
        registry.close()
    return True
