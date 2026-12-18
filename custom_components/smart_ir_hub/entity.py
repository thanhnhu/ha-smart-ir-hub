"""Shared behaviour: sending, listening to the real remote, device info."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from homeassistant.components import infrared
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import Event, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.restore_state import RestoreEntity

from . import library, protocols, receivers, sender
from .const import (
    CONF_CODE,
    CONF_CODESET,
    CONF_EMITTER,
    CONF_POWER_SENSOR,
    CONF_RECEIVER,
    DOMAIN,
    ECHO_WINDOW_S,
    POWER_THRESHOLD_W,
)
from .matcher import Matcher
from .runtime import options as entry_options

_LOGGER = logging.getLogger(__name__)


class SmartIrHubEntity(RestoreEntity):
    """One appliance controlled with the codes of one codeset.

    IR is one way: the state is what we sent, or what we heard the appliance's
    own remote send. It is never confirmed by the appliance.
    """

    _attr_has_entity_name = True
    _attr_name = None
    _attr_should_poll = False
    _attr_assumed_state = True

    def __init__(self, entry: ConfigEntry, data: dict[str, Any], matcher: Matcher | None) -> None:
        """Set up from a config entry and its loaded codeset."""
        options = entry_options(entry)
        self._emitter: str = options[CONF_EMITTER]
        self._receiver: str | None = options.get(CONF_RECEIVER)
        self._codes: dict[str, Any] = data["commands"]
        self._encoding: str = data["commandsEncoding"]
        self._matcher = matcher
        self._power_sensor: str | None = options.get(CONF_POWER_SENSOR)
        # Called with the labels of every press heard on the real remote.
        self.listeners: list = []
        self._lock = asyncio.Lock()
        self._sent: dict[tuple[str, ...], float] = {}
        self._unsubscribe = None
        self._attr_unique_id = entry.entry_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer=data.get("manufacturer"),
            model=" ".join(
                [
                    *([] if CONF_CODESET in options else [options[CONF_CODE]]),
                    ", ".join(data.get("supportedModels", [])),
                ]
            ),
        )

    async def async_added_to_hass(self) -> None:
        """Follow the availability of the emitter and subscribe to the receiver."""
        await super().async_added_to_hass()
        watched = [e for e in (self._emitter, self._receiver) if e]
        self.async_on_remove(
            async_track_state_change_event(self.hass, watched, self._infrared_changed)
        )
        self.async_on_remove(self._stop_listening)
        self._infrared_changed()
        if self._power_sensor:
            self.async_on_remove(
                async_track_state_change_event(
                    self.hass, [self._power_sensor], self._power_changed
                )
            )
            # After the subclass has restored its last state.
            self.hass.loop.call_soon(self._power_changed)

    @callback
    def _power_changed(self, event: Event | None = None) -> None:
        if (state := self.hass.states.get(self._power_sensor)) is None:
            return
        if state.state in ("on", "off"):
            running = state.state == "on"
        else:
            try:
                running = float(state.state) > POWER_THRESHOLD_W
            except ValueError:
                return
        self._set_power(running)
        self.async_write_ha_state()

    def _set_power(self, on: bool) -> None:
        """Adopt what the power sensor says."""

    @callback
    def _infrared_changed(self, event: Event | None = None) -> None:
        def usable(entity_id: str) -> bool:
            state = self.hass.states.get(entity_id)
            return state is not None and state.state != STATE_UNAVAILABLE

        # Only the emitter decides availability; a lost receiver just stops sync.
        self._attr_available = not sender.is_entity(self._emitter) or usable(self._emitter)
        if not self._receiver or not usable(self._receiver):
            self._stop_listening()
        elif self._unsubscribe is None and self._matcher is not None:
            self._unsubscribe = receivers.subscribe(
                self.hass, self._receiver, self._signal_received
            )
        if event is not None:
            self.async_write_ha_state()

    @callback
    def _stop_listening(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None

    @callback
    def _signal_received(self, signal: infrared.InfraredReceivedSignal) -> None:
        now = time.monotonic()
        labels = self._matcher.feed(signal.timings, now)
        # One code can have several labels (a single power button is both "on"
        # and "off"): if any of them was just sent, this is our own echo.
        if any(now - self._sent.get(l, -ECHO_WINDOW_S) < ECHO_WINDOW_S for l in labels):
            labels = []
        _LOGGER.debug(
            "%s heard %s, matched %s", self.entity_id, signal.timings, labels[:5]
        )
        if not labels:
            return
        for listener in self.listeners:
            listener(labels)
        if self._remote_pressed(labels):
            self.async_write_ha_state()

    @property
    def platform_name(self) -> str:
        """The entity platform of this appliance."""
        return type(self).__module__.rsplit(".", 1)[-1]

    @property
    def codes(self) -> dict[str, Any]:
        """The codes of the codeset."""
        return self._codes

    @property
    def button_keys(self) -> list[str]:
        """Keys of the codeset that get a button of their own."""
        return []

    async def async_press_key(self, key: str) -> None:
        """Send one key and apply it as if the real remote had sent it."""
        async with self._lock:
            await self._send(key)
            if self._remote_pressed([(key,)]):
                self.async_write_ha_state()

    def _remote_pressed(self, labels: list[tuple[str, ...]]) -> bool:
        """Apply what the real remote sent. Return True if the state changed."""
        raise NotImplementedError

    async def _send(self, *path: str) -> None:
        """Send the code found at `path` in the codeset."""
        code: Any = self._codes
        for key in path:
            code = code[key]
        self._sent[path] = time.monotonic()
        await sender.async_send(
            self.hass, self._emitter, code, self._encoding, self._context
        )
        self._sent[path] = time.monotonic()


async def async_load(hass, entry: ConfigEntry, platform: str) -> tuple[dict, Matcher | None]:
    """Load the codeset of an entry, with a matcher when it has a receiver."""
    options = entry_options(entry)

    def load() -> tuple[dict, Matcher | None]:
        data = options.get(CONF_CODESET) or library.load(platform, options[CONF_CODE])
        if not options.get(CONF_RECEIVER):
            return data, None
        if key := data.get("protocol"):
            return data, protocols.Matcher(key)
        return data, Matcher(library.timings_by_label(data))

    return await hass.async_add_executor_job(load)
