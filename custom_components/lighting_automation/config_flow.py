"""Config flow for Lighting Automation."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .const import DOMAIN


class LightingAutomationConfigFlow(ConfigFlow, domain=DOMAIN):
    """Everything is set up in the panel, so the flow only confirms."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the only step."""
        if user_input is None:
            return self.async_show_form(step_id="user")
        return self.async_create_entry(title="Lighting Automation", data={})
