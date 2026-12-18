"""Switch an appliance off after some minutes."""

from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import dt as dt_util

from .runtime import Runtime, device_info


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the sleep timer of this appliance."""
    async_add_entities([SmartIrHubSleepTimer(entry)])


class SmartIrHubSleepTimer(NumberEntity, RestoreEntity):
    """Minutes until Home Assistant switches the appliance off; 0 cancels.

    Home Assistant does the counting, so it has to be running when time is up.
    """

    _attr_has_entity_name = True
    _attr_translation_key = "sleep_timer"
    _attr_should_poll = False
    _attr_native_min_value = 0
    _attr_native_max_value = 720
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_mode = NumberMode.BOX

    def __init__(self, entry: ConfigEntry) -> None:
        """Start without a timer."""
        self._runtime: Runtime = entry.runtime_data
        self._attr_unique_id = f"{entry.entry_id}_sleep_timer"
        self._attr_device_info = device_info(entry)
        self._attr_native_value = 0
        self._deadline: datetime | None = None
        self._cancel = None

    @property
    def extra_state_attributes(self) -> dict[str, str | None]:
        """When the appliance will be switched off."""
        return {"off_at": self._deadline.isoformat() if self._deadline else None}

    async def async_added_to_hass(self) -> None:
        """Resume a timer that is still in the future."""
        await super().async_added_to_hass()
        self.async_on_remove(self._stop)
        if last := await self.async_get_last_state():
            text = last.attributes.get("off_at")
            deadline = dt_util.parse_datetime(text) if text else None
            if deadline and deadline > dt_util.utcnow():
                self._start(deadline, round((deadline - dt_util.utcnow()).total_seconds() / 60))

    @callback
    def _stop(self) -> None:
        if self._cancel:
            self._cancel()
        self._cancel = self._deadline = None

    def _start(self, deadline: datetime, minutes: float) -> None:
        self._stop()
        self._deadline = deadline
        self._attr_native_value = minutes
        self._cancel = async_track_point_in_utc_time(self.hass, self._expired, deadline)

    async def _expired(self, now: datetime) -> None:
        self._cancel = self._deadline = None
        self._attr_native_value = 0
        self.async_write_ha_state()
        main = self._runtime.main
        await self.hass.services.async_call(
            main.platform_name, "turn_off", {"entity_id": main.entity_id}
        )

    async def async_set_native_value(self, value: float) -> None:
        """Start, change or cancel the timer."""
        if value:
            self._start(dt_util.utcnow() + timedelta(minutes=value), value)
        else:
            self._stop()
            self._attr_native_value = 0
        self.async_write_ha_state()
