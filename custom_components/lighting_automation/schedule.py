"""Work out which lighting scene applies at a given minute of the day.

Times are minutes after local midnight. A time tied to sunset moves during the
year, so whether a period crosses midnight is decided from the whole range of
sunsets at the location: "sunset to 17:30" is a winter-only period, not a
period of almost a day in summer.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

DAY = 24 * 60


@dataclass(frozen=True)
class Sunset:
    """Sunset today and its extremes over the year, or None if unknown."""

    today: int | None
    earliest: int
    latest: int


def _minutes(point: dict[str, Any], sunset: int) -> int:
    if point["type"] == "time":
        hours, minutes = point["at"].split(":")
        return int(hours) * 60 + int(minutes)
    return sunset + point["offset"]


def interval(scene: dict[str, Any], sunset: Sunset) -> tuple[int, int] | None:
    """Return today's [start, end) of a scene; end may pass midnight."""
    start, end = scene["start"], scene["end"]
    if sunset.today is None and "sunset" in (start["type"], end["type"]):
        return None
    within_day = any(
        _minutes(start, value) < _minutes(end, value)
        for value in (sunset.earliest, sunset.latest)
    )
    today = sunset.today or 0
    first, last = _minutes(start, today), _minutes(end, today)
    if not within_day:
        last += DAY
    return (first, last) if first < last else None


def _covers(period: tuple[int, int], minute: int) -> bool:
    return any(period[0] <= minute + shift < period[1] for shift in (-DAY, 0, DAY))


def active_scene(
    scenes: list[dict[str, Any]], minute: int, sunset: Sunset
) -> int | None:
    """Return the index of the scene for this minute; the first match wins."""
    for index, scene in enumerate(scenes):
        period = interval(scene, sunset)
        if period and _covers(period, minute):
            return index
    return None


def overlaps(scenes: list[dict[str, Any]], sunset: Sunset) -> bool:
    """Tell whether two scenes apply at the same time today."""
    periods = [period for scene in scenes if (period := interval(scene, sunset))]
    return any(
        sum(_covers(period, minute) for period in periods) > 1 for minute in range(DAY)
    )
