"""Validation of one stored automation."""

from __future__ import annotations

import re
from typing import Any
import uuid

import voluptuous as vol

PRESSES = ("single", "double", "long")
ACTIONS = ("toggle", "on", "off", "next", "none")


def _entity(domain: str) -> Any:
    return vol.All(str, vol.Match(rf"^{domain}\.[a-z0-9_]+$"))


def _color(value: Any) -> str:
    """Accept "#rrggbb" or a white given as "k:<kelvin>"."""
    if isinstance(value, str):
        if re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            return value.lower()
        match = re.fullmatch(r"k:(\d{4,5})", value)
        if match and 1000 <= int(match[1]) <= 10000:
            return value
    raise vol.Invalid("invalid color")


BRIGHTNESS = vol.All(vol.Coerce(int), vol.Range(min=1, max=100))

POINT = vol.Any(
    vol.Schema(
        {
            vol.Required("type"): "time",
            vol.Required("at"): vol.All(str, vol.Match(r"^([01]\d|2[0-3]):[0-5]\d$")),
        }
    ),
    vol.Schema(
        {
            vol.Required("type"): "sunset",
            vol.Required("offset"): vol.All(
                vol.Coerce(int), vol.Range(min=-300, max=300)
            ),
        }
    ),
)

SCENE = vol.Schema(
    {
        vol.Required("name"): vol.All(str, vol.Length(max=100)),
        vol.Required("start"): POINT,
        vol.Required("end"): POINT,
        vol.Required("scene"): vol.Any(None, _entity("scene")),
        vol.Required("brightness"): BRIGHTNESS,
        vol.Required("color"): _color,
    }
)

LUX = vol.Schema(
    {
        vol.Required("enabled"): bool,
        vol.Required("sensor"): vol.Any(None, _entity("sensor")),
        vol.Required("min"): vol.All(vol.Coerce(float), vol.Range(min=0)),
        vol.Required("max"): vol.All(vol.Coerce(float), vol.Range(min=0)),
    }
)

BUTTON = vol.Schema(
    {
        # "device:<device id>" or an event entity
        vol.Required("source"): vol.All(str, vol.Length(min=1)),
        vol.Required("press"): vol.Schema(
            {
                vol.Required(press): vol.Schema(
                    {
                        vol.Required("signal"): vol.Any(None, str),
                        vol.Required("action"): vol.In(ACTIONS),
                    }
                )
                for press in PRESSES
            }
        ),
    }
)

AUTOMATION = vol.Schema(
    {
        vol.Optional("id", default=lambda: uuid.uuid4().hex): vol.All(
            str, vol.Match(r"^[0-9a-f]{32}$")
        ),
        vol.Required("name"): vol.All(str, vol.Strip, vol.Length(min=1, max=100)),
        vol.Required("enabled"): bool,
        vol.Required("devices"): vol.All(
            [_entity("(light|switch)")], vol.Length(min=1)
        ),
        vol.Required("motion"): vol.Schema(
            {
                vol.Required("sensors"): [_entity("binary_sensor")],
                vol.Required("on_mode"): vol.In(("any", "all")),
                vol.Required("off_mode"): vol.In(("any", "all")),
                vol.Required("lux"): LUX,
            }
        ),
        vol.Required("buttons"): [BUTTON],
        # What a button shows while no scene applies.
        vol.Required("button_look"): vol.Schema(
            {
                vol.Required("brightness"): BRIGHTNESS,
                vol.Required("color"): _color,
            }
        ),
        vol.Required("scenes"): vol.All([SCENE], vol.Length(min=1, max=24)),
        vol.Required("fade"): vol.All(vol.Coerce(float), vol.Range(min=0, max=600)),
        vol.Required("delay"): vol.All(vol.Coerce(float), vol.Range(min=0, max=1440)),
        vol.Required("off_manual"): bool,
    }
)


def validate(data: dict[str, Any]) -> dict[str, Any]:
    """Validate an automation, including rules that span several fields."""
    config = AUTOMATION(data)
    motion = config["motion"]
    if not motion["sensors"] and not config["buttons"]:
        raise vol.Invalid("no trigger")
    lux = motion["lux"]
    if lux["enabled"] and (not lux["sensor"] or lux["min"] > lux["max"]):
        raise vol.Invalid("invalid illuminance range")
    return config


def migrate(config: dict[str, Any], version: int) -> dict[str, Any]:
    """Convert an automation stored in an older format."""
    config = dict(config)
    if version < 2:
        _migrate_triggers(config)
    config["devices"] = config.pop("lights")
    return config


def _migrate_triggers(config: dict[str, Any]) -> None:
    """Allow several buttons; version 0.1 had a single optional one."""
    motion = dict(config["motion"])
    if not motion.pop("enabled"):
        motion["sensors"] = []
        motion["lux"] = {**motion["lux"], "enabled": False}
    config["motion"] = motion
    button = config.pop("button")
    config["buttons"] = (
        [{"source": button["source"], "press": button["press"]}]
        if button["enabled"]
        else []
    )
    config["button_look"] = {
        "brightness": button["brightness"],
        "color": button["color"],
    }
