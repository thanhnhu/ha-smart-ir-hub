"""Learning, identifying by remote, online files and lights."""

from __future__ import annotations

import asyncio
import json

from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.smart_ir_hub import flipper, identify, irdata, library, matcher, online
from custom_components.smart_ir_hub.const import DOMAIN

from .test_smart_ir_hub import (  # noqa: F401
    EMITTER,
    RECEIVER,
    _custom,
    add,
    call,
    heard,
    ir,
    path_to,
    timings,
)

# A NEC press: header, 32 bits, stop.
KEY = flipper.encode("NEC", 0x04, 0x08)[0][:-1]

FLIPPER_FILE = """Filetype: IR signals file
Version: 1
#
name: Power
type: parsed
protocol: NECext
address: 04 FB 00 00
command: 08 F7 00 00
#
name: Raw key
type: raw
frequency: 38000
duty_cycle: 0.33
data: 9000 4500 560 560 560 560 560 560 560 560 560
#
name: Exotic
type: parsed
protocol: Kaseikyo
address: 00 00 00 00
command: 00 00 00 00
"""


def test_flipper_file() -> None:
    found, skipped = flipper.parse(FLIPPER_FILE)
    assert list(found) == ["Power", "Raw key"]
    assert skipped == ["Exotic"]
    # NECext with these bytes is the plain NEC frame of address 4, command 8.
    assert found["Power"][0] == flipper.encode("NEC", 4, 8)[0]


def test_encoders_match_the_protocols() -> None:
    for protocol in ("NEC", "Samsung32", "SIRC", "SIRC15", "SIRC20", "RC5", "RC6"):
        signal, carrier = flipper.encode(protocol, 1, 2)
        assert signal[0] > 0 and all(a * b < 0 for a, b in zip(signal, signal[1:])), protocol
        assert 36000 <= carrier <= 40000


def test_pronto_round_trip() -> None:
    back, carrier = irdata.decode(irdata.to_pronto(KEY, 38000), "Pronto")
    assert abs(carrier - 38000) < 500
    assert matcher.frames(back) and all(map(matcher.same, matcher.frames(back), matcher.frames(KEY)))


def test_identify_by_one_press() -> None:
    signal = heard(timings("fan", "9001", "power"))
    assert "9001" in {m.code for m in identify.search("fan", signal)}
    assert identify.search("fan", KEY[:6]) == []


async def _press_until_done(hass, flow, result, receiver, signal):
    assert result["type"] is FlowResultType.SHOW_PROGRESS
    await asyncio.sleep(0)
    receiver.press(signal)
    await hass.async_block_till_done()
    return await flow.async_configure(result["flow_id"])


async def test_learn_keys_of_another_appliance(hass: HomeAssistant, ir) -> None:  # noqa: F811
    emitter, receiver = ir
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": "user"})
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "custom"})
    result = await flow.async_configure(
        result["flow_id"], {"name": "Box", "emitter": EMITTER, "receiver": RECEIVER}
    )
    entry = result["result"]
    await hass.async_block_till_done()

    options = hass.config_entries.options
    result = await options.async_init(entry.entry_id)
    result = await options.async_configure(result["flow_id"], {"next_step_id": "learn"})
    result = await options.async_configure(result["flow_id"], {"name": "Play"})
    result = await _press_until_done(hass, options, result, receiver, heard(KEY))
    assert result["type"] is FlowResultType.MENU
    result = await options.async_configure(result["flow_id"], {"next_step_id": "finish"})
    await hass.async_block_till_done()

    await call(hass, "button", "press", "button.box_play")
    assert len(emitter.sent) == 1
    assert matcher.same(matcher.frames(emitter.sent[0])[0], matcher.frames(KEY)[0])

    (event,) = hass.states.async_entity_ids("event")
    entry.runtime_data.sent.clear()
    await asyncio.sleep(0.5)
    receiver.press(heard(KEY))
    await hass.async_block_till_done()
    assert hass.states.get(event).attributes["event_type"] == "Play"


async def test_find_code_set_by_pressing(hass: HomeAssistant, ir) -> None:  # noqa: F811
    _, receiver = ir
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": "user"})
    for step in (*path_to("fan"), "identify"):
        result = await flow.async_configure(result["flow_id"], {"next_step_id": step})
    result = await flow.async_configure(
        result["flow_id"], {"emitter": EMITTER, "receiver": RECEIVER}
    )
    result = await _press_until_done(
        hass, flow, result, receiver, heard(timings("fan", "9001", "power"))
    )
    assert result["step_id"] == "matches"
    result = await flow.async_configure(result["flow_id"], {"code": "9001"})
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "save"})
    assert result["data"]["code"] == "9001"


def _online(monkeypatch, path: str) -> None:
    async def tree(hass, source=online.MAIN_SOURCE):
        return [path, "TVs/Other/Other_Y.ir", "Cameras/Canon/EOS.ir"]

    async def download(hass, path):
        return FLIPPER_FILE

    monkeypatch.setattr(online, "async_tree", tree)
    monkeypatch.setattr(online, "async_download", download)


async def _pick(hass, kind: str, brand: str, path: str):
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": "user"})
    for step in path_to(kind):
        result = await flow.async_configure(result["flow_id"], {"next_step_id": step})
    if kind in library.PLATFORMS:
        result = await flow.async_configure(result["flow_id"], {"next_step_id": "brand"})
    result = await flow.async_configure(result["flow_id"], {"brand": brand})
    result = await flow.async_configure(
        result["flow_id"], {"code": f"online:{path}", "emitter": EMITTER}
    )
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "send_test"})
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "save"})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    return result


async def test_online_speaker(hass: HomeAssistant, ir, monkeypatch) -> None:  # noqa: F811
    emitter, _ = ir
    path = "Speakers/Acme/Acme_X.ir"
    _online(monkeypatch, path)
    await _pick(hass, "speaker", "Acme", path)

    state = hass.states.get("media_player.acme_acme_x")
    assert state.attributes["device_class"] == "speaker"
    await call(hass, "media_player", "turn_on", state.entity_id)
    assert len(emitter.sent) == 2  # the test send and this one
    assert hass.states.async_entity_ids("button") == ["button.acme_acme_x_raw_key"]


async def test_online_buttons_only(hass: HomeAssistant, ir, monkeypatch) -> None:  # noqa: F811
    path = "ACs/Acme/Acme_X.ir"
    _online(monkeypatch, path)
    result = await _pick(hass, "climate", "Acme", path)
    assert result["data"]["platform"] == "custom"
    assert sorted(hass.states.async_entity_ids("button")) == [
        "button.acme_acme_x_power",
        "button.acme_acme_x_raw_key",
    ]


def test_online_files_by_kind() -> None:
    paths = ["TVs/Acme/X.ir", "SoundBars/Acme/Y.ir", "Cameras/Canon/EOS.ir"]
    assert online.files("speaker", paths) == [("Acme", "Y", paths[1])]
    assert online.files("more", paths) == [("Cameras / Canon", "EOS", paths[2])]


async def test_light(hass: HomeAssistant, ir) -> None:  # noqa: F811
    emitter, _ = ir
    entity = await add(hass, "light", "1080")
    await call(hass, "light", "turn_on", entity)
    assert hass.states.get(entity).state == "on"
    buttons = hass.states.async_entity_ids("button")
    assert any(b.endswith("_brighter") for b in buttons)
    await call(hass, "button", "press", next(b for b in buttons if b.endswith("_brighter")))
    assert len(emitter.sent) == 2


def test_search_index_is_up_to_date() -> None:
    """Fails when codesets change without running tools/build_index.py."""
    index = json.loads(identify.INDEX_FILE.read_text(encoding="utf-8"))
    for platform in library.PLATFORMS:
        assert set(index[platform]) == {m.code for m in library.models(platform)}, platform
    data = library.load("fan", "9001")
    signals = (t for _, t in library.timings_by_label(data))
    assert index["fan"]["9001"] == identify.prefixes(signals)


async def test_switch_with_one_toggle_key(hass: HomeAssistant, ir) -> None:  # noqa: F811
    emitter, receiver = ir
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": "user"})
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "switch"})
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "switch_learn"})
    result = await flow.async_configure(
        result["flow_id"], {"name": "Lamp", "emitter": EMITTER, "receiver": RECEIVER}
    )
    result = await _press_until_done(hass, flow, result, receiver, heard(KEY))
    assert result["step_id"] == "switch_keys"
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "learned_save"})
    await hass.async_block_till_done()

    await call(hass, "switch", "turn_on", "switch.lamp")
    await call(hass, "switch", "turn_on", "switch.lamp")
    assert len(emitter.sent) == 1  # a second toggle would switch it off
    # Hearing our own toggle must not flip the state back.
    receiver.press(heard(emitter.sent[0]))
    await hass.async_block_till_done()
    assert hass.states.get("switch.lamp").state == "on"


async def test_added_source(hass: HomeAssistant, ir, monkeypatch) -> None:  # noqa: F811
    async def tree(hass, source=online.MAIN_SOURCE):
        if source == online.MAIN_SOURCE:
            return ["TVs/Acme/X.ir", "Fans/Acme/F.ir"]
        return ["TVs/Zed/Z.ir", "Fans/Zed/G.ir", "mine/Desk.ir"]

    monkeypatch.setattr(online, "async_tree", tree)
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": "user"})
    for step in path_to("projector"):
        result = await flow.async_configure(result["flow_id"], {"next_step_id": step})
    result = await flow.async_configure(
        result["flow_id"], {"sources": ["https://github.com/me/codes"]}
    )
    assert result["step_id"] == "brand" and not result["errors"]
    assert await online.async_sources(hass) == ["me/codes"]
    # Unsorted folders are offered everywhere, other known kinds are not.
    found = online.extra_files("media_player", "me/codes", await tree(hass, "me/codes"),
                               await tree(hass))
    assert [f[2] for f in found] == ["me/codes::TVs/Zed/Z.ir", "me/codes::mine/Desk.ir"]
    result = await flow.async_configure(
        result["flow_id"], {"sources": ["not a repo"]}
    )
    assert result["errors"] == {"sources": "bad_source"}


async def test_learn_a_screen(hass: HomeAssistant, ir) -> None:  # noqa: F811
    emitter, receiver = ir
    up, down = (flipper.encode("NEC", 4, key)[0][:-1] for key in (1, 2))
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": "user"})
    assert result["menu_options"][-4:] == ["divider", "more", "import", "custom"]
    for step in ("screen", "screen_learn"):
        result = await flow.async_configure(result["flow_id"], {"next_step_id": step})
    result = await flow.async_configure(
        result["flow_id"], {"name": "Screen", "emitter": EMITTER, "receiver": RECEIVER}
    )
    result = await _press_until_done(hass, flow, result, receiver, heard(up))
    result = await _press_until_done(hass, flow, result, receiver, heard(down))
    assert result["step_id"] == "screen_keys"
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "learned_save"})
    await hass.async_block_till_done()

    await call(hass, "cover", "close_cover", "cover.screen")
    assert hass.states.get("cover.screen").state == "closed"
    await asyncio.sleep(0.5)
    receiver.press(heard(up))
    await hass.async_block_till_done()
    assert hass.states.get("cover.screen").state == "open"


def test_online_screens_and_switches() -> None:
    paths = ["Projectors/EliteScreens/Elite_Screens.ir", "Projectors/Acer/X.ir",
             "Miscellaneous/Prozor/Prozor_HDMI_Switch.ir", "Cameras/Canon/EOS.ir"]
    assert [f[2] for f in online.files("screen", paths)] == paths[:1]
    assert [f[2] for f in online.files("switch", paths)] == paths[2:3]
    # Sharing folders does not take them away from the other kinds.
    assert len(online.files("projector", paths)) == 2
    assert paths[2] in [f[2] for f in online.files("more", paths)]
    text = "name: Up\ntype: parsed\nprotocol: NEC\naddress: 04 00 00 00\ncommand: 01 00 00 00\n"
    text += text.replace("Up", "Down").replace("command: 01", "command: 02")
    platform, data = online.codeset("screen", "Elite", paths[0], text)
    assert platform == "cover" and list(data["commands"]) == ["open", "close"]
