"""Find buttons and listen to their presses."""

from __future__ import annotations

from collections.abc import Callable
import json
import logging
from typing import Any

from homeassistant.components.device_automation import (
    DeviceAutomationType,
    async_get_device_automations,
)
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.trigger import (
    async_initialize_triggers,
    async_validate_trigger_config,
)

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


async def async_list_buttons(hass: HomeAssistant) -> list[dict[str, Any]]:
    """List devices with press triggers and event entities."""
    registry = dr.async_get(hass)
    buttons = []
    found = await async_get_device_automations(hass, DeviceAutomationType.TRIGGER)
    for device_id, triggers in found.items():
        # Triggers tied to an entity describe states, not presses.
        signals = [
            {
                "key": json.dumps(
                    {key: trigger[key] for key in sorted(trigger) if key != "metadata"}
                ),
                "name": " ".join(
                    str(trigger[key]) for key in ("type", "subtype") if trigger.get(key)
                ).removeprefix("action "),
            }
            for trigger in triggers
            if "entity_id" not in trigger
        ]
        if signals and (device := registry.async_get(device_id)):
            buttons.append(
                {
                    "id": f"device:{device_id}",
                    "name": device.name_by_user or device.name or device_id,
                    "signals": signals,
                }
            )
    buttons.extend(
        {
            "id": state.entity_id,
            "name": state.name,
            "signals": [
                {"key": event_type, "name": event_type}
                for event_type in state.attributes.get("event_types") or []
            ],
        }
        for state in hass.states.async_all("event")
    )
    return sorted(buttons, key=lambda button: button["name"].lower())


async def async_listen(
    hass: HomeAssistant,
    button: dict[str, Any],
    name: str,
    pressed: Callable[[str], None],
) -> list[CALLBACK_TYPE]:
    """Call pressed(action) for every configured press."""
    source = button["source"]
    actions = {
        press["signal"]: press["action"]
        for press in button["press"].values()
        if press["signal"] and press["action"] != "none"
    }

    if not source.startswith("device:"):

        @callback
        def changed(event: Event[EventStateChangedData]) -> None:
            old, new = event.data["old_state"], event.data["new_state"]
            if (
                old is None
                or new is None
                or old.state == new.state
                or old.state == STATE_UNAVAILABLE
                or new.state in (STATE_UNAVAILABLE, STATE_UNKNOWN)
            ):
                return
            if action := actions.get(new.attributes.get("event_type")):
                pressed(action)

        return [async_track_state_change_event(hass, [source], changed)]

    unsubs = []
    for signal, action in actions.items():

        async def triggered(
            variables: dict[str, Any], context: Any = None, action: str = action
        ) -> None:
            pressed(action)

        config = await async_validate_trigger_config(hass, [json.loads(signal)])
        unsub = await async_initialize_triggers(
            hass, config, triggered, DOMAIN, name, _LOGGER.log
        )
        if unsub:
            unsubs.append(unsub)
    return unsubs
