"""Freeze database writes while HA archives /config; readers retry unacknowledged scans."""
from . import DOMAIN


async def async_pre_backup(hass):
    if registry := hass.data.get(DOMAIN):
        await registry.pause_for_backup()


async def async_post_backup(hass):
    if registry := hass.data.get(DOMAIN):
        registry.resume_after_backup()
