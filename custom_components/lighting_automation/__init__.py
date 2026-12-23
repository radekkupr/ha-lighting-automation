"""Lighting Automation: motion, buttons and scenes set up in one panel."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from . import websocket_api
from .const import DOMAIN, PANEL_URL_PATH, STATIC_URL, VERSION
from .manager import Manager

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register what can only be registered once."""
    websocket_api.async_register(hass)
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                STATIC_URL,
                str(Path(__file__).parent / "frontend"),
                cache_headers=False,
            )
        ]
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Start the automations and add the panel."""
    if entry.title == "Lighting Automation":  # the name used by version 0.1
        hass.config_entries.async_update_entry(entry, title="Automatizace")
    manager = Manager(hass)
    await manager.async_load()
    hass.data[DOMAIN] = manager
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_URL_PATH,
        # A browser cannot redefine an element, so each version has its own name.
        # Otherwise a page left open during an update keeps the old panel.
        webcomponent_name=f"automatizace-panel-{VERSION.replace('.', '-')}",
        sidebar_title="Automatizace",
        sidebar_icon="mdi:home-automation",
        module_url=f"{STATIC_URL}/panel.js?v={VERSION}",
        require_admin=True,
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Stop the automations and remove the panel."""
    hass.data.pop(DOMAIN).async_stop()
    frontend.async_remove_panel(hass, PANEL_URL_PATH)
    return True
