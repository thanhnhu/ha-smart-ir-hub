"""Buttons: keys of a codeset, learned keys, and correcting a toggle state."""

from __future__ import annotations

import time

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import sender
from .const import CONF_EMITTER, CONF_LEARNED
from .runtime import Runtime, device_info, options

# Keys with a translated name; other keys of a codeset are shown as written.
NAMED_KEYS = (
    "power",
    "speed_cycle",
    "oscillate",
    "timer",
    "rhythm",
    "brighten",
    "dim",
    "colder",
    "warmer",
    "night",
    "daylight",
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add one button per key."""
    runtime: Runtime = entry.runtime_data
    buttons: list[ButtonEntity] = []
    if (main := runtime.main) is not None:
        buttons += [SmartIrHubKey(entry, main, key) for key in main.button_keys]
        if getattr(main, "is_toggle", False):
            buttons.append(SmartIrHubFlipState(entry, main))
    learned = options(entry).get(CONF_LEARNED, {})
    buttons += [SmartIrHubLearned(entry, name, code) for name, code in learned.items()]

    # Forget the buttons of keys that have been deleted.
    registry = er.async_get(hass)
    wanted = {b.unique_id for b in buttons}
    for item in er.async_entries_for_config_entry(registry, entry.entry_id):
        if item.domain == "button" and item.unique_id not in wanted:
            registry.async_remove(item.entity_id)
    async_add_entities(buttons)


class _Button(ButtonEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: ConfigEntry, unique: str) -> None:
        """Attach to the device of the entry."""
        self._attr_unique_id = f"{entry.entry_id}_{unique}"
        self._attr_device_info = device_info(entry)


class SmartIrHubKey(_Button):
    """Press a key of the codeset."""

    def __init__(self, entry: ConfigEntry, main, key: str) -> None:
        """Name the button after the key."""
        super().__init__(entry, f"key_{key}")
        self._main = main
        self._key = key
        if key in NAMED_KEYS:
            self._attr_translation_key = key
        else:
            self._attr_name = key.replace("_", " ").capitalize()

    async def async_press(self) -> None:
        """Send the key and let the appliance state follow."""
        await self._main.async_press_key(self._key)


class SmartIrHubFlipState(_Button):
    """Flip on/off in Home Assistant without transmitting anything."""

    _attr_translation_key = "flip_state"

    def __init__(self, entry: ConfigEntry, main) -> None:
        """Belongs to a toggle fan."""
        super().__init__(entry, "flip_state")
        self._main = main

    async def async_press(self) -> None:
        """Flip the state the fan entity assumes."""
        self._main.flip_assumed_power()


class SmartIrHubLearned(_Button):
    """Send a learned or downloaded key."""

    def __init__(self, entry: ConfigEntry, name: str, code: str) -> None:
        """Keep the code."""
        super().__init__(entry, f"learned_{name}")
        self._attr_name = name
        self._key = name
        self._code = code
        self._runtime: Runtime = entry.runtime_data
        self._emitter: str = options(entry)[CONF_EMITTER]

    @property
    def available(self) -> bool:
        """Follow the transmitter."""
        if not sender.is_entity(self._emitter):
            return True
        state = self.hass.states.get(self._emitter)
        return state is not None and state.state != STATE_UNAVAILABLE

    async def async_press(self) -> None:
        """Send it."""
        self._runtime.sent[self._key] = time.monotonic()
        await sender.async_send(self.hass, self._emitter, self._code, "Pronto", self._context)
        self._runtime.sent[self._key] = time.monotonic()
