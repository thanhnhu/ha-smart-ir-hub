"""Air conditioners: every code carries the whole state."""

from __future__ import annotations

import time
from typing import Any

from homeassistant.components.climate import ClimateEntity, ClimateEntityFeature, HVACMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event

from .const import CONF_HUMIDITY_SENSOR, CONF_TEMPERATURE_SENSOR, DOMAIN
from . import protocols, sender
from .entity import SmartIrHubEntity, async_load

_NATIVE = hasattr(ClimateEntity, "native_temperature_unit")


def _temperature_attr(name: str) -> property:
    """Alias the temperature attribute this Home Assistant version reads."""
    attr = f"_attr_native_{name}" if _NATIVE else f"_attr_{name}"
    return property(
        lambda self: getattr(self, attr),
        lambda self, value: setattr(self, attr, value),
    )


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the air conditioner of this entry."""
    data, matcher = await async_load(hass, entry, "climate")
    kind = ProtocolClimate if "protocol" in data else SmartIrHubClimate
    entry.runtime_data.main = kind(entry, data, matcher)
    async_add_entities([entry.runtime_data.main])


class SmartIrHubClimate(SmartIrHubEntity, ClimateEntity):
    """An air conditioner driven by a SmartIR state matrix."""

    # Home Assistant 2026.11+ renamed these; the old names warn there.
    if _NATIVE:
        _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    else:
        _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _target = _temperature_attr("target_temperature")
    _current = _temperature_attr("current_temperature")

    def __init__(self, entry: ConfigEntry, data: dict[str, Any], matcher) -> None:
        """Read the capabilities from the codeset."""
        super().__init__(entry, data, matcher)
        options = {**entry.data, **entry.options}
        self._sensors = {
            key: options[key]
            for key in (CONF_TEMPERATURE_SENSOR, CONF_HUMIDITY_SENSOR)
            if options.get(key)
        }
        # A protocol has no table of codes: it can build any of its modes.
        self._modes = [
            m for m in data["operationModes"] if "protocol" in data or m in self._codes
        ]
        self._attr_hvac_modes = [HVACMode.OFF, *map(HVACMode, self._modes)]
        self._attr_hvac_mode = HVACMode.OFF
        self._last_mode = self._modes[0]
        self._attr_fan_modes = data["fanModes"]
        self._attr_fan_mode = data["fanModes"][0]
        self._attr_swing_modes = data.get("swingModes") or None
        self._attr_swing_mode = data["swingModes"][0] if data.get("swingModes") else None
        self._attr_min_temp = data["minTemperature"]
        self._attr_max_temp = data["maxTemperature"]
        self._attr_target_temperature_step = data.get("precision", 1)
        self._target = 24
        features = (
            ClimateEntityFeature.TARGET_TEMPERATURE
            | ClimateEntityFeature.FAN_MODE
            | ClimateEntityFeature.TURN_ON
            | ClimateEntityFeature.TURN_OFF
        )
        if self._attr_swing_modes:
            features |= ClimateEntityFeature.SWING_MODE
        self._attr_supported_features = features

    async def async_added_to_hass(self) -> None:
        """Restore the last state and follow the room sensors."""
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None:
            if last.state in self._attr_hvac_modes:
                self._attr_hvac_mode = HVACMode(last.state)
            attrs = last.attributes
            if attrs.get("fan_mode") in self._attr_fan_modes:
                self._attr_fan_mode = attrs["fan_mode"]
            if self._attr_swing_modes and attrs.get("swing_mode") in self._attr_swing_modes:
                self._attr_swing_mode = attrs["swing_mode"]
            if attrs.get(ATTR_TEMPERATURE) is not None:
                self._target = attrs[ATTR_TEMPERATURE]
            if attrs.get("last_mode") in self._modes:
                self._last_mode = attrs["last_mode"]
        if self._sensors:
            self.async_on_remove(
                async_track_state_change_event(
                    self.hass, list(self._sensors.values()), self._sensor_changed
                )
            )
            self._read_sensors()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Remember the mode to return to on turn_on."""
        return {"last_mode": self._last_mode}

    @callback
    def _sensor_changed(self, event: Event) -> None:
        self._read_sensors()
        self.async_write_ha_state()

    @callback
    def _read_sensors(self) -> None:
        for key, entity_id in self._sensors.items():
            state = self.hass.states.get(entity_id)
            try:
                value = float(state.state) if state else None
            except ValueError:
                value = None
            if key == CONF_TEMPERATURE_SENSOR:
                self._current = value
            else:
                self._attr_current_humidity = value

    def _state_path(self, mode: str, fan: str, swing: str | None, temp: float) -> tuple[str, ...]:
        """Find the code of a state in the codeset."""
        path = [mode, fan, *([swing] if self._attr_swing_modes else []), f"{temp:g}"]
        node: Any = self._codes
        for key in path:
            if not isinstance(node, dict) or key not in node:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="no_code",
                    translation_placeholders={"state": " / ".join(path)},
                )
            node = node[key]
        return tuple(path)

    @property
    def operation_modes(self) -> list[str]:
        """Modes other than off."""
        return list(self._modes)

    def _set_power(self, on: bool) -> None:
        if not on:
            self._attr_hvac_mode = HVACMode.OFF
        elif self._attr_hvac_mode == HVACMode.OFF:
            self._attr_hvac_mode = HVACMode(self._last_mode)

    async def _apply(self, **changes: Any) -> None:
        """Send the state with `changes` applied, then adopt it."""
        async with self._lock:
            mode = changes.get("mode", self._attr_hvac_mode)
            fan = changes.get("fan", self._attr_fan_mode)
            swing = changes.get("swing", self._attr_swing_mode)
            temp = changes.get("temp", self._target)
            if mode != HVACMode.OFF:
                path = self._state_path(mode, fan, swing, temp)
                if self._attr_hvac_mode == HVACMode.OFF and "on" in self._codes:
                    await self._send("on")
                await self._send(*path)
                self._last_mode = mode
            elif "mode" in changes:
                await self._send("off")
            # While off, other changes are only remembered for the next start.
            self._attr_hvac_mode = HVACMode(mode)
            self._attr_fan_mode = fan
            self._attr_swing_mode = swing
            self._target = temp
            self.async_write_ha_state()

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Change the operation mode."""
        await self._apply(mode=hvac_mode)

    async def async_turn_on(self) -> None:
        """Return to the last used mode."""
        await self._apply(mode=self._last_mode)

    async def async_turn_off(self) -> None:
        """Switch off."""
        await self._apply(mode=HVACMode.OFF)

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Change the temperature, and the mode when given."""
        step = self._attr_target_temperature_step
        changes: dict[str, Any] = {"temp": round(kwargs[ATTR_TEMPERATURE] / step) * step}
        if "hvac_mode" in kwargs:
            changes["mode"] = kwargs["hvac_mode"]
        await self._apply(**changes)

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        """Change the fan speed."""
        await self._apply(fan=fan_mode)

    async def async_set_swing_mode(self, swing_mode: str) -> None:
        """Change the swing."""
        await self._apply(swing=swing_mode)

    def _remote_pressed(self, labels: list[tuple[str, ...]]) -> bool:
        if ("off",) in labels:
            self._attr_hvac_mode = HVACMode.OFF
            return True
        depth = 4 if self._attr_swing_modes else 3
        states = [p for p in labels if len(p) == depth and p[0] in self._modes]
        if not states:
            return False

        # Files often repeat one code for several states (auto ignores the
        # temperature); prefer the one closest to what we already show.
        def distance(path: tuple[str, ...]) -> tuple:
            return (
                path[0] != self._attr_hvac_mode,
                path[1] != self._attr_fan_mode,
                depth == 4 and path[2] != self._attr_swing_mode,
                abs(float(path[-1]) - self._target),
            )

        best = min(states, key=distance)
        self._attr_hvac_mode = HVACMode(best[0])
        self._last_mode = best[0]
        self._attr_fan_mode = best[1]
        if depth == 4:
            self._attr_swing_mode = best[2]
        temp = float(best[-1])
        self._target = int(temp) if temp.is_integer() else temp
        return True


class ProtocolClimate(SmartIrHubClimate):
    """An air conditioner whose codes are generated, not looked up."""

    def __init__(self, entry: ConfigEntry, data: dict[str, Any], matcher) -> None:
        """Take the protocol."""
        super().__init__(entry, data, matcher)
        self._protocol = protocols.PROTOCOLS[data["protocol"]]

    def _state_path(self, mode: str, fan: str, swing: str | None, temp: float) -> tuple[str, ...]:
        return (mode, fan, *([swing] if self._attr_swing_modes else []), f"{temp:g}")

    async def _send(self, *path: str) -> None:
        command = self._protocol.command(path)
        self._sent[path] = time.monotonic()
        await sender.async_send(
            self.hass,
            self._emitter,
            command.get_raw_timings(),
            "Raw",
            self._context,
            modulation=command.modulation,
        )
        self._sent[path] = time.monotonic()
