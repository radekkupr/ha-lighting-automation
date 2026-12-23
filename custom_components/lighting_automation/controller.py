"""Run one automation."""

from __future__ import annotations

import asyncio
from datetime import datetime
import logging
import time
from typing import Any

from homeassistant.components.light import (
    ATTR_COLOR_MODE,
    ATTR_SUPPORTED_COLOR_MODES,
    ColorMode,
    color_supported,
)
from homeassistant.const import (
    ATTR_ENTITY_ID,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_change,
)
from homeassistant.util import dt as dt_util

from .buttons import async_listen
from .const import (
    COMMAND_WINDOW,
    PREPARE_DELAY,
    SOFT_START_BRIGHTNESS,
    SOFT_START_DELAY,
    SOFT_START_TRANSITION,
)
from .schedule import active_scene
from .sun import sunset_today
from .zigbee2mqtt import Zigbee2Mqtt

_LOGGER = logging.getLogger(__name__)


def _is_switch(entity_id: str) -> bool:
    return entity_id.startswith("switch.")


def _color_params(color: str, state: State) -> dict[str, Any]:
    """Return the color part of a light.turn_on call for this light."""
    if not color.startswith("k:"):
        return {"rgb_color": [int(color[i : i + 2], 16) for i in (1, 3, 5)]}
    kelvin = int(color[2:])
    low = state.attributes.get("min_color_temp_kelvin")
    high = state.attributes.get("max_color_temp_kelvin")
    if low and high:
        kelvin = min(max(kelvin, low), high)
    return {"color_temp_kelvin": kelvin}


def _has_color(state: State) -> bool:
    modes = state.attributes.get(ATTR_SUPPORTED_COLOR_MODES) or []
    return ColorMode.COLOR_TEMP in modes or color_supported(modes)


def _shown_color(state: State) -> Any:
    attributes = state.attributes
    return (
        attributes.get(ATTR_COLOR_MODE),
        attributes.get("color_temp_kelvin"),
        attributes.get("xy_color"),
    )


class Controller:
    """Listen to the triggers of one automation and drive its devices.

    The names speak of lights, but sockets and switches take part in everything
    except brightness and colour.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        zigbee: Zigbee2Mqtt,
        manual: set[str] | None = None,
    ) -> None:
        """Initialize. Lights lit by hand are remembered across an edit."""
        self.hass = hass
        self.config = config
        self.error: str | None = None
        self.since = dt_util.utcnow()
        # What came of the last trigger, shown in the panel.
        self.last: dict[str, Any] | None = None
        # Lit lights that a person switched on; None until known.
        self.manual = manual
        self._zigbee = zigbee
        self._scene: int | None = None
        # Scene chosen by the "next" action until the next period or switch-off.
        self._override: int | None = None
        self._active: dict[str, bool] = {}
        # Colour each unlit bulb is known to come on with.
        self._ready: dict[str, str] = {}
        # Lights that were told to come on but may not have reported it yet.
        self._starting: set[str] = set()
        # Lights told to go off that have not reported it yet.
        self._stopping: set[str] = set()
        # Until when a change of a light is taken for the result of our command.
        self._commanded: dict[str, float] = {}
        self._generation = 0
        self._timer: CALLBACK_TYPE | None = None
        self._prepare_timer: CALLBACK_TYPE | None = None
        self._unsubs: list[CALLBACK_TYPE] = []
        self._tasks: set[asyncio.Task[None]] = set()

    # Life cycle

    async def async_start(self, saved: bool = False) -> None:
        """Start listening.

        After a person saved the automation, motion that is already going on
        counts at once. Otherwise somebody setting it up in the room would see
        nothing happen until they left and came back.
        """
        motion = self.config["motion"]
        self._scene = self._scene_now()
        if motion["sensors"]:
            self._active = {
                sensor: self.hass.states.is_state(sensor, STATE_ON)
                for sensor in motion["sensors"]
            }
            self._unsubs.append(
                async_track_state_change_event(
                    self.hass, motion["sensors"], self._motion_changed
                )
            )
            self._unsubs += [
                self._zigbee.async_watch(sensor, self._motion_repeated)
                for sensor in motion["sensors"]
            ]
        self._unsubs.append(
            async_track_state_change_event(
                self.hass, self.config["devices"], self._light_changed
            )
        )
        self._unsubs.append(
            async_track_time_change(self.hass, self._minute_changed, second=0)
        )
        for button in self.config["buttons"]:
            try:
                self._unsubs += await async_listen(
                    self.hass, button, self.config["name"], self._pressed
                )
            except Exception as err:
                self.error = "button"
                _LOGGER.warning(
                    "%s: cannot listen to the button: %s", self.config["name"], err
                )
        lit = set(self._lit())
        self.manual = lit if self.manual is None else self.manual & lit
        if lit and not any(self._active.values()):
            self._start_timer()
        if saved and any(self._active.values()):
            self._motion_detected()
        self.async_schedule_prepare()

    @callback
    def async_stop(self) -> None:
        """Stop listening; lights stay as they are."""
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        self._cancel_timer()
        if self._prepare_timer:
            self._prepare_timer()
            self._prepare_timer = None
        for task in self._tasks:
            task.cancel()

    # State

    def _lit(self) -> list[str]:
        return [
            light
            for light in self.config["devices"]
            if self.hass.states.is_state(light, STATE_ON)
        ]

    def _unlit(self) -> list[str]:
        return [
            light
            for light in self.config["devices"]
            if light not in self._starting
            and (
                light in self._stopping
                # Zigbee2MQTT lights are unknown until they report for the first time.
                or self.hass.states.is_state(light, STATE_OFF)
                or self.hass.states.is_state(light, STATE_UNKNOWN)
            )
        ]

    def _scene_now(self) -> int | None:
        now = dt_util.now()
        return active_scene(
            self.config["scenes"], now.hour * 60 + now.minute, sunset_today(self.hass)
        )

    def _look(self) -> dict[str, Any] | None:
        """Return the scene to show now."""
        index = self._override if self._override is not None else self._scene
        return None if index is None else self.config["scenes"][index]

    def _run(self, coro: Any) -> None:
        task = self.hass.async_create_task(
            coro, f"lighting_automation {self.config['name']}"
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # Triggers

    @callback
    def _motion_changed(self, event: Event[EventStateChangedData]) -> None:
        sensor, new = event.data["entity_id"], event.data["new_state"]
        active = new is not None and new.state == STATE_ON
        if self._active.get(sensor) == active:
            return
        self._active[sensor] = active
        motion = self.config["motion"]

        if active:
            self._cancel_timer()
            self._motion_detected()
        elif motion["off_mode"] == "any" or not any(self._active.values()):
            self._start_timer()

    @callback
    def _motion_repeated(self, sensor: str) -> None:
        """Handle motion reported by a sensor that has not been clear since.

        That matters only when the light went off meanwhile, by hand or because
        the sensor never reported that it was clear.
        """
        if self._active.get(sensor) and self._unlit():
            self._cancel_timer()
            self._motion_detected()

    @callback
    def _motion_detected(self) -> None:
        """Switch on if all conditions are met and remember the outcome."""
        motion = self.config["motion"]
        self._scene = self._scene_now()
        look = self._look()
        unlit = self._unlit()
        if motion["on_mode"] == "all" and not all(self._active.values()):
            self._note("waiting")
        elif not self._light_level_ok():
            self._note("lux", self.hass.states.get(motion["lux"]["sensor"]).state)
        elif look is None:
            self._note("no_scene")
        elif unlit:
            self._note("on")
            self._run(self._turn_on(unlit, look))
        elif self._lit() or self._starting:
            self._note("already_on")
        else:
            self._note("unavailable")

    def _note(self, result: str, value: str | None = None) -> None:
        self.last = {
            "at": dt_util.utcnow().isoformat(),
            "result": result,
            "value": value,
        }

    def _light_level_ok(self) -> bool:
        lux = self.config["motion"]["lux"]
        if not lux["enabled"]:
            return True
        state = self.hass.states.get(lux["sensor"])
        try:
            return lux["min"] <= float(state.state) <= lux["max"]
        except (AttributeError, ValueError):
            # Without a reading, light is safer than darkness.
            return True

    @callback
    def _pressed(self, action: str) -> None:
        self._note("button")
        lit = self._lit()
        if action == "toggle":
            action = "off" if lit else "on"
        if action == "off":
            self._run(self._turn_off(self.config["devices"]))
            return
        self._scene = self._scene_now()
        if action == "next":
            count = len(self.config["scenes"])
            shown = self._override if self._override is not None else self._scene
            if lit:
                self._override = 0 if shown is None else (shown + 1) % count
        self.manual.update(self.config["devices"])
        self._generation += 1
        look = self._look() or {**self.config["button_look"], "scene": None}
        self._run(self._turn_on(self.config["devices"], look))
        self._cancel_timer()
        if not any(self._active.values()):
            self._start_timer()

    @callback
    def _light_changed(self, event: Event[EventStateChangedData]) -> None:
        light = event.data["entity_id"]
        old, new = event.data["old_state"], event.data["new_state"]
        ours = time.monotonic() < self._commanded.get(light, 0)
        was = old.state if old else None
        now = new.state if new else None

        if now == STATE_ON and was == STATE_ON:
            if not ours and _shown_color(old) != _shown_color(new):
                self._ready.pop(light, None)
            return
        if now in (None, STATE_UNAVAILABLE, STATE_UNKNOWN):
            self._ready.pop(light, None)
        if now == STATE_ON:
            if not ours:
                self._ready.pop(light, None)
                self.manual.add(light)
                if self.config["off_manual"] and not any(self._active.values()):
                    self._start_timer()
        elif was == STATE_ON:
            if light in self._stopping:
                # A command to come on again may already be under way.
                self._stopping.discard(light)
            else:
                self._commanded.pop(light, None)
            if light not in self._commanded:
                self.manual.discard(light)
            if not self._lit() and not self._starting:
                self._override = None
                self._cancel_timer()
        if now == STATE_OFF:
            self.async_schedule_prepare()

    @callback
    def _minute_changed(self, _now: datetime) -> None:
        scene = self._scene_now()
        if scene == self._scene:
            return
        self._scene = scene
        self._override = None
        if (look := self._look()) is None:
            return
        if lit := {*self._lit(), *self._starting}:
            self._run(self._change(sorted(lit), look))
        self.async_schedule_prepare()

    # Switching off

    @callback
    def _start_timer(self) -> None:
        self._cancel_timer()

        @callback
        def expired(_now: datetime) -> None:
            self._timer = None
            keep = set() if self.config["off_manual"] else self.manual
            now = time.monotonic()
            lights = [
                light
                for light in self.config["devices"]
                if light not in keep
                and (
                    self.hass.states.is_state(light, STATE_ON)
                    or now < self._commanded.get(light, 0)
                )
            ]
            if lights:
                self._run(self._turn_off(lights))

        self._timer = async_call_later(self.hass, self.config["delay"] * 60, expired)

    @callback
    def _cancel_timer(self) -> None:
        if self._timer:
            self._timer()
            self._timer = None

    async def _turn_off(self, lights: list[str]) -> None:
        self._generation += 1
        self._cancel_timer()
        for light in lights:
            self._commanded.pop(light, None)
        self._stopping.update(
            light for light in lights if self.hass.states.is_state(light, STATE_ON)
        )
        by_domain = {
            "light": [light for light in lights if not _is_switch(light)],
            "switch": [light for light in lights if _is_switch(light)],
        }
        await asyncio.gather(
            *(
                self._call(domain, "turn_off", {ATTR_ENTITY_ID: ids})
                for domain, ids in by_domain.items()
                if ids
            )
        )

    # Switching on

    async def _turn_on(self, lights: list[str], look: dict[str, Any]) -> None:
        """Switch lights on without showing the colour they had before."""
        until = time.monotonic() + COMMAND_WINDOW
        targets = self.config["devices"] if look["scene"] else lights
        self._commanded.update(dict.fromkeys(targets, until))
        if look["scene"]:
            for light in targets:
                self._ready.pop(light, None)
            await self._call("scene", "turn_on", {ATTR_ENTITY_ID: look["scene"]})
            # The scene may leave out the sockets chosen here, or store them as
            # off; the automation still switches them on.
            if switches := [light for light in lights if _is_switch(light)]:
                await self._call("switch", "turn_on", {ATTR_ENTITY_ID: switches})
            return
        self._starting.update(lights)
        try:
            await asyncio.gather(
                *(
                    self._turn_on_light(light, look, self._generation)
                    for light in lights
                )
            )
        finally:
            self._starting.difference_update(lights)

    async def _turn_on_light(
        self, light: str, look: dict[str, Any], generation: int
    ) -> None:
        state = self.hass.states.get(light)
        if state is None or state.state == STATE_UNAVAILABLE:
            return
        if _is_switch(light):
            await self._call("switch", "turn_on", {ATTR_ENTITY_ID: light})
            return
        color = look["color"]
        data = {
            ATTR_ENTITY_ID: light,
            "brightness": max(1, round(look["brightness"] * 2.55)),
            "transition": 0,
        }
        if _has_color(state):
            data |= _color_params(color, state)
            if (
                state.state in (STATE_OFF, STATE_UNKNOWN)
                and self._ready.get(light) != color
                and data["brightness"] > SOFT_START_BRIGHTNESS
            ):
                await self._call(
                    "light", "turn_on", {**data, "brightness": SOFT_START_BRIGHTNESS}
                )
                await asyncio.sleep(SOFT_START_DELAY)
                if generation != self._generation:
                    return
                data["transition"] = SOFT_START_TRANSITION
            self._ready[light] = color
        await self._call("light", "turn_on", data)

    async def _change(self, lights: list[str], look: dict[str, Any]) -> None:
        """Move lit lights to another scene."""
        lights = [light for light in lights if not _is_switch(light)]
        if not lights:
            return
        self._generation += 1
        fade = self.config["fade"]
        until = time.monotonic() + COMMAND_WINDOW + fade
        self._commanded.update(dict.fromkeys(lights, until))
        if look["scene"]:
            for light in lights:
                self._ready.pop(light, None)
            await self._call(
                "scene",
                "turn_on",
                {ATTR_ENTITY_ID: look["scene"], "transition": fade},
            )
            return
        for light in lights:
            state = self.hass.states.get(light)
            data = {
                ATTR_ENTITY_ID: light,
                "brightness": max(1, round(look["brightness"] * 2.55)),
                "transition": fade,
            }
            if state and _has_color(state):
                data |= _color_params(look["color"], state)
                self._ready[light] = look["color"]
            await self._call("light", "turn_on", data)

    async def _call(self, domain: str, service: str, data: dict[str, Any]) -> None:
        try:
            await self.hass.services.async_call(domain, service, data, blocking=True)
        except Exception as err:
            self._note("failed", str(err))
            _LOGGER.warning("%s: %s failed: %s", self.config["name"], service, err)

    # Preparing the colour of unlit bulbs

    @callback
    def async_schedule_prepare(self) -> None:
        if self._prepare_timer:
            self._prepare_timer()

        @callback
        def prepare(_now: datetime) -> None:
            self._prepare_timer = None
            self._run(self._prepare())

        self._prepare_timer = async_call_later(self.hass, PREPARE_DELAY, prepare)

    async def _prepare(self) -> None:
        look = self._look()
        if look is None and self.config["buttons"]:
            look = {**self.config["button_look"], "scene": None}
        if look is None or look["scene"]:
            return
        for light in self._unlit():
            if _is_switch(light) or self._ready.get(light) == look["color"]:
                continue
            state = self.hass.states.get(light)
            color = look["color"]
            if color.startswith("k:"):
                kelvin = _color_params(color, state)["color_temp_kelvin"]
                sent = await self._zigbee.async_prepare(light, f"k:{kelvin}")
            else:
                sent = await self._zigbee.async_prepare(light, color)
            if sent:
                self._ready[light] = color
