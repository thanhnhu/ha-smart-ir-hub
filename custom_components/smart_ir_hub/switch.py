"""Anything that is only switched on and off, with keys learned from its remote."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import SmartIrHubEntity, async_load


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the switch of this entry."""
    data, matcher = await async_load(hass, entry, "switch")
    entry.runtime_data.main = SmartIrHubSwitch(entry, data, matcher)
    async_add_entities([entry.runtime_data.main])


class SmartIrHubSwitch(SmartIrHubEntity, SwitchEntity):
    """On and off, either two keys or one toggle key."""

    def __init__(self, entry: ConfigEntry, data: dict[str, Any], matcher) -> None:
        """Start off."""
        super().__init__(entry, data, matcher)
        self._attr_is_on = False

    async def async_added_to_hass(self) -> None:
        """Restore the last state."""
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None:
            self._attr_is_on = last.state == "on"

    @property
    def button_keys(self) -> list[str]:
        """Everything except on and off."""
        return [k for k in self._codes if k not in ("on", "off")]

    @property
    def is_toggle(self) -> bool:
        """Return True when one key does both."""
        return self._codes["on"] == self._codes["off"]

    def flip_assumed_power(self) -> None:
        """Fix a state that got inverted; nothing is transmitted."""
        self._attr_is_on = not self._attr_is_on
        self.async_write_ha_state()

    async def _switch(self, on: bool) -> None:
        async with self._lock:
            # A toggle key sent twice would undo itself.
            if not self.is_toggle or on != self._attr_is_on:
                await self._send("on" if on else "off")
            self._attr_is_on = on
            self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Switch on."""
        await self._switch(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Switch off."""
        await self._switch(False)

    def _set_power(self, on: bool) -> None:
        self._attr_is_on = on

    def _remote_pressed(self, labels: list[tuple[str, ...]]) -> bool:
        keys = {label[0] for label in labels}
        if {"on", "off"} <= keys:
            self._attr_is_on = not self._attr_is_on
        elif keys & {"on", "off"}:
            self._attr_is_on = "on" in keys
        else:
            return False
        return True
