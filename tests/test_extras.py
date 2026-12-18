"""Protocol air conditioners, power sensor, events, sleep timer, other transmitters."""

from __future__ import annotations

import asyncio
import base64
from datetime import timedelta
import json

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.smart_ir_hub import (
    capture,
    importing,
    irdata,
    library,
    matcher,
    online,
    protocols,
    receivers,
    sender,
)
from custom_components.smart_ir_hub.const import DOMAIN

from .test_smart_ir_hub import (  # noqa: F401
    EMITTER,
    RECEIVER,
    _custom,
    add,
    call,
    heard,
    ir,
    timings,
)


def states(protocol):
    swings = protocol.swings or (None,)
    for mode in protocol.modes:
        for fan in protocol.fans:
            for swing in swings:
                temp = str(protocol.min_temp + 5)
                yield (mode, fan, *([swing] if swing else []), temp)


@pytest.mark.parametrize("key", list(protocols.PROTOCOLS))
def test_protocol_round_trip(key: str) -> None:
    """What we generate is read back as the same state."""
    protocol = protocols.PROTOCOLS[key]
    wrong = []
    for state in [*states(protocol), protocols.OFF]:
        signal = protocol.command(state).get_raw_timings()
        got = protocol.parse(signal)
        # Modes without a temperature of their own may read back another one.
        # Some protocols fix the fan or the temperature outside cool and heat.
        if got is None or got[0] != state[0] or (state[0] in ("cool", "heat") and got != state):
            wrong.append((state, got))
    assert not wrong, f"{len(wrong)}: {wrong[:4]}"


async def _protocol_ac(hass, key="gree", **data) -> str:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="ac",
        data={
            "platform": "climate",
            "codeset": protocols.codeset(key),
            "emitter": EMITTER,
            "receiver": RECEIVER,
            **data,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return "climate.ac"


async def test_protocol_climate_sends_and_follows(hass: HomeAssistant, ir) -> None:  # noqa: F811
    emitter, receiver = ir
    entity = await _protocol_ac(hass)
    await call(hass, "climate", "set_hvac_mode", entity, hvac_mode="cool")
    assert len(emitter.sent) == 1
    signal = protocols.PROTOCOLS["gree"].command(("heat", "high", "off", "22")).get_raw_timings()
    receiver.press(signal)
    await hass.async_block_till_done()
    state = hass.states.get(entity)
    assert (state.state, state.attributes["temperature"]) == ("heat", 22)
    assert hass.states.get("event.ac_remote").attributes["event_type"] == "heat"


async def test_power_sensor_corrects_the_state(hass: HomeAssistant, ir) -> None:  # noqa: F811
    hass.states.async_set("sensor.plug", "0.4")
    entity = await _protocol_ac(hass, power_sensor="sensor.plug")
    hass.states.async_set("sensor.plug", "600")
    await hass.async_block_till_done()
    assert hass.states.get(entity).state != "off"
    hass.states.async_set("sensor.plug", "0.4")
    await hass.async_block_till_done()
    assert hass.states.get(entity).state == "off"


async def test_every_key_of_a_codeset_fires_an_event(hass: HomeAssistant, ir) -> None:  # noqa: F811
    _, receiver = ir
    await add(hass, "fan", "9001")
    receiver.press(heard(timings("fan", "9001", "timer")))
    await hass.async_block_till_done()
    state = hass.states.get("event.fan_9001_remote")
    assert state.attributes["event_type"] == "timer"


async def test_sleep_timer(hass: HomeAssistant, ir) -> None:  # noqa: F811
    entity = await _protocol_ac(hass)
    await call(hass, "climate", "set_hvac_mode", entity, hvac_mode="cool")
    await call(hass, "number", "set_value", "number.ac_sleep_timer", value=30)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=31))
    await hass.async_block_till_done()
    assert hass.states.get(entity).state == "off"


def test_broadlink_and_tuya_encodings() -> None:
    signal = timings("fan", "9001", "power")
    back, _ = irdata.decode(irdata.to_broadlink(signal), "Base64")
    assert all(map(matcher.same, matcher.frames(back), matcher.frames(signal)))
    packed, raw, i = base64.b64decode(irdata.to_tuya(signal)), b"", 0
    while i < len(packed):
        size = packed[i] + 1
        raw, i = raw + packed[i + 1 : i + 1 + size], i + 1 + size
    values = [int.from_bytes(raw[n : n + 2], "little") for n in range(0, len(raw), 2)]
    assert values == [abs(v) for v in signal]


async def test_mqtt_and_broadlink_transmitters(hass: HomeAssistant, ir) -> None:  # noqa: F811
    published, commands = [], []
    hass.services.async_register("mqtt", "publish", lambda c: published.append(c.data))
    hass.services.async_register("remote", "send_command", lambda c: commands.append(c.data))
    hass.states.async_set("remote.rm4", "on")
    for title, emitter in (("a", "mqtt:zigbee2mqtt/ir/set"), ("b", "remote.rm4")):
        entry = MockConfigEntry(
            domain=DOMAIN,
            title=title,
            data={"platform": "media_player", "code": "1060", "emitter": emitter},
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    for name in ("a", "b"):
        await call(hass, "media_player", "volume_up", f"media_player.{name}")
    assert "ir_code_to_send" in json.loads(published[0]["payload"])
    assert commands[0]["command"].startswith("b64:")


async def _start(hass, *steps):
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": "user"})
    for step in steps:
        result = await flow.async_configure(result["flow_id"], {"next_step_id": step})
    return flow, result


async def test_add_by_protocol(hass: HomeAssistant, ir) -> None:  # noqa: F811
    emitter, _ = ir
    flow, result = await _start(hass, "air", "climate", "protocol")
    result = await flow.async_configure(
        result["flow_id"], {"code": "protocol:gree", "emitter": EMITTER, "name": "AC"}
    )
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "send_test"})
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "save"})
    await hass.async_block_till_done()
    assert result["data"]["codeset"]["protocol"] == "gree" and len(emitter.sent) == 1
    assert hass.states.get("climate.ac").attributes["swing_modes"] == ["off", "vertical"]


async def test_import_and_paste(hass: HomeAssistant, ir) -> None:  # noqa: F811
    emitter, _ = ir
    flow, result = await _start(hass, "import")
    pronto = irdata.to_pronto(timings("fan", "9001", "power"))
    bad = await flow.async_configure(
        result["flow_id"], {"name": "X", "text": "hello", "emitter": EMITTER}
    )
    assert bad["errors"] == {"text": "bad_code"}
    text = json.dumps(library.load("fan", "9001"))
    result = await flow.async_configure(
        result["flow_id"], {"name": "Mine", "text": text, "emitter": EMITTER}
    )
    await hass.async_block_till_done()
    assert result["data"]["platform"] == "fan"
    assert hass.states.get("fan.mine") is not None

    entry = result["result"]
    options = hass.config_entries.options
    step = await options.async_init(entry.entry_id)
    step = await options.async_configure(step["flow_id"], {"next_step_id": "paste"})
    step = await options.async_configure(step["flow_id"], {"text": pronto})
    assert step["errors"] == {"name": "name_needed"}
    step = await options.async_configure(step["flow_id"], {"name": "Extra", "text": pronto})
    await options.async_configure(step["flow_id"], {"next_step_id": "finish"})
    await hass.async_block_till_done()
    await call(hass, "button", "press", "button.mine_extra")
    assert len(emitter.sent) == 1


def test_single_code_formats() -> None:
    signal = timings("fan", "9001", "power")
    for text in (
        irdata.to_pronto(signal),
        irdata.to_broadlink(signal),
        ", ".join(str(v) for v in signal),
    ):
        code = importing.parse(text).keys[""]
        back, _ = irdata.decode(code, "Pronto")
        assert all(map(matcher.same, matcher.frames(back), matcher.frames(signal))), text[:20]


async def test_reconfigure(hass: HomeAssistant, ir) -> None:  # noqa: F811
    await add(hass, "fan", "9001")
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"emitter": "zigbee2mqtt/ir/set", "code": "9001", "power_sensor": "sensor.plug"},
    )
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert entry.data["emitter"] == "mqtt:zigbee2mqtt/ir/set"
    assert "receiver" not in entry.data
    assert entry.data["power_sensor"] == "sensor.plug"


SUB_FILE = """Filetype: Flipper SubGhz RAW File
Version: 1
Frequency: 433920000
Preset: FuriHalSubGhzPresetOok650Async
Protocol: RAW
RAW_Data: 350 -700 350 -700 700 -350
RAW_Data: 350 -9000
"""


async def test_radio_keys_are_sent_as_radio(hass: HomeAssistant, ir, monkeypatch) -> None:  # noqa: F811
    from homeassistant.components import radio_frequency

    sent = []

    async def send(hass, entity, command, context=None):
        sent.append((entity, command.frequency, command.get_raw_timings()))

    monkeypatch.setattr(radio_frequency, "async_send_command", send)
    code = importing.parse(SUB_FILE).keys[""]
    await sender.async_send(hass, "radio_frequency.tx", code, "Pronto")
    assert sent[0][1] == 433920000 and len(sent[0][2]) == 8
    with pytest.raises(HomeAssistantError):
        await sender.async_send(hass, EMITTER, code, "Pronto")


async def test_panel_commands(hass: HomeAssistant, ir, hass_ws_client) -> None:  # noqa: F811
    emitter, _ = ir
    assert await async_setup_component(hass, "websocket_api", {})
    await add(hass, "fan", "9001")
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    client = await hass_ws_client(hass)

    async def ws(command: str, **data):
        await client.send_json_auto_id({"type": f"{DOMAIN}/{command}", **data})
        reply = await client.receive_json()
        await hass.async_block_till_done()
        return reply

    (device,) = (await ws("list"))["result"]
    assert device["entity_id"] == "fan.fan_9001" and device["device_id"]
    this = {"entry_id": entry.entry_id}
    pronto = irdata.to_pronto(timings("fan", "9001", "power"))
    assert (await ws("add", **this, name="Mine", text=pronto))["success"]
    assert (await ws("rename", **this, key="Mine", name="Yours"))["success"]
    await call(hass, "button", "press", "button.fan_9001_yours")
    assert len(emitter.sent) == 1
    exported = (await ws("export", **this))["result"]
    assert list(exported["keys"]) == ["Yours"]
    again = importing.parse(json.dumps(exported))
    assert again.platform == "fan" and list(again.keys) == ["Yours"]
    assert (await ws("delete", **this, key="Yours"))["success"]
    assert not (await ws("delete", **this, key="Yours"))["success"]


@pytest.mark.parametrize(
    ("language", "first", "place", "media"),
    [("en", "air", 2, "projector"), ("vi", "switch", 0, "receiver")],
)
async def test_menu_is_grouped_and_alphabetical(
    hass: HomeAssistant, ir, language, first, place, media  # noqa: F811
) -> None:
    hass.config.language = language
    flow, result = await _start(hass)
    options = result["menu_options"]
    assert options[0] == first and options[-4:] == ["divider", "more", "import", "custom"]
    assert len(options) == 9
    again = await flow.async_configure(result["flow_id"], {"next_step_id": "divider"})
    assert again["step_id"] == "user"
    _, group = await _start(hass, "media")
    assert len(group["menu_options"]) == 6
    assert group["menu_options"][place] == media


async def test_tuya_transmitters(hass: HomeAssistant, ir) -> None:  # noqa: F811
    calls = []
    for domain, name in (("tuya", "send_ir_code"), ("localtuya", "set_dp"), ("remote", "send_command")):
        hass.services.async_register(domain, name, lambda c: calls.append((c.domain, c.data)))
    remote = er.async_get(hass).async_get_or_create("remote", "tuya_local", "x").entity_id
    signal = timings("fan", "9001", "power")
    for emitter in ("tuya:abc", "localtuya:abc:201", remote):
        await sender.async_send(hass, emitter, irdata.to_pronto(signal), "Pronto")
    await hass.async_block_till_done()
    assert [c[0] for c in calls] == ["tuya", "localtuya", "remote"]
    code = calls[0][1]["code"]
    assert calls[1][1] == {"device_id": "abc", "dp": 201, "value": code}
    assert calls[2][1]["command"] == f"b64:{code}"


async def test_learn_and_follow_radio(hass: HomeAssistant, ir, monkeypatch) -> None:  # noqa: F811
    listeners = []

    def subscribe(hass, receiver, heard_):
        listeners.append(heard_)
        return lambda: listeners.remove(heard_)

    monkeypatch.setattr(receivers, "subscribe", subscribe)
    signal = [350, -700, 700, -350] * 12 + [350, -9000]

    class Heard:
        timings = signal
        frequency = 315_000_000

    task = hass.async_create_task(capture.async_capture_code(hass, "radio_frequency.rx"))
    await asyncio.sleep(0)
    listeners[0](Heard())
    code = await task
    assert code.startswith("rf:315000000:350,-700,")
    back, frequency = irdata.decode(code, "Pronto")
    assert back == signal and frequency == 315_000_000


async def test_panel_sources(hass: HomeAssistant, ir, hass_ws_client, monkeypatch) -> None:  # noqa: F811
    async def tree(hass, source=online.MAIN_SOURCE):
        if source == "me/broken":
            raise online.OnlineError("404")
        return [] if source == "me/empty" else ["TVs/Acme/X.ir"]

    monkeypatch.setattr(online, "async_tree", tree)
    assert await async_setup_component(hass, "websocket_api", {})
    await add(hass, "fan", "9001")
    client = await hass_ws_client(hass)

    async def ws(command: str, **data):
        await client.send_json_auto_id({"type": f"{DOMAIN}/{command}", **data})
        return await client.receive_json()

    for bad in ("nonsense", "me/empty", "me/broken"):
        assert not (await ws("add_source", source=bad))["success"], bad
    assert (await ws("add_source", source="https://github.com/me/codes"))["success"]
    bundled, main, mine = (await ws("sources"))["result"]
    assert bundled["count"] > 500 and main["name"] == online.MAIN_SOURCE
    assert mine == {"name": "me/codes", "removable": True, "count": 1}
    assert (await ws("remove_source", source="me/codes"))["success"]
    assert len((await ws("sources"))["result"]) == 2
