"""What the platforms of one config entry share."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.helpers.device_registry import DeviceInfo

from .const import DOMAIN

if TYPE_CHECKING:
    from .entity import SmartIrHubEntity


@dataclass
class Runtime:
    """State of a loaded entry."""

    platforms: list[Platform]
    # The climate, fan, media player or light; None for custom appliances.
    main: SmartIrHubEntity | None = None
    # When each learned key was last sent, to recognise its echo.
    sent: dict[str, float] = field(default_factory=dict)


def options(entry: ConfigEntry) -> dict[str, Any]:
    """Settings of an entry; options win over the initial data."""
    return {**entry.data, **entry.options}


def device_info(entry: ConfigEntry) -> DeviceInfo:
    """Attach an entity to the device of its entry."""
    return DeviceInfo(identifiers={(DOMAIN, entry.entry_id)}, name=entry.title)
