"""Tell automations which key was pressed on the real remote."""

from __future__ import annotations

import time

from homeassistant.components import infrared
from homeassistant.components.event import EventEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import irdata, library, receivers
from .const import CONF_LEARNED, CONF_RECEIVER, ECHO_WINDOW_S
from .matcher import Matcher
from .runtime import Runtime, device_info, options


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the event entity of the remote."""
    async_add_entities([SmartIrHubRemote(entry)])


def event_name(platform: str, label: tuple[str, ...]) -> str:
    """The event type of a key of a codeset.

    An air conditioner remote sends whole states, so only the mode is named.
    """
    return label[0] if platform == "climate" else "/".join(label)


class SmartIrHubRemote(EventEntity):
    """The physical remote: one event type per key."""

    _attr_has_entity_name = True
    _attr_translation_key = "remote"
    _attr_should_poll = False

    def __init__(self, entry: ConfigEntry) -> None:
        """Index the learned codes and name the keys of the codeset."""
        learned: dict[str, str] = options(entry).get(CONF_LEARNED, {})
        self._receiver: str = options(entry)[CONF_RECEIVER]
        self._runtime: Runtime = entry.runtime_data
        self._matcher = Matcher(
            (name, irdata.decode(code, "Pronto")[0])
            for name, code in learned.items()
        )
        types = list(learned)
        if (main := self._runtime.main) is not None:
            self._platform = main.platform_name
            if self._platform == "climate":
                types += ["off", *main.operation_modes]
            else:
                types += [event_name(self._platform, p) for p, _ in library.walk(main.codes)]
        self._attr_event_types = list(dict.fromkeys(types))
        self._attr_unique_id = f"{entry.entry_id}_remote"
        self._attr_device_info = device_info(entry)

    async def async_added_to_hass(self) -> None:
        """Listen to the receiver."""
        await super().async_added_to_hass()
        self.async_on_remove(
            receivers.subscribe(self.hass, self._receiver, self._heard)
        )
        if (main := self._runtime.main) is not None:
            main.listeners.append(self._from_codeset)
            self.async_on_remove(lambda: main.listeners.remove(self._from_codeset))

    @callback
    def _fire(self, name: str) -> None:
        if name in self._attr_event_types:
            self._trigger_event(name)
            self.async_write_ha_state()

    @callback
    def _from_codeset(self, labels: list[tuple[str, ...]]) -> None:
        self._fire(event_name(self._platform, labels[0]))

    @callback
    def _heard(self, signal: infrared.InfraredReceivedSignal) -> None:
        now = time.monotonic()
        for name in self._matcher.feed(signal.timings, now)[:1]:
            if now - self._runtime.sent.get(name, -ECHO_WINDOW_S) >= ECHO_WINDOW_S:
                self._fire(name)
