"""Projector screens, curtains and blinds: open, close and stop."""

from __future__ import annotations

from typing import Any

from homeassistant.components.cover import CoverEntity, CoverEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import SmartIrHubEntity, async_load


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the cover of this entry."""
    data, matcher = await async_load(hass, entry, "cover")
    entry.runtime_data.main = SmartIrHubCover(entry, data, matcher)
    async_add_entities([entry.runtime_data.main])


class SmartIrHubCover(SmartIrHubEntity, CoverEntity):
    """A cover. Only the last direction is known, never the position."""

    def __init__(self, entry: ConfigEntry, data: dict[str, Any], matcher) -> None:
        """Offer stop only when there is a code for it."""
        super().__init__(entry, data, matcher)
        features = CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE
        if "stop" in self._codes:
            features |= CoverEntityFeature.STOP
        self._attr_supported_features = features
        self._attr_is_closed = None

    async def async_added_to_hass(self) -> None:
        """Restore the last direction."""
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None:
            if last.state in ("open", "closed"):
                self._attr_is_closed = last.state == "closed"

    @property
    def button_keys(self) -> list[str]:
        """Keys the cover itself has no control for."""
        return [k for k in self._codes if k not in ("open", "close", "stop")]

    async def async_open_cover(self, **kwargs: Any) -> None:
        """Open."""
        await self.async_press_key("open")

    async def async_close_cover(self, **kwargs: Any) -> None:
        """Close."""
        await self.async_press_key("close")

    async def async_stop_cover(self, **kwargs: Any) -> None:
        """Stop where it is."""
        await self.async_press_key("stop")

    def _remote_pressed(self, labels: list[tuple[str, ...]]) -> bool:
        keys = {label[0] for label in labels}
        if "open" in keys:
            self._attr_is_closed = False
        elif "close" in keys:
            self._attr_is_closed = True
        else:
            return False
        return True
