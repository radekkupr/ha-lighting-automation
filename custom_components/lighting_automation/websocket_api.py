"""Commands used by the panel. All of them need an administrator."""

from __future__ import annotations

from typing import Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
)
import voluptuous as vol

from .buttons import async_list_buttons
from .const import DOMAIN, VERSION
from .manager import Manager
from .schedule import overlaps
from .schema import validate
from .sun import sunset_today

MOTION_CLASSES = {"motion", "occupancy", "presence", "moving"}


@callback
def async_register(hass: HomeAssistant) -> None:
    """Register the commands."""
    websocket_api.async_register_command(hass, ws_get)
    websocket_api.async_register_command(hass, ws_status)
    websocket_api.async_register_command(hass, ws_save)
    websocket_api.async_register_command(hass, ws_reorder)
    websocket_api.async_register_command(hass, ws_delete)


def _manager(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> Manager | None:
    if (manager := hass.data.get(DOMAIN)) is None:
        connection.send_error(msg["id"], "not_loaded", "Integration is not loaded")
    return manager


def _entity(hass: HomeAssistant, state: State) -> dict[str, Any]:
    entity = er.async_get(hass).async_get(state.entity_id)
    device = (
        dr.async_get(hass).async_get(entity.device_id)
        if entity and entity.device_id
        else None
    )
    area_id = (entity and entity.area_id) or (device and device.area_id)
    area = ar.async_get(hass).async_get_area(area_id) if area_id else None
    return {
        "id": state.entity_id,
        "name": state.name,
        "area": area.name if area else None,
        "device": device.id if device else None,
    }


def _status(manager: Manager) -> dict[str, Any]:
    """Tell for each running automation what came of its last trigger."""
    return {
        key: {"since": controller.since.isoformat(), "last": controller.last}
        for key, controller in manager.controllers.items()
    }


def _by_area(item: dict[str, Any]) -> tuple[str, str]:
    return ((item["area"] or "\uffff").lower(), item["name"].lower())


def _switches(hass: HomeAssistant) -> list[dict[str, Any]]:
    """List sockets and switches, without the settings of other devices."""
    registry = er.async_get(hass)
    found = []
    for state in hass.states.async_all("switch"):
        entity = registry.async_get(state.entity_id)
        if entity and (entity.entity_category or entity.hidden_by):
            continue
        outlet = state.attributes.get("device_class") == "outlet"
        found.append({**_entity(hass, state), "kind": "outlet" if outlet else "switch"})
    return found


def _button_area(hass: HomeAssistant, button_id: str) -> str | None:
    if not button_id.startswith("device:"):
        state = hass.states.get(button_id)
        return _entity(hass, state)["area"] if state else None
    device = dr.async_get(hass).async_get(button_id.removeprefix("device:"))
    area_id = device.area_id if device else None
    area = ar.async_get(hass).async_get_area(area_id) if area_id else None
    return area.name if area else None


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/get"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_get(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Send automations and everything the panel can offer."""
    if (manager := _manager(hass, connection, msg)) is None:
        return

    def entities(domain: str, classes: set[str] | None = None) -> list[dict[str, Any]]:
        return sorted(
            (
                _entity(hass, state)
                for state in hass.states.async_all(domain)
                if classes is None or state.attributes.get("device_class") in classes
            ),
            key=_by_area,
        )

    sunset = sunset_today(hass)
    connection.send_result(
        msg["id"],
        {
            "version": VERSION,
            "automations": manager.automations,
            "errors": {
                key: controller.error
                for key, controller in manager.controllers.items()
                if controller.error
            },
            "status": _status(manager),
            "sunset": {
                "today": sunset.today,
                "earliest": sunset.earliest,
                "latest": sunset.latest,
            },
            "devices": sorted(
                [
                    {
                        **light,
                        "kind": "light",
                        "prepares": manager.zigbee.bulb(light["id"]) is not None,
                    }
                    for light in entities("light")
                ]
                + _switches(hass),
                key=_by_area,
            ),
            "motion": entities("binary_sensor", MOTION_CLASSES),
            "lux": entities("sensor", {"illuminance"}),
            "scenes": entities("scene"),
            "buttons": [
                {**button, "area": _button_area(hass, button["id"])}
                for button in await async_list_buttons(hass)
            ],
        },
    )


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/status"})
@websocket_api.require_admin
@callback
def ws_status(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Send only what changes while the panel is open."""
    if manager := _manager(hass, connection, msg):
        connection.send_result(msg["id"], _status(manager))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/save",
        vol.Required("automation"): dict,
        vol.Optional("index"): vol.All(int, vol.Range(min=0)),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_save(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Add or replace an automation."""
    if (manager := _manager(hass, connection, msg)) is None:
        return
    try:
        config = validate(msg["automation"])
    except vol.Invalid as err:
        connection.send_error(msg["id"], "invalid_format", str(err))
        return
    # Switching a stored automation off and on must work even when its scenes
    # only overlap at this time of year.
    stored = next((a for a in manager.automations if a["id"] == config["id"]), None)
    if (stored is None or stored["scenes"] != config["scenes"]) and overlaps(
        config["scenes"], sunset_today(hass)
    ):
        connection.send_error(msg["id"], "overlap", "Scenes overlap")
        return
    await manager.async_put(config, msg.get("index"))
    connection.send_result(msg["id"], config)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/reorder",
        vol.Required("order"): [str],
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_reorder(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Keep the automations in this order of ids."""
    if (manager := _manager(hass, connection, msg)) is None:
        return
    await manager.async_reorder(msg["order"])
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/delete",
        vol.Required("automation_id"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_delete(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Delete an automation."""
    if (manager := _manager(hass, connection, msg)) is None:
        return
    await manager.async_delete(msg["automation_id"])
    connection.send_result(msg["id"])
