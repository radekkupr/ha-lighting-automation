"""What Home Assistant does not pass on about Zigbee2MQTT devices.

Preparing the colour of bulbs while they are switched off:

Zigbee2MQTT lists what every device can do in the retained bridge/devices
message. Bulbs with the color_options.execute_if_off setting accept a new
colour while off, so they come on in the right colour straight away.

Repeated motion: a sensor that still counts as active reports further motion
with the same message. The state in Home Assistant does not change by that, so
the messages are followed here.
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

# Parts of a message that may differ although the sensor saw the same.
_INCIDENTAL = {"device", "last_seen", "linkquality", "update", "update_available"}


@dataclass
class Bulb:
    """A bulb that accepts a colour while off."""

    topic: str
    color: bool
    color_temp: bool
    enabled: bool = False


class Watch:
    """Follow the messages of one motion sensor."""

    def __init__(self, sensor: str, repeated: Callable[[str], None]) -> None:
        """Initialize. repeated() is called when motion is reported again."""
        self.sensor = sensor
        self.topic: str | None = None
        self.unsub: CALLBACK_TYPE | None = None
        self._property = ""
        self._repeated = repeated
        self._last: dict[str, Any] | None = None

    def follow(self, topic: str, key: str) -> None:
        """Expect messages on this topic, with the motion under this key."""
        self.topic, self._property, self._last = topic, key, None

    @callback
    def received(self, message: Any) -> None:
        """Tell repeated motion from a message about something else."""
        try:
            payload = json.loads(message.payload)
            seen = {k: v for k, v in payload.items() if k not in _INCIDENTAL}
        except (AttributeError, ValueError):
            return
        last, self._last = self._last, seen
        if not message.retain and seen == last and seen.get(self._property) is True:
            self._repeated(self.sensor)

    @callback
    def stop(self) -> None:
        """Stop following."""
        self.topic = None
        if self.unsub:
            self.unsub()
            self.unsub = None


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
        self._names: dict[str, dict[str, str]] = {}
        self._watches: list[Watch] = []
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
                names = {
                    device["ieee_address"]: device["friendly_name"]
                    for device in json.loads(message.payload)
                }
            except (AttributeError, KeyError, TypeError, ValueError):
                _LOGGER.warning("Unexpected Zigbee2MQTT device list on %s", base)
                return
            for ieee, known in self._bulbs.get(base, {}).items():
                if ieee in bulbs:
                    bulbs[ieee].enabled = known.enabled
            self._bulbs[base] = bulbs
            self._names[base] = names
            for watch in self._watches:
                self._follow(watch)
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

    @callback
    def async_watch(
        self, sensor: str, repeated: Callable[[str], None]
    ) -> CALLBACK_TYPE:
        """Call repeated() when the sensor reports motion while already active."""
        watch = Watch(sensor, repeated)
        self._watches.append(watch)
        self._follow(watch)

        @callback
        def unsub() -> None:
            self._watches.remove(watch)
            watch.stop()

        return unsub

    @callback
    def _follow(self, watch: Watch) -> None:
        """Subscribe to the messages of the sensor once its name is known."""
        entity = er.async_get(self._hass).async_get(watch.sensor)
        if not entity or entity.platform != "mqtt":
            return
        # Zigbee2MQTT names its entities address_property_base.
        ieee, _, rest = entity.unique_id.partition("_")
        for base, names in self._names.items():
            if ieee not in names or not rest.endswith(f"_{base}"):
                continue
            topic = f"{base}/{names[ieee]}"
            if topic != watch.topic:
                watch.stop()
                watch.follow(topic, rest.removesuffix(f"_{base}"))
                self._hass.async_create_task(self._async_subscribe(watch, topic))
            return

    async def _async_subscribe(self, watch: Watch, topic: str) -> None:
        from homeassistant.components import mqtt

        unsub = await mqtt.async_subscribe(self._hass, topic, watch.received)
        if watch.topic == topic and not watch.unsub:
            watch.unsub = unsub
        else:
            unsub()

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
