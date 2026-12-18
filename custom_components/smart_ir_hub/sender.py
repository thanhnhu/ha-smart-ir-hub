"""Send a code through a Home Assistant infrared emitter."""

from __future__ import annotations

import asyncio
import json

from infrared_protocols.commands import Command

from homeassistant.components import infrared
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from . import irdata
from .const import SEND_GAP_S


MQTT_PREFIX = "mqtt:"
# "tuya:<device id>" (cloud) and "localtuya:<device id>:<data point>".
TUYA_PREFIX = "tuya:"
LOCALTUYA_PREFIX = "localtuya:"
# Integrations whose remote entities take Tuya codes.
TUYA_REMOTES = ("tuya", "tuya_local", "localtuya")


def is_entity(emitter: str) -> bool:
    """Return False for a transmitter addressed by a topic or device id."""
    return not emitter.startswith((MQTT_PREFIX, TUYA_PREFIX, LOCALTUYA_PREFIX))


async def _service(hass: HomeAssistant, domain: str, name: str, data: dict, context) -> None:
    await hass.services.async_call(domain, name, data, blocking=True, context=context)


def _is_tuya_remote(hass: HomeAssistant, entity_id: str) -> bool:
    entry = er.async_get(hass).async_get(entity_id)
    return entry is not None and entry.platform in TUYA_REMOTES


async def _transmit(
    hass: HomeAssistant, emitter: str, timings: list[int], modulation: int, context
) -> None:
    if emitter.startswith(MQTT_PREFIX):
        # Zigbee2MQTT blasters such as ZS06 / UFO-R11.
        topic = emitter.removeprefix(MQTT_PREFIX)
        payload = json.dumps({"ir_code_to_send": irdata.to_tuya(timings)})
        await _service(hass, "mqtt", "publish", {"topic": topic, "payload": payload}, context)
    elif emitter.startswith(TUYA_PREFIX):
        data = {"device_id": emitter.removeprefix(TUYA_PREFIX), "code": irdata.to_tuya(timings)}
        await _service(hass, "tuya", "send_ir_code", data, context)
    elif emitter.startswith(LOCALTUYA_PREFIX):
        device, _, point = emitter.removeprefix(LOCALTUYA_PREFIX).rpartition(":")
        data = {"device_id": device, "dp": int(point), "value": irdata.to_tuya(timings)}
        await _service(hass, "localtuya", "set_dp", data, context)
    elif emitter.startswith("remote."):
        # Both kinds take "b64:", each with the encoding of its own hardware.
        encode = irdata.to_tuya if _is_tuya_remote(hass, emitter) else irdata.to_broadlink
        data = {"entity_id": emitter, "command": f"b64:{encode(timings)}"}
        await _service(hass, "remote", "send_command", data, context)
    else:
        await infrared.async_send_command(
            hass, emitter, _RawCommand(timings, modulation), context
        )


async def _send_radio(hass: HomeAssistant, emitter: str, code: str, context) -> None:
    if not emitter.startswith("radio_frequency."):
        raise HomeAssistantError("A radio code needs a radio frequency transmitter")
    from homeassistant.components import radio_frequency
    from rf_protocols.commands.ook import OOKCommand

    frequency, timings = code.removeprefix(irdata.RF_PREFIX).split(":")
    command = OOKCommand(
        frequency=int(frequency), timings=[int(v) for v in timings.split(",")]
    )
    await radio_frequency.async_send_command(hass, emitter, command, context)


class _RawCommand(Command):
    def __init__(self, timings: list[int], modulation: int) -> None:
        super().__init__(modulation=modulation)
        self._timings = timings

    def get_raw_timings(self) -> list[int]:
        return self._timings


async def async_send(
    hass: HomeAssistant,
    emitter: str,
    code: str | list,
    encoding: str,
    context: Context | None = None,
    modulation: int | None = None,
) -> None:
    """Send one code, or each code of a list in turn."""
    if isinstance(code, str) and code.startswith(irdata.RF_PREFIX):
        await _send_radio(hass, emitter, code, context)
        return
    sequence = code if isinstance(code, list) and encoding != "Raw" else [code]
    for index, item in enumerate(sequence):
        try:
            timings, carrier = irdata.decode(item, encoding)
        except irdata.CodeError as err:
            raise HomeAssistantError(str(err)) from err
        if index:
            await asyncio.sleep(SEND_GAP_S)
        await _transmit(hass, emitter, timings, modulation or carrier, context)
