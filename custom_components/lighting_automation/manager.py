"""Store automations and run a controller for each."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store

from .const import DOMAIN, STORAGE_VERSION
from .controller import Controller
from .schema import migrate
from .zigbee2mqtt import Zigbee2Mqtt


class AutomationStore(Store[dict[str, Any]]):
    """Storage that understands older versions."""

    async def _async_migrate_func(
        self, old_major_version: int, old_minor_version: int, old_data: dict[str, Any]
    ) -> dict[str, Any]:
        """Convert stored automations."""
        return {
            "automations": [
                migrate(config, old_major_version) for config in old_data["automations"]
            ]
        }


class Manager:
    """Own the stored automations and their controllers."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize."""
        self.hass = hass
        self.automations: list[dict[str, Any]] = []
        self.controllers: dict[str, Controller] = {}
        self.zigbee = Zigbee2Mqtt(hass, self._async_prepare_all)
        self._store = AutomationStore(hass, STORAGE_VERSION, DOMAIN)
        self._started = False
        self._unsub_started: Any = None

    async def async_load(self) -> None:
        """Load automations and run them once Home Assistant is up."""
        data = await self._store.async_load()
        self.automations = data["automations"] if data else []
        self._unsub_started = async_at_started(self.hass, self._async_run)

    async def _async_run(self, _hass: HomeAssistant) -> None:
        self._started = True
        for config in self.automations:
            await self._async_restart(config)
        # Last, so that trouble with MQTT cannot keep the automations from running.
        await self.zigbee.async_start()

    @callback
    def _async_prepare_all(self) -> None:
        for controller in self.controllers.values():
            controller.async_schedule_prepare()

    @callback
    def async_stop(self) -> None:
        """Stop everything."""
        self._started = False
        if self._unsub_started:
            self._unsub_started()
        for controller in self.controllers.values():
            controller.async_stop()
        self.controllers.clear()
        self.zigbee.async_stop()

    async def _async_restart(self, config: dict[str, Any], saved: bool = False) -> None:
        old = self.controllers.pop(config["id"], None)
        if old:
            old.async_stop()
        if self._started and config["enabled"]:
            controller = Controller(
                self.hass, config, self.zigbee, old.manual if old else None
            )
            self.controllers[config["id"]] = controller
            await controller.async_start(saved)

    async def _async_save(self) -> None:
        await self._store.async_save({"automations": self.automations})

    async def async_put(self, config: dict[str, Any], index: int | None = None) -> None:
        """Add or replace an automation."""
        for position, existing in enumerate(self.automations):
            if existing["id"] == config["id"]:
                self.automations[position] = config
                break
        else:
            self.automations.insert(
                len(self.automations) if index is None else index, config
            )
        await self._async_save()
        await self._async_restart(config, saved=True)

    async def async_reorder(self, order: list[str]) -> None:
        """Sort the automations; any that the order leaves out go last."""
        rank = {automation_id: place for place, automation_id in enumerate(order)}
        self.automations.sort(key=lambda config: rank.get(config["id"], len(order)))
        await self._async_save()

    async def async_delete(self, automation_id: str) -> None:
        """Remove an automation."""
        self.automations = [
            config for config in self.automations if config["id"] != automation_id
        ]
        if controller := self.controllers.pop(automation_id, None):
            controller.async_stop()
        await self._async_save()
