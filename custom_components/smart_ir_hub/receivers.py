"""Listen to an infrared or a radio frequency receiver through one call."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.components import infrared
from homeassistant.core import HomeAssistant

RF_DOMAIN = "radio_frequency"


def is_radio(entity_id: str) -> bool:
    """Return True for a radio frequency entity."""
    return entity_id.startswith(f"{RF_DOMAIN}.")


def radio_receivers(hass: HomeAssistant) -> list[str]:
    """Radio receivers; Home Assistant releases without them give none."""
    try:
        from homeassistant.components.radio_frequency import (
            DATA_COMPONENT,
            RadioFrequencyReceiverEntity,
        )
    except ImportError:
        return []
    if (component := hass.data.get(DATA_COMPONENT)) is None:
        return []
    return [
        e.entity_id for e in component.entities if isinstance(e, RadioFrequencyReceiverEntity)
    ]


def subscribe(
    hass: HomeAssistant, receiver: str, heard: Callable[[Any], None]
) -> Callable[[], None]:
    """Call `heard` with every signal (it has .timings); return the unsubscriber."""
    if is_radio(receiver):
        from homeassistant.components import radio_frequency

        return radio_frequency.async_subscribe_receiver(hass, receiver, heard)
    return infrared.async_subscribe_receiver(hass, receiver, heard)
