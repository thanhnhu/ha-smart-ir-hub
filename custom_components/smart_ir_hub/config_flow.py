"""Adding an appliance, and teaching it keys afterwards."""

from __future__ import annotations

import asyncio
import re
import unicodedata
from typing import Any

import voluptuous as vol

from homeassistant.components import infrared
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er, selector, translation

from . import identify, importing, irdata, library, online, protocols, receivers, sender
from .capture import async_capture, async_capture_code
from .const import (
    CONF_BRAND,
    CONF_CODE,
    CONF_CODESET,
    CONF_EMITTER,
    CONF_HUMIDITY_SENSOR,
    CONF_LEARNED,
    CONF_PLATFORM,
    CONF_POWER_SENSOR,
    CONF_RECEIVER,
    CONF_TEMPERATURE_SENSOR,
    DOMAIN,
    PLATFORM_CUSTOM,
)
from .runtime import options


def _dropdown(choices: list) -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(options=choices, mode=selector.SelectSelectorMode.DROPDOWN)
    )


def _infrared(entity_ids: list[str]) -> selector.EntitySelector:
    return selector.EntitySelector(selector.EntitySelectorConfig(include_entities=entity_ids))


def _sensor(device_class: str) -> selector.EntitySelector:
    return selector.EntitySelector(
        selector.EntitySelectorConfig(domain="sensor", device_class=device_class)
    )


PROTOCOL_PREFIX = "protocol:"
# Kinds that share one line of the first menu.
GROUPS = {
    "air": ("climate", "fan", "air_purifier", "heater"),
    "media": ("media_player", "projector", "speaker", "receiver", "box", "player"),
}


def emitters(hass) -> dict[str, str]:
    """Transmitters on offer, as {value: label}."""
    found = list(infrared.async_get_emitters(hass))
    found += hass.states.async_entity_ids("radio_frequency")
    # Broadlink and Tuya blasters that only have a remote entity.
    found += [
        e.entity_id
        for e in er.async_get(hass).entities.values()
        if e.domain == "remote" and e.platform in ("broadlink", *sender.TUYA_REMOTES)
    ]
    names = {}
    for entity_id in found:
        state = hass.states.get(entity_id)
        names[entity_id] = f"{state.name} ({entity_id})" if state else entity_id
    return names


def emitter_field(hass, current: str | None) -> dict:
    """A choice of transmitters that also takes an MQTT topic typed in."""
    choices = [selector.SelectOptionDict(value=v, label=n) for v, n in emitters(hass).items()]
    if current and current not in emitters(hass):
        choices.append(selector.SelectOptionDict(value=current, label=current))
    field = selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=choices, custom_value=True, mode=selector.SelectSelectorMode.DROPDOWN
        )
    )
    return {vol.Required(CONF_EMITTER, description={"suggested_value": current}): field}


def normalise_emitter(hass, value: str) -> str | None:
    """Return the value to store, or None when it is no transmitter."""
    value = value.strip()
    if value in emitters(hass) or value.startswith(
        (sender.MQTT_PREFIX, sender.TUYA_PREFIX)
    ):
        return value
    if value.startswith(sender.LOCALTUYA_PREFIX):
        # "localtuya:<device id>:<data point>"
        return value if value.rsplit(":", 1)[-1].isdigit() else None
    # Anything else with a slash is a Zigbee2MQTT topic such as zigbee2mqtt/ir/set.
    return f"{sender.MQTT_PREFIX}{value}" if "/" in value else None


def text_field(multiline: bool = True) -> selector.TextSelector:
    return selector.TextSelector(selector.TextSelectorConfig(multiline=multiline))


def power_field(current: str | None) -> dict:
    """Optional sensor telling whether the appliance runs."""
    field = selector.EntitySelector(
        selector.EntitySelectorConfig(domain=["binary_sensor", "sensor", "switch"])
    )
    return {vol.Optional(CONF_POWER_SENSOR, description={"suggested_value": current}): field}


def receiver_field(hass) -> selector.EntitySelector:
    """Infrared and radio receivers."""
    return _infrared(
        [*infrared.async_get_receivers(hass), *receivers.radio_receivers(hass)]
    )


def test_path(platform: str, data: dict[str, Any]) -> tuple[str, ...]:
    """Pick a code whose effect is easy to see on the appliance."""
    commands = data["commands"]
    if platform == "climate":
        # A mid-range cooling state: the unit beeps and starts.
        modes = data["operationModes"]
        mode = "cool" if "cool" in modes else modes[0]
        for path, _ in library.walk(commands[mode], (mode,)):
            if path[-1] in ("24", "25"):
                return path
        return next(path for path, _ in library.walk(commands[mode], (mode,)))
    for key in ("power", "on", "off"):
        if commands.get(key):
            return (key,)
    for key in commands:
        if key.lower() == "power":
            return (key,)
    return next(path for path, _ in library.walk(commands))


class SmartIrHubConfigFlow(ConfigFlow, domain=DOMAIN):
    """Guide the user from appliance type to a working entry."""

    VERSION = 1

    def __init__(self) -> None:
        """Collect the choices across steps."""
        self._data: dict[str, Any] = {}
        self._name = ""
        self._task: asyncio.Task | None = None
        self._matches: list[library.Model] = []
        self._kind = ""
        # Online files of the chosen kind, and the one that was picked.
        self._online: list[tuple[str, str, str]] = []
        self._codeset: dict[str, Any] | None = None
        self._protocol: str | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Teaching and deleting keys."""
        return SmartIrHubOptionsFlow()

    def _emitter(self) -> dict:
        return emitter_field(self.hass, self._data.get(CONF_EMITTER))

    def _check_emitter(self, user_input: dict[str, Any] | None, errors: dict) -> bool:
        """Normalise the chosen transmitter; False leaves the form open."""
        if user_input is None:
            return False
        if value := normalise_emitter(self.hass, user_input[CONF_EMITTER]):
            user_input[CONF_EMITTER] = value
            return True
        errors[CONF_EMITTER] = "bad_emitter"
        return False

    def _receiver(self, marker=vol.Optional) -> dict:
        return {
            marker(
                CONF_RECEIVER, description={"suggested_value": self._data.get(CONF_RECEIVER)}
            ): receiver_field(self.hass)
        }

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose the kind of appliance."""
        if not emitters(self.hass) and "mqtt" not in self.hass.config.components:
            return self.async_abort(reason="no_emitter")
        return self.async_show_menu(
            step_id="user",
            menu_options=[
                *await self._alphabetical("user", [*GROUPS, "light", "screen", "switch"]),
                "divider",
                "more",
                "import",
                PLATFORM_CUSTOM,
            ],
        )

    async def _alphabetical(self, step: str, choices: list[str]) -> list[str]:
        """Sort the choices of a menu from A to Z by their label.

        A flow does not know the language of the user, so the language of the
        server decides the order.
        """
        labels = await translation.async_get_translations(
            self.hass, self.hass.config.language, "config", {DOMAIN}
        )
        prefix = f"component.{DOMAIN}.config.step.{step}.menu_options."

        def key(choice: str) -> str:
            text = labels.get(prefix + choice, choice).lower().replace("đ", "d~")
            return "".join(
                c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c)
            )

        return sorted(choices, key=key)

    async def _group(self, step: str) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id=step, menu_options=await self._alphabetical(step, list(GROUPS[step]))
        )

    async def async_step_air(self, user_input=None) -> ConfigFlowResult:
        """Appliances for the air and the temperature."""
        return await self._group("air")

    async def async_step_media(self, user_input=None) -> ConfigFlowResult:
        """Appliances for entertainment."""
        return await self._group("media")

    async def async_step_divider(self, user_input=None) -> ConfigFlowResult:
        """The line between the two groups; pressing it changes nothing."""
        return await self.async_step_user()

    async def async_step_find(self, user_input=None) -> ConfigFlowResult:
        """Browse the library, or find the code set with the remote."""
        menu = ["brand", "identify"]
        if self._kind == "climate":
            menu.append("protocol")
        return self.async_show_menu(step_id="find", menu_options=menu)

    async def async_step_protocol(self, user_input=None) -> ConfigFlowResult:
        """An air conditioner whose codes are generated."""
        errors: dict[str, str] = {}
        if self._check_emitter(user_input, errors):
            user_input.setdefault(CONF_RECEIVER, None)
            return self._save_choice(user_input)
        choices = [
            selector.SelectOptionDict(value=PROTOCOL_PREFIX + key, label=p.label)
            for key, p in protocols.PROTOCOLS.items()
        ]
        schema = {
            vol.Required(CONF_CODE): _dropdown(choices),
            **self._emitter(),
            **self._receiver(),
            **self._details(),
        }
        return self.async_show_form(
            step_id="protocol", data_schema=vol.Schema(schema), errors=errors
        )

    async def _chosen(self, kind: str) -> ConfigFlowResult:
        self._kind = kind
        self._data = {CONF_PLATFORM: online.KINDS[kind].platform or PLATFORM_CUSTOM}
        self._online, self._matches = [], []
        # Only the bundled library can be searched with the remote.
        if kind in library.PLATFORMS:
            return await self.async_step_find()
        return await self.async_step_brand()

    async def async_step_climate(self, user_input=None) -> ConfigFlowResult:
        """Air conditioner chosen."""
        return await self._chosen("climate")

    async def async_step_fan(self, user_input=None) -> ConfigFlowResult:
        """Fan chosen."""
        return await self._chosen("fan")

    async def async_step_media_player(self, user_input=None) -> ConfigFlowResult:
        """TV chosen."""
        return await self._chosen("media_player")

    async def async_step_projector(self, user_input=None) -> ConfigFlowResult:
        """Projector chosen."""
        return await self._chosen("projector")

    async def async_step_speaker(self, user_input=None) -> ConfigFlowResult:
        """Speaker or soundbar chosen."""
        return await self._chosen("speaker")

    async def async_step_receiver(self, user_input=None) -> ConfigFlowResult:
        """Amplifier chosen."""
        return await self._chosen("receiver")

    async def async_step_box(self, user_input=None) -> ConfigFlowResult:
        """Set-top or streaming box chosen."""
        return await self._chosen("box")

    async def async_step_player(self, user_input=None) -> ConfigFlowResult:
        """Disc player chosen."""
        return await self._chosen("player")

    async def async_step_light(self, user_input=None) -> ConfigFlowResult:
        """Light chosen."""
        return await self._chosen("light")

    async def async_step_air_purifier(self, user_input=None) -> ConfigFlowResult:
        """Air purifier or humidifier chosen."""
        return await self._chosen("air_purifier")

    async def async_step_heater(self, user_input=None) -> ConfigFlowResult:
        """Heater chosen."""
        return await self._chosen("heater")

    async def async_step_more(self, user_input=None) -> ConfigFlowResult:
        """Anything else the online library knows."""
        return await self._chosen("more")

    async def async_step_reconfigure(self, user_input=None) -> ConfigFlowResult:
        """Change the hardware, sensors or code set of an appliance."""
        entry = self._get_reconfigure_entry()
        current = dict(entry.data)
        platform = current[CONF_PLATFORM]
        errors: dict[str, str] = {}
        optional = (CONF_RECEIVER, CONF_POWER_SENSOR)
        if platform == "climate":
            optional += (CONF_TEMPERATURE_SENSOR, CONF_HUMIDITY_SENSOR)
        if self._check_emitter(user_input, errors):
            for key in optional:
                current.pop(key, None)
            current.update({k: v for k, v in user_input.items() if v})
            return self.async_update_and_abort(entry, data=current)

        shown = user_input or current
        schema: dict = {
            **emitter_field(self.hass, shown.get(CONF_EMITTER)),
            vol.Optional(
                CONF_RECEIVER, description={"suggested_value": shown.get(CONF_RECEIVER)}
            ): receiver_field(self.hass),
        }
        # Only a code set of the bundled library can be swapped for another one.
        if CONF_CODESET not in current and CONF_CODE in current:
            models = await self.hass.async_add_executor_job(library.models, platform)
            choices = [
                selector.SelectOptionDict(value=m.code, label=f"{m.brand} {m.code} — {m.models}")
                for m in models
            ]
            schema[vol.Required(CONF_CODE, default=shown.get(CONF_CODE))] = _dropdown(choices)
        if platform == "climate":
            for key, device_class in (
                (CONF_TEMPERATURE_SENSOR, "temperature"),
                (CONF_HUMIDITY_SENSOR, "humidity"),
            ):
                marker = vol.Optional(key, description={"suggested_value": shown.get(key)})
                schema[marker] = _sensor(device_class)
        if platform not in (PLATFORM_CUSTOM, "cover"):
            schema.update(power_field(shown.get(CONF_POWER_SENSOR)))
        return self.async_show_form(
            step_id="reconfigure", data_schema=vol.Schema(schema), errors=errors
        )

    # -- switches and covers: from a file, or learned here and now ----------

    async def _from_file_or_remote(self, kind: str) -> ConfigFlowResult:
        self._kind = kind
        self._data = {CONF_PLATFORM: online.KINDS[kind].platform}
        self._online, self._matches, self._codeset = [], [], None
        return self.async_show_menu(step_id=kind, menu_options=["brand", f"{kind}_learn"])

    async def async_step_switch(self, user_input=None) -> ConfigFlowResult:
        """Switch chosen."""
        return await self._from_file_or_remote("switch")

    async def async_step_screen(self, user_input=None) -> ConfigFlowResult:
        """Projector screen or curtain chosen."""
        return await self._from_file_or_remote("screen")

    async def _learn_form(self, step: str, first: str, user_input) -> ConfigFlowResult:
        """Name it and choose the hardware, then learn the first key."""
        errors: dict[str, str] = {}
        if self._check_emitter(user_input, errors):
            self._name = user_input.pop(CONF_NAME)
            self._data = {CONF_PLATFORM: online.KINDS[self._kind].platform, **user_input}
            self._codes: dict[str, str] = {}
            self._task = None
            return await self._press(first)
        schema = {vol.Required(CONF_NAME): str, **self._emitter(), **self._receiver(vol.Required)}
        return self.async_show_form(
            step_id=step, data_schema=vol.Schema(schema), errors=errors
        )

    async def async_step_switch_learn(self, user_input=None) -> ConfigFlowResult:
        """Learn a switch."""
        return await self._learn_form("switch_learn", "on", user_input)

    async def async_step_screen_learn(self, user_input=None) -> ConfigFlowResult:
        """Learn a screen or curtain."""
        return await self._learn_form("screen_learn", "open", user_input)

    async def _learn(self, key: str) -> None:
        if code := await async_capture_code(self.hass, self._data[CONF_RECEIVER]):
            self._codes[key] = code

    async def _press(self, key: str) -> ConfigFlowResult:
        self._pending = key
        if self._task is None:
            self._task = self.hass.async_create_task(self._learn(key))
        if not self._task.done():
            return self.async_show_progress(
                step_id=f"press_{key}", progress_action=f"press_{key}", progress_task=self._task
            )
        self._task = None
        following = {
            "on": "switch_keys",
            "off": "learned_save",
            "open": "press_close",
            "close": "screen_keys",
            "stop": "learned_save",
        }
        return self.async_show_progress_done(
            next_step_id=following[key] if key in self._codes else "silent"
        )

    async def async_step_press_on(self, user_input=None) -> ConfigFlowResult:
        """Wait for the ON or power key."""
        return await self._press("on")

    async def async_step_press_off(self, user_input=None) -> ConfigFlowResult:
        """Wait for the OFF key."""
        return await self._press("off")

    async def async_step_press_open(self, user_input=None) -> ConfigFlowResult:
        """Wait for the open or up key."""
        return await self._press("open")

    async def async_step_press_close(self, user_input=None) -> ConfigFlowResult:
        """Wait for the close or down key."""
        return await self._press("close")

    async def async_step_press_stop(self, user_input=None) -> ConfigFlowResult:
        """Wait for the stop key."""
        return await self._press("stop")

    async def async_step_switch_keys(self, user_input=None) -> ConfigFlowResult:
        """One toggle key, or a second key for off."""
        return self.async_show_menu(
            step_id="switch_keys", menu_options=["learned_save", "press_off"]
        )

    async def async_step_screen_keys(self, user_input=None) -> ConfigFlowResult:
        """With or without a stop key."""
        return self.async_show_menu(
            step_id="screen_keys", menu_options=["press_stop", "learned_save"]
        )

    async def async_step_silent(self, user_input=None) -> ConfigFlowResult:
        """Nothing arrived."""
        return self.async_show_menu(step_id="silent", menu_options=[f"press_{self._pending}"])

    async def async_step_learned_save(self, user_input=None) -> ConfigFlowResult:
        """Create the appliance from the learned keys."""
        if "on" in self._codes:
            self._codes.setdefault("off", self._codes["on"])
        self._data[CONF_CODESET] = {"commandsEncoding": "Pronto", "commands": self._codes}
        return self.async_create_entry(title=self._name, data=self._data)

    # -- any other appliance ------------------------------------------------

    async def async_step_custom(self, user_input=None) -> ConfigFlowResult:
        """Create an empty appliance; keys are learned from its settings."""
        errors: dict[str, str] = {}
        if self._check_emitter(user_input, errors):
            name = user_input.pop(CONF_NAME)
            return self.async_create_entry(
                title=name, data={CONF_PLATFORM: PLATFORM_CUSTOM, **user_input}
            )
        schema = {vol.Required(CONF_NAME): str, **self._emitter(), **self._receiver(vol.Required)}
        return self.async_show_form(
            step_id="custom", data_schema=vol.Schema(schema), errors=errors
        )

    # -- pasted text --------------------------------------------------------

    async def async_step_import(self, user_input=None) -> ConfigFlowResult:
        """Create an appliance from a pasted file or code."""
        errors: dict[str, str] = {}
        if self._check_emitter(user_input, errors):
            try:
                found = await self.hass.async_add_executor_job(importing.parse, user_input["text"])
            except irdata.CodeError:
                errors["text"] = "bad_code"
            else:
                data = {
                    CONF_PLATFORM: found.platform or PLATFORM_CUSTOM,
                    CONF_EMITTER: user_input[CONF_EMITTER],
                }
                if user_input.get(CONF_RECEIVER):
                    data[CONF_RECEIVER] = user_input[CONF_RECEIVER]
                if found.codeset:
                    data[CONF_CODESET] = found.codeset
                keys = {name or "Key": code for name, code in found.keys.items()}
                return self.async_create_entry(
                    title=user_input[CONF_NAME],
                    data=data,
                    options={CONF_LEARNED: keys} if keys else {},
                )
        schema = {
            vol.Required(CONF_NAME): str,
            vol.Required("text"): text_field(),
            **self._emitter(),
            **self._receiver(),
        }
        return self.async_show_form(
            step_id="import",
            data_schema=self.add_suggested_values_to_schema(vol.Schema(schema), user_input),
            errors=errors,
        )

    # -- find the codeset by pressing the remote ----------------------------

    async def async_step_identify(self, user_input=None) -> ConfigFlowResult:
        """Ask which receiver hears the remote."""
        errors: dict[str, str] = {}
        if self._check_emitter(user_input, errors):
            self._data.update(user_input)
            self._codeset = None
            self._task = None
            return await self.async_step_listen()
        schema = {**self._emitter(), **self._receiver(vol.Required)}
        return self.async_show_form(
            step_id="identify", data_schema=vol.Schema(schema), errors=errors
        )

    async def _identify(self) -> None:
        signal = await async_capture(self.hass, self._data[CONF_RECEIVER])
        self._matches, self._protocol = [], None
        if signal and self._data[CONF_PLATFORM] == "climate":
            self._protocol = await self.hass.async_add_executor_job(protocols.recognise, signal)
        if signal:
            self._matches = await self.hass.async_add_executor_job(
                identify.search, self._data[CONF_PLATFORM], signal
            )

    async def async_step_listen(self, user_input=None) -> ConfigFlowResult:
        """Wait for a press, then search the library."""
        if self._task is None:
            self._task = self.hass.async_create_task(self._identify())
        if not self._task.done():
            return self.async_show_progress(
                step_id="listen", progress_action="press_remote", progress_task=self._task
            )
        self._task = None
        return self.async_show_progress_done(
            next_step_id="matches" if self._matches or self._protocol else "nothing_found"
        )

    async def async_step_nothing_found(self, user_input=None) -> ConfigFlowResult:
        """Nothing heard, or no codeset has that key."""
        return self.async_show_menu(step_id="nothing_found", menu_options=["identify", "brand"])

    async def async_step_matches(self, user_input=None) -> ConfigFlowResult:
        """Choose among the codesets that have the pressed key."""
        if user_input is not None:
            code = user_input[CONF_CODE]
            if chosen := next((m for m in self._matches if m.code == code), None):
                self._data[CONF_BRAND] = chosen.brand
                self._codeset = None
                self._data[CONF_PLATFORM] = online.KINDS[self._kind].platform
            return self._save_choice(user_input)
        choices = [
            selector.SelectOptionDict(value=m.code, label=f"{m.brand} {m.code} — {m.models}")
            for m in self._matches
        ]
        if self._protocol:
            label = protocols.PROTOCOLS[self._protocol].label
            choices.insert(
                0,
                selector.SelectOptionDict(
                    value=PROTOCOL_PREFIX + self._protocol, label=f"⚙ {label}"
                ),
            )
        schema = {vol.Required(CONF_CODE): _dropdown(choices), **self._details()}
        return self.async_show_form(
            step_id="matches",
            data_schema=vol.Schema(schema),
            description_placeholders={"count": str(len(choices))},
        )

    # -- browse by brand ----------------------------------------------------

    async def _models(self) -> tuple[library.Model, ...]:
        """Bundled code sets of the chosen kind."""
        # The bundled media players are not sorted by type; offer them as TVs.
        if self._kind not in library.PLATFORMS:
            return ()
        return await self.hass.async_add_executor_job(library.models, self._kind)

    async def _load_online(self) -> str | None:
        """Gather the files of every source. Return a source that failed."""
        self._online, failed, main = [], None, []
        try:
            main = await online.async_tree(self.hass)
            self._online = online.files(self._kind, main)
        except online.OnlineError:
            pass
        for source in await online.async_sources(self.hass):
            try:
                paths = await online.async_tree(self.hass, source)
            except online.OnlineError:
                failed = source
            else:
                self._online += online.extra_files(self._kind, source, paths, main)
        return failed

    async def async_step_brand(self, user_input=None) -> ConfigFlowResult:
        """Choose the brand, from all libraries together; manage the sources."""
        errors: dict[str, str] = {}
        sources = await online.async_sources(self.hass)
        if user_input is not None:
            wanted = [online.repository(s) for s in user_input.get("sources", [])]
            if None in wanted:
                errors["sources"] = "bad_source"
            elif wanted != sources:
                # Show the form again, with the brands of the new list.
                sources = list(dict.fromkeys(wanted))
                await online.async_save_sources(self.hass, sources)
            elif brand := user_input.get(CONF_BRAND):
                self._data[CONF_BRAND] = brand
                return await self.async_step_model()
            else:
                errors[CONF_BRAND] = "pick_brand"
        if await self._load_online() and not errors:
            errors["sources"] = "source_offline"
        brands: dict[str, str] = {}
        for brand in [m.brand for m in await self._models()] + [f[0] for f in self._online]:
            brands.setdefault(brand.lower(), brand)
        if not brands and not errors:
            errors["base"] = "offline"
        choose = selector.SelectSelector(
            selector.SelectSelectorConfig(options=sources, multiple=True, custom_value=True)
        )
        schema = {
            vol.Optional(CONF_BRAND): _dropdown([brands[k] for k in sorted(brands)]),
            vol.Optional("sources", description={"suggested_value": sources}): choose,
        }
        return self.async_show_form(step_id="brand", data_schema=vol.Schema(schema), errors=errors)

    def _details(self) -> dict:
        schema: dict = {vol.Optional(CONF_NAME, description={"suggested_value": self._name}): str}
        if self._kind == "climate":
            for key, device_class in (
                (CONF_TEMPERATURE_SENSOR, "temperature"),
                (CONF_HUMIDITY_SENSOR, "humidity"),
            ):
                marker = vol.Optional(key, description={"suggested_value": self._data.get(key)})
                schema[marker] = _sensor(device_class)
        if self._kind != "screen":
            schema.update(power_field(self._data.get(CONF_POWER_SENSOR)))
        return schema

    def _save_choice(self, user_input: dict[str, Any]) -> ConfigFlowResult:
        name = user_input.pop(CONF_NAME, "")
        code = user_input[CONF_CODE]
        if code.startswith(PROTOCOL_PREFIX):
            key = code.removeprefix(PROTOCOL_PREFIX)
            self._codeset = protocols.codeset(key)
            self._data[CONF_PLATFORM] = "climate"
            self._data[CONF_BRAND] = protocols.PROTOCOLS[key].label
            self._name = name or f"{self._data[CONF_BRAND]} AC"
        else:
            self._name = name or f"{self._data[CONF_BRAND]} {self._label(code)}"
        self._data.update(user_input)
        return self._test_menu()

    @staticmethod
    def _label(code: str) -> str:
        """The number of a bundled set, or the file name of an online one."""
        return re.split(r"[/:]", code)[-1].removesuffix(".ir")

    async def async_step_model(self, user_input=None) -> ConfigFlowResult:
        """Choose a code set or an online file, and the IR hardware."""
        errors: dict[str, str] = {}
        brand = self._data[CONF_BRAND].lower()
        if self._check_emitter(user_input, errors):
            code = user_input[CONF_CODE]
            self._codeset = None
            self._data[CONF_PLATFORM] = online.KINDS[self._kind].platform or PLATFORM_CUSTOM
            if code.startswith(online.PREFIX):
                path = code.removeprefix(online.PREFIX)
                try:
                    text = await online.async_download(self.hass, path)
                except online.OnlineError:
                    errors["base"] = "offline"
                else:
                    platform, data = online.codeset(
                        self._kind, self._data[CONF_BRAND], path, text
                    )
                    if data["commands"]:
                        self._codeset = data
                        self._data[CONF_PLATFORM] = platform or PLATFORM_CUSTOM
                    else:
                        errors["base"] = "unsupported_file"
            if not errors:
                user_input.setdefault(CONF_RECEIVER, None)
                return self._save_choice(user_input)
            self._data.update({k: v for k, v in user_input.items() if k != CONF_NAME})

        choices = [
            selector.SelectOptionDict(value=m.code, label=f"{m.code} — {m.models}")
            for m in await self._models()
            if m.brand.lower() == brand
        ]
        choices += [
            selector.SelectOptionDict(value=online.PREFIX + path, label=f"🌐 {name}")
            for found, name, path in self._online
            if found.lower() == brand
        ]
        schema = {
            vol.Required(
                CONF_CODE, description={"suggested_value": self._data.get(CONF_CODE)}
            ): _dropdown(choices),
            **self._emitter(),
            **self._receiver(),
            **self._details(),
        }
        return self.async_show_form(step_id="model", data_schema=vol.Schema(schema), errors=errors)

    # -- try, then save -----------------------------------------------------

    async def async_step_test(self, user_input=None) -> ConfigFlowResult:
        """Let the user try the code before saving."""
        return self._test_menu()

    def _back(self) -> str:
        """The step to choose another code set."""
        if self._matches or self._protocol:
            return "matches"
        return "protocol" if self._data[CONF_CODE].startswith(PROTOCOL_PREFIX) else "model"

    def _test_menu(self, result: str = "") -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="test",
            menu_options=["send_test", "save", self._back()],
            description_placeholders={
                "code": self._label(self._data[CONF_CODE]),
                "result": result,
            },
        )

    async def async_step_send_test(self, user_input=None) -> ConfigFlowResult:
        """Send one code and return to the menu."""
        platform, code = self._data[CONF_PLATFORM], self._data[CONF_CODE]
        data = self._codeset or await self.hass.async_add_executor_job(
            library.load, platform, code
        )
        value: Any = data["commands"]
        modulation = None
        if key := data.get("protocol"):
            protocol = protocols.PROTOCOLS[key]
            path = ("cool", "auto", *(["off"] if protocol.swings else []), "24")
            command = protocol.command(path)
            value, modulation = command.get_raw_timings(), command.modulation
        else:
            path = test_path(platform, data)
            for part in path:
                value = value[part]
        try:
            await sender.async_send(
                self.hass,
                self._data[CONF_EMITTER],
                value,
                data["commandsEncoding"],
                modulation=modulation,
            )
        except HomeAssistantError as err:
            return self._test_menu(f"⚠️ {err}")
        return self._test_menu(f"✔ {' / '.join(path)}")

    async def async_step_save(self, user_input=None) -> ConfigFlowResult:
        """Create the appliance."""
        data = {k: v for k, v in self._data.items() if v is not None}
        options: dict[str, Any] = {}
        if data[CONF_PLATFORM] == PLATFORM_CUSTOM:
            # Buttons only: the keys can then be deleted or added to like learned ones.
            options[CONF_LEARNED] = self._codeset["commands"]
            data.pop(CONF_CODE)
        elif self._codeset:
            data[CONF_CODESET] = self._codeset
            if "protocol" in self._codeset:
                data.pop(CONF_CODE)
        return self.async_create_entry(title=self._name, data=data, options=options)


class SmartIrHubOptionsFlow(OptionsFlow):
    """Learn keys from the remote, or delete them."""

    def __init__(self) -> None:
        """Nothing changed yet."""
        self._learned: dict[str, str] | None = None
        self._key = ""
        self._task: asyncio.Task | None = None
        self._heard = False

    @property
    def learned(self) -> dict[str, str]:
        """The keys as they will be saved."""
        if self._learned is None:
            self._learned = dict(options(self.config_entry).get(CONF_LEARNED, {}))
        return self._learned

    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        """Show what can be done."""
        choices = ["learn", "paste"]
        if self.learned:
            choices.append("delete")
        choices.append("finish")
        return self.async_show_menu(
            step_id="init",
            menu_options=choices,
            description_placeholders={"keys": ", ".join(self.learned) or "—"},
        )

    async def async_step_learn(self, user_input=None) -> ConfigFlowResult:
        """Name the key to learn."""
        if not options(self.config_entry).get(CONF_RECEIVER):
            return self.async_abort(reason="no_receiver")
        if user_input is not None:
            self._key = user_input[CONF_NAME].strip()
            self._task = None
            return await self.async_step_press()
        return self.async_show_form(
            step_id="learn", data_schema=vol.Schema({vol.Required(CONF_NAME): str})
        )

    async def async_step_paste(self, user_input=None) -> ConfigFlowResult:
        """Add keys from pasted text."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                found = await self.hass.async_add_executor_job(importing.parse, user_input["text"])
            except irdata.CodeError:
                errors["text"] = "bad_code"
            else:
                name = user_input.get(CONF_NAME, "").strip()
                if not found.keys:
                    errors["text"] = "bad_code"
                elif "" in found.keys and not name:
                    errors[CONF_NAME] = "name_needed"
                else:
                    self.learned.update({k or name: v for k, v in found.keys.items()})
                    return await self.async_step_init()
        schema = vol.Schema({vol.Optional(CONF_NAME): str, vol.Required("text"): text_field()})
        return self.async_show_form(
            step_id="paste",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    async def _capture(self) -> None:
        code = await async_capture_code(self.hass, options(self.config_entry)[CONF_RECEIVER])
        self._heard = bool(code)
        if code:
            self.learned[self._key] = code

    async def async_step_press(self, user_input=None) -> ConfigFlowResult:
        """Wait for the key to be pressed."""
        if self._task is None:
            self._task = self.hass.async_create_task(self._capture())
        if not self._task.done():
            return self.async_show_progress(
                step_id="press",
                progress_action="press_key",
                progress_task=self._task,
                description_placeholders={"key": self._key},
            )
        self._task = None
        return self.async_show_progress_done(next_step_id="init" if self._heard else "silent")

    async def async_step_silent(self, user_input=None) -> ConfigFlowResult:
        """Nothing arrived."""
        return self.async_show_menu(step_id="silent", menu_options=["learn", "init"])

    async def async_step_delete(self, user_input=None) -> ConfigFlowResult:
        """Remove keys."""
        if user_input is not None:
            for name in user_input["keys"]:
                self.learned.pop(name, None)
            return await self.async_step_init()
        choose = selector.SelectSelector(
            selector.SelectSelectorConfig(options=list(self.learned), multiple=True)
        )
        return self.async_show_form(
            step_id="delete", data_schema=vol.Schema({vol.Required("keys"): choose})
        )

    async def async_step_finish(self, user_input=None) -> ConfigFlowResult:
        """Save; the entry reloads with the new buttons."""
        return self.async_create_entry(data={CONF_LEARNED: self.learned})
