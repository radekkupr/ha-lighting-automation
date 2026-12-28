"""The commands behind the panel."""

from homeassistant.const import EntityCategory
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lighting_automation.const import DOMAIN, VERSION

from .common import automation, button, scene


@pytest.fixture
async def client(hass, hass_ws_client):
    """Connect to a running integration."""
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return await hass_ws_client(hass)


async def ask(client, command, **data):
    """Send one command."""
    await client.send_json_auto_id({"type": f"{DOMAIN}/{command}", **data})
    return await client.receive_json()


async def test_save_get_delete(hass, client) -> None:
    """An automation survives the round trip and can be restored in place."""
    hass.states.async_set("binary_sensor.m1", "off", {"device_class": "occupancy"})
    hass.states.async_set("binary_sensor.door", "off", {"device_class": "door"})
    config = automation()
    del config["id"]
    saved = (await ask(client, "save", automation=config))["result"]
    other = (await ask(client, "save", automation=config))["result"]
    result = (await ask(client, "get"))["result"]
    assert result["automations"] == [saved, other]
    assert [item["id"] for item in result["motion"]] == ["binary_sensor.m1"]
    assert (await ask(client, "delete", automation_id=saved["id"]))["success"]
    await ask(client, "save", automation=saved, index=0)
    result = (await ask(client, "get"))["result"]
    assert result["automations"] == [saved, other]


async def test_reorder(hass, client, hass_storage) -> None:
    """The order is stored and an automation it leaves out is not lost."""
    config = automation()
    del config["id"]
    a, b, c = [
        (await ask(client, "save", automation=config))["result"]["id"] for _ in "abc"
    ]
    running = dict(hass.data[DOMAIN].controllers)
    assert (await ask(client, "reorder", order=[c, "gone", a]))["success"]
    result = (await ask(client, "get"))["result"]
    assert [item["id"] for item in result["automations"]] == [c, a, b]
    stored = hass_storage[DOMAIN]["data"]["automations"]
    assert [item["id"] for item in stored] == [c, a, b]
    assert hass.data[DOMAIN].controllers == running


@pytest.mark.parametrize(
    "changes",
    [
        {"devices": []},
        {"scenes": []},
        {"motion__sensors": []},
        {"devices": ["climate.a"]},
        {"scenes": [scene("a", "07:00", "12:00"), scene("b", "11:00", "13:00")]},
        {"scenes": [scene("a", "07:00", "12:00", "red")]},
        {
            "motion__lux": {
                "enabled": True,
                "sensor": "sensor.x",
                "min": 60,
                "max": 50,
            }
        },
    ],
)
async def test_rejected(client, changes) -> None:
    """Incomplete or contradictory automations are refused."""
    response = await ask(client, "save", automation=automation(**changes))
    assert not response["success"]


async def test_migration(hass, hass_storage, hass_ws_client) -> None:
    """Automations made with version 0.1 keep working."""
    old = automation()
    del old["buttons"], old["button_look"]
    old["lights"] = old.pop("devices")
    press = button()["press"]
    old["motion"]["enabled"] = True
    old["button"] = {
        "enabled": True,
        "source": "event.button",
        "press": press,
        "brightness": 70,
        "color": "k:2700",
    }
    hass_storage[DOMAIN] = {"version": 1, "key": DOMAIN, "data": {"automations": [old]}}
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    result = (await ask(await hass_ws_client(hass), "get"))["result"]
    assert result["automations"] == [automation(buttons=[button()])]


async def test_migration_from_lights(hass, hass_storage, hass_ws_client) -> None:
    """Automations made with version 0.2 keep their lights."""
    old = automation(buttons=[button()])
    old["lights"] = old.pop("devices")
    hass_storage[DOMAIN] = {"version": 2, "key": DOMAIN, "data": {"automations": [old]}}
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    result = (await ask(await hass_ws_client(hass), "get"))["result"]
    assert result["automations"] == [automation(buttons=[button()])]


async def test_offered_devices(hass, client) -> None:
    """Sockets are offered, settings of other devices are not."""
    registry = er.async_get(hass)
    lock = registry.async_get_or_create(
        "switch", "test", "lock", entity_category=EntityCategory.CONFIG
    )
    hass.states.async_set(lock.entity_id, "off")
    hass.states.async_set("switch.boiler", "off")
    hass.states.async_set("switch.lamp", "off", {"device_class": "outlet"})
    hass.states.async_set("light.a", "off")
    result = (await ask(client, "get"))["result"]
    assert {item["id"]: item["kind"] for item in result["devices"]} == {
        "light.a": "light",
        "switch.boiler": "switch",
        "switch.lamp": "outlet",
    }


async def test_status(hass, client) -> None:
    """Only running automations have a status."""
    saved = (await ask(client, "save", automation=automation()))["result"]
    status = (await ask(client, "status"))["result"][saved["id"]]
    assert status["last"] is None
    await ask(client, "save", automation={**saved, "enabled": False})
    assert (await ask(client, "status"))["result"] == {}


async def test_admin_only(hass, client, hass_admin_user) -> None:
    """Other users cannot read or change automations."""
    hass_admin_user.groups = []
    assert (await ask(client, "get"))["error"]["code"] == "unauthorized"


async def test_panel_is_served(hass, client, hass_client) -> None:
    """The sidebar entry points to an existing script."""
    panel = hass.data["frontend_panels"]["automatizace"]
    url = panel.config["_panel_custom"]["module_url"]
    response = await (await hass_client()).get(url)
    assert response.status == 200
    # A page left open during an update needs a new element for the new panel.
    name = panel.config["_panel_custom"]["name"]
    assert name.endswith(VERSION.replace(".", "-"))
    assert (await ask(client, "get"))["result"]["version"] == VERSION
