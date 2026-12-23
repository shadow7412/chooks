"""Chooks: local RFID attendance registry."""
DOMAIN = "chooks"
PLATFORMS = ["sensor"]


async def async_setup_entry(hass, entry):
    from .runtime import Registry
    from .interface import async_setup_interface
    from .reader_management import ReaderManager

    registry = Registry(hass)
    hass.data[DOMAIN] = registry
    registry.reader_manager = ReaderManager(hass)
    try:
        await registry.start()
        await registry.reader_manager.start()
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        await async_setup_interface(hass)
        registry.register_action()
    except Exception:
        registry.reader_manager.close()
        registry.close()
        hass.data.pop(DOMAIN, None)
        raise
    return True


async def async_unload_entry(hass, entry):
    from .interface import async_remove_interface
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await async_remove_interface(hass)
    registry = hass.data.pop(DOMAIN, None)
    if registry:
        registry.reader_manager.close()
        registry.close()
    return True
