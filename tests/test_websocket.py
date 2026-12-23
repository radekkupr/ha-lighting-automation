"""The commands behind the panel."""

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lighting_automation.const import DOMAIN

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


@pytest.mark.parametrize(
    "changes",
    [
        {"lights": []},
        {"scenes": []},
        {"motion__sensors": []},
        {"lights": ["switch.a"]},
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
