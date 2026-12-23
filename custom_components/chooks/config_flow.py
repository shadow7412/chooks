"""Set up the single Chooks registry using the native ESPHome API."""
from homeassistant import config_entries


class ChooksConfigFlow(config_entries.ConfigFlow, domain="chooks"):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        await self.async_set_unique_id("chooks")
        self._abort_if_unique_id_configured()
        if user_input is not None:
            return self.async_create_entry(title="Chooks", data={})
        return self.async_show_form(step_id="user")
