"""Behaviour of a running automation, seen through the calls to the lights."""

from datetime import timedelta
import json

from homeassistant.components.light import ColorMode
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_mqtt_message,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.lighting_automation import controller as controller_module
from custom_components.lighting_automation.const import DOMAIN

from .common import automation, button, scene

M1, M2 = "binary_sensor.m1", "binary_sensor.m2"
COLOR = {
    "supported_color_modes": [ColorMode.COLOR_TEMP, ColorMode.XY],
    "min_color_temp_kelvin": 2200,
    "max_color_temp_kelvin": 6500,
}


class World:
    """Fake lights and a socket that report what they were told."""

    def __init__(self, hass, freezer) -> None:
        self.hass, self.freezer = hass, freezer
        self.calls = []
        for light in ("light.a", "light.b"):
            hass.states.async_set(light, "off", COLOR)
        hass.states.async_set("switch.a", "off")
        for sensor in (M1, M2):
            hass.states.async_set(sensor, "off")

        async def handle(call) -> None:
            self.calls.append((call.service, dict(call.data)))
            ids = call.data["entity_id"]
            for light in [ids] if isinstance(ids, str) else ids:
                state = "on" if call.service == "turn_on" else "off"
                hass.states.async_set(light, state, COLOR if light[0] == "l" else {})

        for domain in ("light", "switch"):
            for service in ("turn_on", "turn_off"):
                hass.services.async_register(domain, service, handle)

    async def start(self, config) -> None:
        entry = MockConfigEntry(domain=DOMAIN)
        entry.add_to_hass(self.hass)
        assert await self.hass.config_entries.async_setup(entry.entry_id)
        await self.hass.async_block_till_done()
        self.manager = self.hass.data[DOMAIN]
        await self.manager.async_put(config)
        await self.hass.async_block_till_done()

    async def set(self, entity_id, state, **attributes) -> None:
        self.hass.states.async_set(entity_id, state, attributes or None)
        await self.hass.async_block_till_done()

    async def press(self, event_type) -> None:
        self.freezer.tick(1)
        await self.set(
            "event.button", dt_util.utcnow().isoformat(), event_type=event_type
        )

    async def wait(self, seconds) -> None:
        self.freezer.tick(timedelta(seconds=seconds))
        async_fire_time_changed(self.hass)
        await self.hass.async_block_till_done()

    def lit(self) -> list[str]:
        return [
            light[-1]
            for light in ("light.a", "light.b")
            if self.hass.states.is_state(light, "on")
        ]

    def take(self) -> list:
        calls, self.calls = self.calls, []
        return calls


@pytest.fixture
async def world(hass: HomeAssistant, freezer, monkeypatch) -> World:
    """Noon in Prague with an event entity as a button."""
    monkeypatch.setattr(controller_module, "SOFT_START_DELAY", 0)
    await hass.config.async_set_time_zone("Europe/Prague")
    hass.config.latitude, hass.config.longitude = 50.08, 14.43
    freezer.move_to("2026-12-22 12:00:00+01:00")
    hass.states.async_set("event.button", "2026-01-01T00:00:00", {})
    return World(hass, freezer)


def with_button(**changes):
    """Return an automation with the event entity as its button."""
    return automation(buttons=[button()], **changes)


async def test_any_sensor_on_all_off(world: World) -> None:
    """One sensor is enough to switch on, both must be clear to switch off."""
    await world.start(automation())
    await world.set(M1, "on")
    assert world.lit() == ["a", "b"]
    await world.set(M2, "on")
    await world.set(M1, "off")
    await world.wait(600)
    assert world.lit()
    await world.set(M2, "off")
    await world.wait(119)
    assert world.lit()
    await world.wait(2)
    assert not world.lit()


async def test_all_sensors_on_any_off(world: World) -> None:
    """Both sensors are needed; one going clear is enough to switch off."""
    await world.start(automation(motion__on_mode="all", motion__off_mode="any"))
    await world.set(M1, "on")
    assert not world.lit()
    await world.set(M2, "on")
    assert world.lit()
    await world.set(M1, "off")
    await world.wait(121)
    assert not world.lit()


async def test_new_motion_restarts_the_delay(world: World) -> None:
    """Motion during the delay keeps the light on."""
    await world.start(automation())
    await world.set(M1, "on")
    await world.set(M1, "off")
    await world.wait(100)
    await world.set(M1, "on")
    await world.wait(100)
    await world.set(M1, "off")
    await world.wait(100)
    assert world.lit()
    await world.wait(30)
    assert not world.lit()


@pytest.mark.parametrize(
    ("lux", "lit"), [("10", True), ("50", True), ("51", False), ("unavailable", True)]
)
async def test_illuminance(world: World, lux, lit) -> None:
    """Motion only switches on within the range."""
    world.hass.states.async_set("sensor.lux", lux)
    condition = {"enabled": True, "sensor": "sensor.lux", "min": 0, "max": 50}
    await world.start(automation(motion__lux=condition))
    await world.set(M1, "on")
    assert bool(world.lit()) is lit


async def test_no_scene_no_light(world: World) -> None:
    """Outside all scenes motion does nothing."""
    await world.start(automation(scenes=[scene("Evening", "sunset", "22:00")]))
    await world.set(M1, "on")
    assert not world.calls


async def test_light_without_a_state_yet(world: World) -> None:
    """A light that has not reported since the restart is switched on."""
    world.hass.states.async_set("light.a", "unknown", COLOR)
    await world.start(automation(devices=["light.a"]))
    await world.set(M1, "on")
    assert world.lit() == ["a"]


async def test_saved_during_motion(world: World) -> None:
    """Motion going on while the automation is saved counts, but not at start."""
    await world.set(M1, "on")
    await world.start(automation())
    assert world.lit() == ["a", "b"]
    await world.manager._async_restart(automation())
    world.take()
    for light in ("light.a", "light.b"):
        await world.set(light, "off", **COLOR)
    await world.manager._async_restart(automation())
    await world.hass.async_block_till_done()
    assert not world.take()


@pytest.mark.parametrize(
    ("changes", "before", "result", "value"),
    [
        ({}, {}, "on", None),
        ({}, {"light.a": "on", "light.b": "on"}, "already_on", None),
        ({}, {"light.a": "unavailable", "light.b": "unavailable"}, "unavailable", None),
        ({"motion__on_mode": "all"}, {}, "waiting", None),
        ({"scenes": [scene("Evening", "18:00", "22:00")]}, {}, "no_scene", None),
        (
            {
                "motion__lux": {
                    "enabled": True,
                    "sensor": "sensor.lux",
                    "min": 0,
                    "max": 50,
                }
            },
            {"sensor.lux": "80"},
            "lux",
            "80",
        ),
    ],
)
async def test_outcome(world: World, changes, before, result, value) -> None:
    """The panel can tell why motion did not switch anything on."""
    config = automation(**changes)
    for entity_id, state in before.items():
        world.hass.states.async_set(entity_id, state, COLOR)
    await world.start(config)
    await world.set(M1, "on")
    last = world.manager.controllers[config["id"]].last
    assert (last["result"], last["value"]) == (result, value)


async def test_motion_after_manual_off(world: World) -> None:
    """The next motion switches on again."""
    await world.start(automation())
    await world.set(M1, "on")
    await world.set("light.a", "off", **COLOR)
    await world.set("light.b", "off", **COLOR)
    await world.set(M1, "off")
    await world.set(M1, "on")
    assert world.lit() == ["a", "b"]


@pytest.mark.parametrize("off_manual", [True, False])
async def test_manual_on(world: World, off_manual) -> None:
    """Whether a light switched on by hand goes off is a setting."""
    await world.start(automation(off_manual=off_manual))
    await world.set("light.a", "on", **COLOR)
    await world.set(M1, "on")
    await world.set(M1, "off")
    await world.wait(125)
    assert bool(world.lit()) is not off_manual


async def test_manual_on_beside_automatic(world: World) -> None:
    """A light relit by hand stays on while the automatic one goes off."""
    await world.start(automation(off_manual=False))
    await world.set(M1, "on")
    await world.set("light.a", "off", **COLOR)
    await world.set("light.a", "on", **COLOR)
    await world.set(M1, "off")
    await world.wait(121)
    assert world.lit() == ["a"]


async def test_motion_while_switching_off(world: World) -> None:
    """Motion counts even if the bulb has not reported going off yet."""
    await world.start(automation(devices=["light.a"]))
    await world.set(M1, "on")
    await world.set(M1, "off")
    async_mock_service(world.hass, "light", "turn_off")
    await world.wait(121)
    world.take()
    await world.set(M1, "on")
    assert [call[0] for call in world.take()] == ["turn_on"]


async def test_adjusted_color_is_not_trusted(world: World) -> None:
    """A colour changed by hand is corrected again at the next start."""
    await world.start(automation(devices=["light.a"]))
    await world.set(M1, "on")
    await world.wait(11)
    await world.set("light.a", "on", **COLOR, color_temp_kelvin=6500)
    await world.set("light.a", "off", **COLOR)
    await world.set(M1, "off")
    world.take()
    await world.set(M1, "on")
    assert [call[1]["brightness"] for call in world.take()] == [5, 255]


async def test_no_flash_of_previous_color(world: World) -> None:
    """An unknown colour is corrected while dim; a known one comes on at once."""
    await world.start(automation(devices=["light.a"]))
    await world.set(M1, "on")
    first, second = world.take()
    assert first[1]["brightness"] == 5
    assert first[1]["color_temp_kelvin"] == 4000
    assert second[1]["brightness"] == 255
    await world.set(M1, "off")
    await world.wait(121)
    world.take()
    await world.set(M1, "on")
    assert [call[1]["brightness"] for call in world.take()] == [255]


async def test_two_sensors_at_once_do_not_leave_the_light_dim(world: World) -> None:
    """A second sensor during the dimmed step must not cancel the full one."""
    await world.start(automation(devices=["light.a"]))
    world.hass.states.async_set(M1, "on")
    world.hass.states.async_set(M2, "on")
    await world.hass.async_block_till_done()
    assert [call[1]["brightness"] for call in world.take()] == [5, 255]


async def test_scene_changes_smoothly(world: World) -> None:
    """A lit light fades to the next scene; an unlit one stays off."""
    await world.start(automation(devices=["light.a"]))
    await world.set(M1, "on")
    world.take()
    world.freezer.move_to("2026-12-22 22:00:00+01:00")
    await world.wait(0)
    ((service, data),) = world.take()
    assert service == "turn_on"
    assert data["transition"] == 30
    assert data["rgb_color"] == [255, 122, 26]
    assert data["brightness"] == 38


async def test_home_assistant_scene(world: World) -> None:
    """A ready-made scene is activated as it is."""
    calls = async_mock_service(world.hass, "scene", "turn_on")
    await world.start(
        automation(scenes=[scene("Day", "07:00", "22:00", scene="scene.relax")])
    )
    await world.set(M1, "on")
    assert [call.data["entity_id"] for call in calls] == ["scene.relax"]


async def test_socket(world: World) -> None:
    """A socket is switched by motion and after the delay, nothing more."""
    await world.start(automation(devices=["switch.a"]))
    await world.set(M1, "on")
    assert world.take() == [("turn_on", {"entity_id": "switch.a"})]
    world.freezer.move_to("2026-12-22 22:00:00+01:00")
    await world.wait(0)
    assert not world.take()
    await world.set(M1, "off")
    await world.wait(121)
    assert world.take() == [("turn_off", {"entity_id": ["switch.a"]})]


async def test_socket_outside_scenes(world: World) -> None:
    """Outside the set times only the button switches a socket on."""
    await world.start(
        with_button(devices=["switch.a"], scenes=[scene("Evening", "18:00", "22:00")])
    )
    await world.set(M1, "on")
    assert not world.calls
    await world.press("single")
    assert world.hass.states.is_state("switch.a", "on")


async def test_socket_beside_light(world: World) -> None:
    """Lights and sockets go on and off together, but only lights get a look."""
    await world.start(with_button(devices=["light.a", "switch.a"]))
    await world.set(M1, "on")  # keeps the delay from running out
    await world.press("long")
    await world.press("single")
    assert world.lit() == ["a"]
    assert world.hass.states.is_state("switch.a", "on")
    world.take()
    await world.press("double")
    assert ("turn_on", {"entity_id": "switch.a"}) in world.take()
    world.freezer.move_to("2026-12-22 22:00:00+01:00")
    await world.wait(0)
    assert {data["entity_id"] for _, data in world.take()} <= {"light.a"}
    await world.press("long")
    assert not world.lit()
    assert world.hass.states.is_state("switch.a", "off")


async def test_socket_with_home_assistant_scene(world: World) -> None:
    """The socket comes on even if a ready-made scene stores it as off."""

    async def scene_on(call) -> None:
        world.hass.states.async_set("switch.a", "off")
        world.calls.append(("scene", dict(call.data)))

    world.hass.services.async_register("scene", "turn_on", scene_on)
    await world.start(
        automation(
            devices=["light.a", "switch.a"],
            scenes=[scene("Day", "07:00", "22:00", scene="scene.relax")],
        )
    )
    await world.set(M1, "on")
    assert [service for service, _ in world.take()] == ["scene", "turn_on"]
    assert world.hass.states.is_state("switch.a", "on")


async def test_button(world: World) -> None:
    """Every kind of press has its own action."""
    await world.start(with_button(devices=["light.a"]))
    await world.press("single")
    assert world.lit()
    world.take()
    await world.press("double")
    assert world.take()[-1][1]["rgb_color"] == [255, 122, 26]
    await world.press("double")
    assert world.take()[-1][1]["color_temp_kelvin"] == 4000
    await world.press("long")
    assert not world.lit()
    await world.press("single")
    await world.press("single")
    assert not world.lit()


async def test_two_buttons(world: World) -> None:
    """Several buttons can drive one automation."""
    world.hass.states.async_set("event.other", "2026-01-01T00:00:00", {})
    await world.start(automation(buttons=[button(), button("event.other")]))
    await world.press("single")
    assert world.lit()
    await world.set("event.other", "2026-12-22T12:00:00", event_type="long")
    assert not world.lit()


async def test_button_outside_scenes(world: World) -> None:
    """The button has its own colour for the time without a scene."""
    await world.start(
        with_button(devices=["light.a"], scenes=[scene("Evening", "sunset", "22:00")])
    )
    await world.press("single")
    data = world.take()[-1][1]
    assert (data["brightness"], data["color_temp_kelvin"]) == (178, 2700)


async def test_button_ignores_reconnect(world: World) -> None:
    """An event entity coming back is not a press."""
    await world.start(with_button())
    await world.set("event.button", "unavailable")
    await world.press("single")
    assert not world.calls


async def test_disable_edit_unload(world: World) -> None:
    """A disabled automation does nothing; editing keeps the delay running."""
    await world.start(automation())
    await world.manager.async_put(automation(enabled=False))
    await world.set(M1, "on")
    assert not world.calls
    await world.set(M1, "off")
    await world.manager.async_put(automation())
    await world.set(M1, "on")
    await world.set(M1, "off")
    await world.manager.async_put(automation(delay=1))
    await world.wait(61)
    assert not world.lit()
    entry = world.hass.config_entries.async_entries(DOMAIN)[0]
    assert await world.hass.config_entries.async_unload(entry.entry_id)
    world.take()
    await world.set(M1, "on")
    assert not world.calls


async def test_zigbee2mqtt(world: World, mqtt_mock) -> None:
    """Colours are prepared while off, and MQTT buttons work."""
    hass = world.hass
    entry = hass.config_entries.async_entries("mqtt")[0]
    bulb = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("mqtt", "zigbee2mqtt_0x01")}
    )
    hass.states.async_remove("light.a")
    entity = er.async_get(hass).async_get_or_create(
        "light", "mqtt", "x", suggested_object_id="a", device_id=bulb.id
    )
    assert entity.entity_id == "light.a"
    hass.states.async_set("light.a", "off", COLOR)
    async_fire_mqtt_message(
        hass,
        "homeassistant/device_automation/0x02/action_single/config",
        json.dumps(
            {
                "automation_type": "trigger",
                "type": "action",
                "subtype": "single",
                "payload": "single",
                "topic": "zigbee2mqtt/Remote/action",
                "device": {"identifiers": ["zigbee2mqtt_0x02"], "name": "Remote"},
            }
        ),
    )
    await hass.async_block_till_done()
    from custom_components.lighting_automation.buttons import async_list_buttons

    remote = next(b for b in await async_list_buttons(hass) if b["name"] == "Remote")
    assert [signal["name"] for signal in remote["signals"]] == ["single"]

    key = remote["signals"][0]["key"]
    config = automation(
        devices=["light.a"],
        buttons=[button(remote["id"], single=key, double=None, long=None)],
    )
    await world.start(config)
    assert world.manager.controllers[config["id"]].error is None
    mqtt_mock.async_publish.reset_mock()
    exposes = [
        {
            "type": "light",
            "features": [{"name": "color_xy"}, {"name": "color_temp"}],
        },
        {"name": "color_options", "features": [{"name": "execute_if_off"}]},
    ]
    async_fire_mqtt_message(
        hass,
        "zigbee2mqtt/bridge/devices",
        json.dumps(
            [
                {"ieee_address": "0x00", "friendly_name": "Coordinator"},
                {
                    "ieee_address": "0x01",
                    "friendly_name": "Bulb",
                    "definition": {"exposes": exposes},
                },
            ]
        ),
    )
    await world.wait(3)
    sent = [
        (call.args[0], json.loads(call.args[1]))
        for call in mqtt_mock.async_publish.call_args_list
    ]
    assert sent == [
        ("zigbee2mqtt/Bulb/set", {"color_options": {"execute_if_off": True}}),
        ("zigbee2mqtt/Bulb/set", {"color_temp": 250}),
    ]
    async_fire_mqtt_message(hass, "zigbee2mqtt/Remote/action", "single")
    await hass.async_block_till_done()
    assert [call[1]["brightness"] for call in world.take()] == [255]


async def test_repeated_motion(world: World, mqtt_mock) -> None:
    """Motion reported again switches on a light that went off meanwhile."""
    hass = world.hass
    hass.states.async_remove(M1)
    entity = er.async_get(hass).async_get_or_create(
        "binary_sensor",
        "mqtt",
        "0x03_occupancy_zigbee2mqtt",
        suggested_object_id="m1",
    )
    assert entity.entity_id == M1
    # Stuck since before the start, as after a restart.
    hass.states.async_set(M1, "on")
    config = automation()
    await world.start(config)

    async def report(topic="Hall/Sensor", **changes) -> None:
        payload = {"occupancy": True, "battery": 90, "linkquality": 100, **changes}
        async_fire_mqtt_message(hass, f"zigbee2mqtt/{topic}", json.dumps(payload))
        await hass.async_block_till_done()

    async def name(friendly_name) -> None:
        devices = [{"ieee_address": "0x03", "friendly_name": friendly_name}]
        async_fire_mqtt_message(hass, "zigbee2mqtt/bridge/devices", json.dumps(devices))
        await hass.async_block_till_done()

    async def dark() -> None:
        for light in ("light.a", "light.b"):
            await world.set(light, "off", **COLOR)
        world.take()

    await name("Hall/Sensor")
    await dark()
    await report()
    assert not world.lit()
    # The battery level is not motion.
    await report(battery=80)
    assert not world.lit()
    await report(battery=80, linkquality=50)
    assert world.lit() == ["a", "b"]
    world.take()
    await report(battery=80)
    assert not world.take()

    await dark()
    await report(battery=80, occupancy=False)
    await report(battery=80, occupancy=False)
    assert not world.lit()

    # A renamed sensor is followed under its new name only.
    await name("Attic")
    await report()
    await report()
    assert not world.lit()
    await report("Attic")
    await report("Attic")
    assert world.lit() == ["a", "b"]

    # A deleted automation no longer listens.
    await dark()
    await world.manager.async_delete(config["id"])
    await report("Attic")
    assert not world.lit()
    await world.wait(3)
