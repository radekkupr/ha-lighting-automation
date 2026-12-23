"""A valid automation to build tests from."""

from copy import deepcopy
from typing import Any


def scene(
    name: str, start: str, end: str, color: str = "k:4000", **extra: Any
) -> dict[str, Any]:
    """Build a scene from "HH:MM" or "sunset+N"."""

    def point(text: str) -> dict[str, Any]:
        if text.startswith("sunset"):
            return {"type": "sunset", "offset": int(text[6:] or 0)}
        return {"type": "time", "at": text}

    return {
        "name": name,
        "start": point(start),
        "end": point(end),
        "scene": None,
        "brightness": 100,
        "color": color,
        **extra,
    }


BASE: dict[str, Any] = {
    "id": "0" * 32,
    "name": "Hall",
    "enabled": True,
    "devices": ["light.a", "light.b"],
    "motion": {
        "sensors": ["binary_sensor.m1", "binary_sensor.m2"],
        "on_mode": "any",
        "off_mode": "all",
        "lux": {"enabled": False, "sensor": None, "min": 0, "max": 50},
    },
    "buttons": [],
    "button_look": {"brightness": 70, "color": "k:2700"},
    "scenes": [
        scene("Day", "07:00", "22:00"),
        scene("Night", "22:00", "06:00", "#ff7a1a", brightness=15),
    ],
    "fade": 30,
    "delay": 2,
    "off_manual": True,
}


def automation(**changes: Any) -> dict[str, Any]:
    """Copy the base; "motion__on_mode" reaches into nested sections."""
    config = deepcopy(BASE)
    for path, value in changes.items():
        target = config
        *parents, key = path.split("__")
        for parent in parents:
            target = target[parent]
        target[key] = value
    return config


def button(source: str = "event.button", **signals: Any) -> dict[str, Any]:
    """Build a button; its signals are named after the presses by default."""
    actions = {"single": "toggle", "double": "next", "long": "off"}
    return {
        "source": source,
        "press": {
            press: {"signal": signals.get(press, press), "action": action}
            for press, action in actions.items()
        },
    }
