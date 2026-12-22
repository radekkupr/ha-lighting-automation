"""Sunset times at the configured location."""

from __future__ import annotations

from datetime import date

from homeassistant.core import HomeAssistant
from homeassistant.helpers.sun import get_astral_event_date
from homeassistant.util import dt as dt_util

from .schedule import Sunset

_FALLBACK = 18 * 60


def _sunset(hass: HomeAssistant, day: date) -> int | None:
    event = get_astral_event_date(hass, "sunset", day)
    if event is None:
        return None
    local = dt_util.as_local(event)
    # Far north the sun can set after midnight.
    return local.hour * 60 + local.minute + (local.date() - day).days * 1440


def sunset_today(hass: HomeAssistant) -> Sunset:
    """Return today's sunset and the range over this year."""
    today = dt_util.now().date()
    key = (today, hass.config.latitude, hass.config.longitude, hass.config.time_zone)
    cache = hass.data.setdefault("lighting_automation_sunset", {})
    if key not in cache:
        year = [
            value
            for month in range(1, 13)
            if (value := _sunset(hass, date(today.year, month, 21))) is not None
        ] or [_FALLBACK]
        cache.clear()
        cache[key] = Sunset(_sunset(hass, today), min(year), max(year))
    return cache[key]
