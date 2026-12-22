"""Prepare the colour of Zigbee2MQTT bulbs while they are switched off.

Zigbee2MQTT lists what every device can do in the retained bridge/devices
message. Bulbs with the color_options.execute_if_off setting accept a new
colour while off, so they come on in the right colour straight away.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import json
import logging
from typing import Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er

_LOGGER = logging.getLogger(__name__)


@dataclass
class Bulb:
    """A bulb that accepts a colour while off."""

    topic: str
    color: bool
    color_temp: bool
    enabled: bool = False


def _features(exposes: list[Any]) -> list[dict[str, Any]]:
    found = []
    for item in exposes:
        if isinstance(item, dict):
            found.append(item)
            found.extend(_features(item.get("features") or []))
    return found


def parse_devices(base: str, payload: str | bytes) -> dict[str, Bulb]:
    """Return the capable bulbs by IEEE address."""
    bulbs = {}
    for device in json.loads(payload):
        features = _features((device.get("definition") or {}).get("exposes") or [])
        names = {feature.get("name") for feature in features}
        if "execute_if_off" in names:
            bulbs[device["ieee_address"]] = Bulb(
                topic=f"{base}/{device['friendly_name']}/set",
                color=bool(names & {"color_xy", "color_hs"}),
                color_temp="color_temp" in names,
            )
    return bulbs


class Zigbee2Mqtt:
    """Keep track of capable bulbs and send them colours."""

    def __init__(self, hass: HomeAssistant, updated: Callable[[], None]) -> None:
        """Initialize. updated() is called when the known bulbs change."""
        self._updated = updated
        self._hass = hass
        self._bulbs: dict[str, dict[str, Bulb]] = {}
        self._unsub: CALLBACK_TYPE | None = None

    async def async_start(self) -> None:
        """Subscribe to device lists if MQTT is in use."""
        if "mqtt" not in self._hass.config.components:
            return
        from homeassistant.components import mqtt

        if not await mqtt.async_wait_for_mqtt_client(self._hass):
            return

        @callback
        def received(message: Any) -> None:
            base = message.topic.removesuffix("/bridge/devices")
            try:
                bulbs = parse_devices(base, message.payload)
            except (AttributeError, KeyError, TypeError, ValueError):
                _LOGGER.warning("Unexpected Zigbee2MQTT device list on %s", base)
                return
            for ieee, known in self._bulbs.get(base, {}).items():
                if ieee in bulbs:
                    bulbs[ieee].enabled = known.enabled
            self._bulbs[base] = bulbs
            self._updated()

        self._unsub = await mqtt.async_subscribe(
            self._hass, "+/bridge/devices", received
        )

    @callback
    def async_stop(self) -> None:
        """Stop listening."""
        if self._unsub:
            self._unsub()
            self._unsub = None

    def bulb(self, entity_id: str) -> Bulb | None:
        """Return the capable bulb behind a light entity."""
        entity = er.async_get(self._hass).async_get(entity_id)
        if not entity or not entity.device_id:
            return None
        device = dr.async_get(self._hass).async_get(entity.device_id)
        if not device:
            return None
        for domain, identifier, *_ in device.identifiers:
            if domain == "mqtt" and identifier.startswith("zigbee2mqtt_"):
                ieee = identifier.removeprefix("zigbee2mqtt_")
                for bulbs in self._bulbs.values():
                    if ieee in bulbs:
                        return bulbs[ieee]
        return None

    async def async_prepare(self, entity_id: str, color: str) -> bool:
        """Give an unlit bulb its next colour. Return whether it was sent."""
        bulb = self.bulb(entity_id)
        if not bulb:
            return False
        if color.startswith("k:"):
            if not bulb.color_temp:
                return False
            payload: dict[str, Any] = {"color_temp": round(1_000_000 / int(color[2:]))}
        elif bulb.color:
            payload = {"color": {"hex": color}}
        else:
            return False

        from homeassistant.components import mqtt

        if not bulb.enabled:
            await mqtt.async_publish(
                self._hass,
                bulb.topic,
                json.dumps({"color_options": {"execute_if_off": True}}),
            )
            bulb.enabled = True
        await mqtt.async_publish(self._hass, bulb.topic, json.dumps(payload))
        return True
