"""Constants for Lighting Automation."""

DOMAIN = "lighting_automation"
VERSION = "0.1.0"

PANEL_URL_PATH = "lighting-automation"
STATIC_URL = "/lighting_automation_static"

STORAGE_VERSION = 1

# Commands we sent ourselves are reported back by the bulbs within this window.
COMMAND_WINDOW = 10
# Let the bulb finish switching off before its colour is prepared.
PREPARE_DELAY = 2
# Dimmed first step for bulbs that cannot be given a colour while off.
SOFT_START_BRIGHTNESS = 5
SOFT_START_DELAY = 0.35
SOFT_START_TRANSITION = 0.4
