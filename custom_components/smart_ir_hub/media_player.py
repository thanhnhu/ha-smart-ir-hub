"""TVs and other media devices."""

from __future__ import annotations

from typing import Any

from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature as Feature,
    MediaPlayerState,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import SmartIrHubEntity, async_load

# codeset key -> features it provides
FEATURES = {
    "on": Feature.TURN_ON,
    "off": Feature.TURN_OFF,
    "volumeUp": Feature.VOLUME_STEP,
    "mute": Feature.VOLUME_MUTE,
    "nextChannel": Feature.NEXT_TRACK,
    "previousChannel": Feature.PREVIOUS_TRACK,
    "sources": Feature.SELECT_SOURCE,
}


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the media player of this entry."""
    data, matcher = await async_load(hass, entry, "media_player")
    entry.runtime_data.main = SmartIrHubMediaPlayer(entry, data, matcher)
    async_add_entities([entry.runtime_data.main])


class SmartIrHubMediaPlayer(SmartIrHubEntity, MediaPlayerEntity):
    """A TV controlled by single buttons."""

    def __init__(self, entry: ConfigEntry, data: dict[str, Any], matcher) -> None:
        """Offer only the buttons the codeset has."""
        super().__init__(entry, data, matcher)
        features = Feature(0)
        for key, feature in FEATURES.items():
            if self._codes.get(key):
                features |= feature
        self._attr_supported_features = features
        self._attr_device_class = MediaPlayerDeviceClass(data.get("device_class") or "tv")
        self._attr_source_list = list(self._codes.get("sources", {})) or None
        self._attr_state = MediaPlayerState.OFF

    async def async_added_to_hass(self) -> None:
        """Restore the last state."""
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is None:
            return
        if last.state in (MediaPlayerState.ON, MediaPlayerState.OFF):
            self._attr_state = MediaPlayerState(last.state)
        self._attr_source = last.attributes.get("source")

    @property
    def button_keys(self) -> list[str]:
        """Keys the media player itself has no control for."""
        handled = (*FEATURES, "volumeDown")
        return [
            key
            for key, code in self._codes.items()
            if key not in handled and isinstance(code, str) and code
        ]

    async def _press(self, *path: str) -> None:
        async with self._lock:
            await self._send(*path)

    async def async_turn_on(self) -> None:
        """Switch on."""
        await self._press("on")
        self._attr_state = MediaPlayerState.ON
        self.async_write_ha_state()

    async def async_turn_off(self) -> None:
        """Switch off."""
        await self._press("off")
        self._attr_state = MediaPlayerState.OFF
        self.async_write_ha_state()

    async def async_volume_up(self) -> None:
        """Volume up."""
        await self._press("volumeUp")

    async def async_volume_down(self) -> None:
        """Volume down."""
        await self._press("volumeDown")

    async def async_mute_volume(self, mute: bool) -> None:
        """Toggle mute."""
        await self._press("mute")

    async def async_media_next_track(self) -> None:
        """Next channel."""
        await self._press("nextChannel")

    async def async_media_previous_track(self) -> None:
        """Previous channel."""
        await self._press("previousChannel")

    async def async_select_source(self, source: str) -> None:
        """Choose an input or channel."""
        await self._press("sources", source)
        self._attr_source = source
        self.async_write_ha_state()

    def _set_power(self, on: bool) -> None:
        self._attr_state = MediaPlayerState.ON if on else MediaPlayerState.OFF

    def _remote_pressed(self, labels: list[tuple[str, ...]]) -> bool:
        keys = {label[0] for label in labels}
        if {"on", "off"} <= keys:
            # One power button: each press flips the state.
            is_off = self._attr_state == MediaPlayerState.OFF
            self._attr_state = MediaPlayerState.ON if is_off else MediaPlayerState.OFF
        elif "on" in keys:
            self._attr_state = MediaPlayerState.ON
        elif "off" in keys:
            self._attr_state = MediaPlayerState.OFF
        elif "sources" in keys:
            self._attr_source = next(p[1] for p in labels if p[0] == "sources")
        else:
            return False
        return True
