"""Scenes by time of day and sunset."""

import pytest

from custom_components.lighting_automation.schedule import (
    Sunset,
    active_scene,
    interval,
    overlaps,
)

from .common import scene

WINTER = Sunset(16 * 60, 16 * 60, 21 * 60 + 15)
SUMMER = Sunset(21 * 60 + 15, 16 * 60, 21 * 60 + 15)


@pytest.mark.parametrize(
    ("start", "end", "sunset", "expected"),
    [
        ("07:00", "22:00", WINTER, (420, 1320)),
        ("22:00", "06:00", WINTER, (1320, 1800)),
        ("08:00", "08:00", WINTER, (480, 1920)),
        ("sunset", "06:00", WINTER, (960, 1800)),
        ("22:00", "sunset-30", SUMMER, (1320, 1245 + 1440)),
        # Evening-only periods vanish when the sun sets too late or too early.
        ("sunset", "17:30", WINTER, (960, 1050)),
        ("sunset", "17:30", SUMMER, None),
        ("sunset+60", "22:00", SUMMER, None),
        ("18:00", "sunset", WINTER, None),
        ("sunset", "sunset+60", SUMMER, (1275, 1335)),
        # Sunset plus an offset may itself pass midnight.
        ("sunset+180", "06:00", SUMMER, (1455, 1800)),
        ("sunset", "22:00", Sunset(None, 960, 1275), None),
    ],
)
def test_interval(start, end, sunset, expected) -> None:
    """Periods start and end when a person would expect."""
    assert interval(scene("x", start, end), sunset) == expected


def test_active_scene() -> None:
    """Midnight is crossed and gaps have no scene."""
    scenes = [scene("Evening", "sunset", "22:00"), scene("Night", "22:00", "06:00")]
    assert active_scene(scenes, 959, WINTER) is None
    assert active_scene(scenes, 960, WINTER) == 0
    assert active_scene(scenes, 1320, WINTER) == 1
    assert active_scene(scenes, 0, WINTER) == 1
    assert active_scene(scenes, 360, WINTER) is None


def test_overlaps() -> None:
    """Touching periods do not overlap."""
    day = scene("Day", "07:00", "sunset")
    assert not overlaps([day, scene("Evening", "sunset", "07:00")], WINTER)
    assert overlaps([day, scene("Evening", "15:00", "20:00")], WINTER)
