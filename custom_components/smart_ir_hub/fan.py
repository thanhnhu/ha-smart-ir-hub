"""Fans: either one code per speed, or toggle buttons that have to be counted."""

from __future__ import annotations

import asyncio
from typing import Any

from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util.percentage import (
    ordered_list_item_to_percentage,
    percentage_to_ordered_list_item,
)

from .const import SEND_GAP_S
from .entity import SmartIrHubEntity, async_load


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the fan of this entry."""
    data, matcher = await async_load(hass, entry, "fan")
    fan = SmartIrHubFan(entry, data, matcher)
    entry.runtime_data.main = fan
    async_add_entities([fan])


class SmartIrHubFan(SmartIrHubEntity, FanEntity):
    """A fan.

    With `toggleMode` the remote only has "power" (toggle) and "speed_cycle"
    buttons, so the speed is known by counting presses. One missed press leaves
    the state wrong until the fan is switched off and on again.
    """

    _attr_translation_key = "remote_fan"

    def __init__(self, entry: ConfigEntry, data: dict[str, Any], matcher) -> None:
        """Read the capabilities from the codeset."""
        super().__init__(entry, data, matcher)
        self._speeds: list[str] = data["speed"]
        self._toggle = bool(data.get("toggleMode"))
        start = data.get("powerOnSpeed")
        self._power_on_speed = start if start in self._speeds else self._speeds[0]
        self._speed: str | None = None
        self._last_speed = self._power_on_speed
        self._attr_speed_count = len(self._speeds)
        self._attr_oscillating = False
        features = FanEntityFeature.SET_SPEED | FanEntityFeature.TURN_ON | FanEntityFeature.TURN_OFF
        if "oscillate" in self._codes:
            features |= FanEntityFeature.OSCILLATE
        # Keys with no state of their own (timer, rhythm, ...) are offered as
        # "presets" so they can be pressed from the dialog of the fan.
        presets = [k for k in self.button_keys if k not in ("power", "speed_cycle", "oscillate")]
        if presets:
            features |= FanEntityFeature.PRESET_MODE
            self._attr_preset_modes = presets
        self._attr_preset_mode = None
        self._attr_supported_features = features

    async def async_added_to_hass(self) -> None:
        """Restore the last speed."""
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is None:
            return
        self._attr_oscillating = bool(last.attributes.get("oscillating"))
        if last.attributes.get("last_speed") in self._speeds:
            self._last_speed = last.attributes["last_speed"]
        if last.state == "on":
            self._speed = self._last_speed

    @property
    def button_keys(self) -> list[str]:
        """Keys of the remote that get their own button."""
        handled = () if self._toggle else ("off", "default", "forward", "reverse", *self._speeds)
        return [
            key
            for key, code in self._codes.items()
            if key not in handled and isinstance(code, str) and code
        ]


    @property
    def is_toggle(self) -> bool:
        """Return True when power is a single toggle button."""
        return self._toggle

    @property
    def is_on(self) -> bool:
        """Return True while the fan is believed to run."""
        return self._speed is not None

    @property
    def percentage(self) -> int:
        """Return the speed as a percentage."""
        if self._speed is None:
            return 0
        return ordered_list_item_to_percentage(self._speeds, self._speed)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Remember the speed to return to on turn_on."""
        return {"last_speed": self._last_speed}

    def _set_speed(self, speed: str | None) -> None:
        self._speed = speed
        if speed is not None:
            self._last_speed = speed

    def _directional(self, speed: str) -> tuple[str, ...]:
        """Path of a speed code; codesets may nest speeds under a direction."""
        for group in ("default", "forward"):
            if isinstance(self._codes.get(group), dict):
                return (group, speed)
        return (speed,)

    async def async_turn_on(
        self, percentage: int | None = None, preset_mode: str | None = None, **kwargs: Any
    ) -> None:
        """Start at the given or the last speed."""
        if preset_mode is not None:
            await self.async_set_preset_mode(preset_mode)
            return
        if percentage is None:
            percentage = ordered_list_item_to_percentage(self._speeds, self._last_speed)
        await self.async_set_percentage(percentage)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Stop the fan."""
        await self.async_set_percentage(0)

    async def async_set_percentage(self, percentage: int) -> None:
        """Set the speed; 0 switches off."""
        target = percentage_to_ordered_list_item(self._speeds, percentage) if percentage else None
        async with self._lock:
            if not self._toggle:
                await self._send(*(self._directional(target) if target else ("off",)))
            elif target is None:
                if self._speed is not None:
                    await self._send("power")
            else:
                if self._speed is None:
                    await self._send("power")
                    self._set_speed(self._power_on_speed)
                    self.async_write_ha_state()
                    if target != self._speed:
                        await asyncio.sleep(SEND_GAP_S)
                presses = (self._speeds.index(target) - self._speeds.index(self._speed)) % len(
                    self._speeds
                )
                for index in range(presses):
                    if index:
                        await asyncio.sleep(SEND_GAP_S)
                    await self._send("speed_cycle")
                    # Count each press, so a failure leaves a truthful speed.
                    self._set_speed(
                        self._speeds[(self._speeds.index(self._speed) + 1) % len(self._speeds)]
                    )
            self._set_speed(target)
            self.async_write_ha_state()

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Press a key; it does not stay selected, so it can be pressed again."""
        await self.async_press_key(preset_mode)
        self._attr_preset_mode = preset_mode
        self.async_write_ha_state()
        self._attr_preset_mode = None
        self.async_write_ha_state()

    async def async_oscillate(self, oscillating: bool) -> None:
        """Toggle oscillation."""
        async with self._lock:
            if oscillating != self._attr_oscillating:
                await self._send("oscillate")
                self._attr_oscillating = oscillating
                self.async_write_ha_state()

    def _set_power(self, on: bool) -> None:
        if on != self.is_on:
            self._set_speed(self._last_speed if on else None)

    def flip_assumed_power(self) -> None:
        """Fix a state that got inverted; nothing is transmitted."""
        self._set_speed(None if self._speed else self._last_speed)
        self.async_write_ha_state()

    def _remote_pressed(self, labels: list[tuple[str, ...]]) -> bool:
        key = labels[0][-1]
        if key == "off":
            self._set_speed(None)
        elif key == "power" and self._toggle:
            self._set_speed(None if self._speed else self._power_on_speed)
        elif key == "speed_cycle" and self._speed is not None:
            index = (self._speeds.index(self._speed) + 1) % len(self._speeds)
            self._set_speed(self._speeds[index])
        elif key == "oscillate":
            self._attr_oscillating = not self._attr_oscillating
        elif key in self._speeds:
            self._set_speed(key)
        else:
            return False
        return True
