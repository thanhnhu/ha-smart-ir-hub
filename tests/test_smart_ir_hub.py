"""End to end through Home Assistant, with a fake emitter and receiver."""

from __future__ import annotations

import json
from pathlib import Path

from pytest_homeassistant_custom_component.common import MockConfigEntry
import pytest

from homeassistant.components import infrared
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.entity_component import EntityComponent
from homeassistant.setup import async_setup_component

from custom_components.smart_ir_hub import irdata, library, matcher, online
from custom_components.smart_ir_hub.config_flow import GROUPS
from custom_components.smart_ir_hub.const import DOMAIN

ROOT = Path(__file__).parents[1] / "custom_components" / "smart_ir_hub"
EMITTER, RECEIVER = "infrared.test_tx", "infrared.test_rx"


class Emitter(infrared.InfraredEmitterEntity):
    """Records what was sent."""

    _attr_name = "test tx"
    _attr_unique_id = "tx"
    entity_id = EMITTER

    def __init__(self) -> None:
        self.sent: list[list[int]] = []

    async def async_send_command(self, command) -> None:
        self.sent.append(command.get_raw_timings())


class Receiver(infrared.InfraredReceiverEntity):
    """Lets a test press the real remote."""

    _attr_name = "test rx"
    _attr_unique_id = "rx"
    entity_id = RECEIVER

    def press(self, timings: list[int]) -> None:
        self._handle_received_signal(infrared.InfraredReceivedSignal(timings=timings))


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations, monkeypatch):
    """Load integrations from custom_components, and stay off the network."""

    async def tree(hass, source=None):
        return []

    monkeypatch.setattr(online, "async_tree", tree)


@pytest.fixture
async def ir(hass: HomeAssistant):
    """A transmitter and a receiver."""
    assert await async_setup_component(hass, "infrared", {})
    component: EntityComponent = hass.data[infrared.DATA_COMPONENT]
    emitter, receiver = Emitter(), Receiver()
    await component.async_add_entities([emitter, receiver])
    return emitter, receiver


def timings(platform: str, code: str, *path: str) -> list[int]:
    """The timings of one code of the library."""
    data = library.load(platform, code)
    value = data["commands"]
    for key in path:
        value = value[key]
    return irdata.decode(value, data["commandsEncoding"])[0]


def split_at_idle(signal: list[int], idle: int = 10000) -> list[list[int]]:
    """Cut a signal the way a receiver with a short idle time does."""
    parts, current = [], []
    for value in signal:
        current.append(value)
        if value < -idle:
            parts.append(current)
            current = []
    return [*parts, current] if current else parts


def heard(signal: list[int]) -> list[int]:
    """Add the distortion of a demodulating receiver: long marks, short spaces."""
    return [v + 80 for v in signal]


async def add(hass, platform: str, code: str) -> str:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=f"{platform} {code}",
        data={"platform": platform, "code": code, "emitter": EMITTER, "receiver": RECEIVER},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return f"{platform}.{platform}_{code}"


def path_to(kind: str) -> list[str]:
    """The menu choices that lead to a kind of appliance."""
    group = next((g for g, kinds in GROUPS.items() if kind in kinds), None)
    return [group, kind] if group else [kind]


async def call(hass, domain: str, service: str, entity_id: str, **data) -> None:
    await hass.services.async_call(
        domain, service, {"entity_id": entity_id, **data}, blocking=True
    )


def test_listed_models_decode() -> None:
    """Files offered in the UI must be mostly usable; radio-only files are hidden."""
    broken = []
    for platform in library.PLATFORMS:
        for model in library.models(platform):
            data = library.load(platform, model.code)
            # "[]" marks a state the file simply has no code for.
            total = sum(
                1
                for _, c in library.walk(data["commands"])
                if not isinstance(c, list) and c != "[]"
            )
            good = sum(1 for _ in library.timings_by_label(data))
            if total and good < total * 0.9:
                broken.append(f"{platform}/{model.code} {good}/{total}")
    assert not broken
    assert "1000" not in {m.code for m in library.models("fan")}


def test_translations_cover_the_same_keys() -> None:
    def keys(node, prefix=""):
        if not isinstance(node, dict):
            return {prefix}
        return set().union(*(keys(v, f"{prefix}.{k}") for k, v in node.items()))

    load = lambda name: keys(json.loads((ROOT / name).read_text(encoding="utf-8")))
    assert load("strings.json") == load("translations/en.json") == load("translations/vi.json")


@pytest.mark.parametrize("split", [False, True])
def test_samsung_states_are_told_apart(split: bool) -> None:
    """Every state of the Samsung set is recognised, whole or cut in pieces."""
    data = library.load("climate", "1408")
    codes = dict(library.timings_by_label(data))
    match = matcher.Matcher(codes.items())
    now = 0.0
    wrong = []
    for label, signal in codes.items():
        now += 5
        signal = heard(signal)
        found = []
        for part in split_at_idle(signal) if split else [signal]:
            found += match.feed(part, now)
        # Other states may share the code, but nothing else may be reported.
        want = matcher.frames(codes[label])
        if label not in found or not all(
            len(got := matcher.frames(codes[other])) == len(want)
            and all(map(matcher.same, got, want))
            for other in found
        ):
            wrong.append((label, found[:3]))
    assert not wrong, f"{len(wrong)} of {len(codes)}: {wrong[:5]}"


async def test_climate_send_and_sync(hass, ir) -> None:
    emitter, receiver = ir
    entity = await add(hass, "climate", "1408")

    await call(hass, "climate", "set_hvac_mode", entity, hvac_mode="cool")
    assert emitter.sent
    assert hass.states.get(entity).state == "cool"

    for part in split_at_idle(heard(timings("climate", "1408", "dry", "low", "swing", "20"))):
        receiver.press(part)
    await hass.async_block_till_done()
    state = hass.states.get(entity)
    assert state.attributes["temperature"] == 20
    assert state.state == "dry"

    sent = len(emitter.sent)
    receiver.press(heard(timings("climate", "1408", "off")))
    await hass.async_block_till_done()
    assert hass.states.get(entity).state == "off"
    assert len(emitter.sent) == sent, "hearing the remote must not transmit"


async def test_toggle_fan_counts_presses(hass, ir, monkeypatch) -> None:
    emitter, receiver = ir
    monkeypatch.setattr("custom_components.smart_ir_hub.fan.SEND_GAP_S", 0)
    entity = await add(hass, "fan", "9001")

    await call(hass, "fan", "set_percentage", entity, percentage=100)
    assert len(emitter.sent) == 3  # power, then two speed steps from speed 1
    assert hass.states.get(entity).attributes["percentage"] == 100

    # Our own transmission heard back must not count.
    receiver.press(heard(emitter.sent[-1]))
    await hass.async_block_till_done()
    assert hass.states.get(entity).attributes["percentage"] == 100

    receiver.press(heard(timings("fan", "9001", "oscillate")))
    await hass.async_block_till_done()
    assert hass.states.get(entity).attributes["oscillating"] is True


async def test_tv(hass, ir) -> None:
    emitter, receiver = ir
    entity = await add(hass, "media_player", "1060")
    await call(hass, "media_player", "volume_up", entity)
    assert len(emitter.sent) == 1


async def test_config_flow_tests_before_saving(hass, ir) -> None:
    emitter, _ = ir
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] is FlowResultType.MENU
    for step in path_to("climate"):
        result = await flow.async_configure(result["flow_id"], {"next_step_id": step})
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "brand"})
    result = await flow.async_configure(result["flow_id"], {"brand": "Samsung"})
    result = await flow.async_configure(
        result["flow_id"], {"code": "1408", "emitter": EMITTER, "name": "AC"}
    )
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "send_test"})
    assert result["type"] is FlowResultType.MENU
    assert len(emitter.sent) == 1
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "save"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        "platform": "climate",
        "brand": "Samsung",
        "code": "1408",
        "emitter": EMITTER,
    }


async def test_toggle_fan_state_can_be_flipped_without_sending(hass, ir) -> None:
    emitter, _ = ir
    entity = await add(hass, "fan", "9001")
    buttons = hass.states.async_entity_ids("button")
    assert len(buttons) == 6  # five remote keys and the correction
    (button,) = [b for b in buttons if "correct" in b]

    await call(hass, "button", "press", button)
    await hass.async_block_till_done()
    assert hass.states.get(entity).state == "on"
    assert not emitter.sent

    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_fan_remote_buttons_send_and_update(hass, ir) -> None:
    emitter, receiver = ir
    entity = await add(hass, "fan", "9001")
    prefix = f"button.{entity.split('.')[1]}_"

    await call(hass, "button", "press", f"{prefix}power")
    await call(hass, "button", "press", f"{prefix}speed")
    await call(hass, "button", "press", f"{prefix}timer")
    await hass.async_block_till_done()
    assert len(emitter.sent) == 3
    assert hass.states.get(entity).attributes["percentage"] == 66

    # The echo of our own key must not count a second time.
    receiver.press(heard(emitter.sent[1]))
    await hass.async_block_till_done()
    assert hass.states.get(entity).attributes["percentage"] == 66


async def test_fan_extra_keys_in_the_dialog(hass, ir) -> None:
    emitter, _ = ir
    entity = await add(hass, "fan", "9001")
    assert hass.states.get(entity).attributes["preset_modes"] == ["timer", "rhythm"]

    # The same entry can be pressed twice in a row.
    for _ in range(2):
        await call(hass, "fan", "set_preset_mode", entity, preset_mode="timer")
    assert len(emitter.sent) == 2
    assert hass.states.get(entity).attributes["preset_mode"] is None
    assert hass.states.get(entity).state == "off"
