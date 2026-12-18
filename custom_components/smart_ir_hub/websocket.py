"""What the management panel can do: keys of an appliance, and the code sources."""

from __future__ import annotations

from collections.abc import Callable
from functools import wraps
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from . import importing, irdata, library, online
from .capture import async_capture_code
from .const import (
    CONF_CODE,
    CONF_CODESET,
    CONF_LEARNED,
    CONF_PLATFORM,
    CONF_RECEIVER,
    DOMAIN,
    PLATFORM_CUSTOM,
)
from .runtime import options

_ENTRY = vol.Required("entry_id")
_NAME = vol.All(str, vol.Strip, vol.Length(min=1, max=60))


def _learned(entry: ConfigEntry) -> dict[str, str]:
    return dict(options(entry).get(CONF_LEARNED, {}))


def _save(hass: HomeAssistant, entry: ConfigEntry, learned: dict[str, str]) -> None:
    # The update listener reloads the entry, which rebuilds the buttons.
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_LEARNED: learned}
    )


def _command(schema: dict) -> Callable:
    """Register an admin command that works on one config entry."""

    def wrap(handler):
        @wraps(handler)
        async def run(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
            entry = None
            if entry_id := msg.get("entry_id"):
                entry = hass.config_entries.async_get_entry(entry_id)
                if entry is None or entry.domain != DOMAIN:
                    connection.send_error(msg["id"], "not_found", "No such appliance")
                    return
            try:
                connection.send_result(msg["id"], await handler(hass, entry, msg))
            except (HomeAssistantError, irdata.CodeError, online.OnlineError, KeyError) as err:
                connection.send_error(msg["id"], "failed", str(err))

        return websocket_api.websocket_command(schema)(
            websocket_api.require_admin(websocket_api.async_response(run))
        )

    return wrap


def _describe(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    loaded = entry.state is ConfigEntryState.LOADED
    found = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    # The panel shows the device as a card built around one of its entities.
    platform = entry.data[CONF_PLATFORM]
    return {
        "entry_id": entry.entry_id,
        "title": entry.title,
        "platform": platform,
        "loaded": loaded,
        "entity_id": next(
            (e.entity_id for e in sorted(found, key=lambda e: e.domain != platform)), None
        ),
        "device_id": next((e.device_id for e in found if e.device_id), None),
        "can_learn": bool(options(entry).get(CONF_RECEIVER)),
        "keys": list(_learned(entry)),
    }


@_command({vol.Required("type"): f"{DOMAIN}/list"})
async def ws_list(hass, entry, msg):
    """Every appliance and its keys."""
    return [_describe(hass, e) for e in hass.config_entries.async_entries(DOMAIN)]


@_command({vol.Required("type"): f"{DOMAIN}/learn", _ENTRY: str, vol.Required("name"): _NAME})
async def ws_learn(hass, entry, msg):
    """Wait for a press on the remote and store it under the name."""
    if not (receiver := options(entry).get(CONF_RECEIVER)):
        raise HomeAssistantError("This appliance has no IR receiver")
    if not (code := await async_capture_code(hass, receiver)):
        return {"heard": False}
    _save(hass, entry, _learned(entry) | {msg["name"]: code})
    return {"heard": True}


@_command(
    {
        vol.Required("type"): f"{DOMAIN}/add",
        _ENTRY: str,
        vol.Optional("name", default=""): str,
        vol.Required("text"): str,
    }
)
async def ws_add(hass, entry, msg):
    """Add keys from pasted text."""
    found = await hass.async_add_executor_job(importing.parse, msg["text"])
    name = msg["name"].strip()
    if not found.keys or ("" in found.keys and not name):
        raise HomeAssistantError("A single code needs a name")
    _save(hass, entry, _learned(entry) | {k or name: v for k, v in found.keys.items()})


@_command(
    {
        vol.Required("type"): f"{DOMAIN}/rename",
        _ENTRY: str,
        vol.Required("key"): str,
        vol.Required("name"): _NAME,
    }
)
async def ws_rename(hass, entry, msg):
    """Rename a learned key, keeping its place."""
    learned = _learned(entry)
    if msg["key"] not in learned:
        raise HomeAssistantError("No such key")
    if msg["name"] != msg["key"] and msg["name"] in learned:
        raise HomeAssistantError("That name is taken")
    _save(hass, entry, {msg["name"] if k == msg["key"] else k: v for k, v in learned.items()})


@_command({vol.Required("type"): f"{DOMAIN}/delete", _ENTRY: str, vol.Required("key"): str})
async def ws_delete(hass, entry, msg):
    """Delete a learned key."""
    learned = _learned(entry)
    del learned[msg["key"]]
    _save(hass, entry, learned)


@_command({vol.Required("type"): f"{DOMAIN}/export", _ENTRY: str})
async def ws_export(hass, entry, msg):
    """A self-contained description that "Paste or import codes" accepts."""
    settings = options(entry)
    platform = settings[CONF_PLATFORM]
    codeset = settings.get(CONF_CODESET)
    if codeset is None and CONF_CODE in settings and platform != PLATFORM_CUSTOM:
        codeset = await hass.async_add_executor_job(library.load, platform, settings[CONF_CODE])
    return {
        importing.EXPORT_MARK: 1,
        "name": entry.title,
        "platform": platform,
        "codeset": codeset,
        "keys": _learned(entry),
    }


async def _files(hass: HomeAssistant, source: str) -> int | None:
    """Number of remotes a source holds, or None when it cannot be read."""
    try:
        return len(await online.async_tree(hass, source))
    except online.OnlineError:
        return None


@_command({vol.Required("type"): f"{DOMAIN}/sources"})
async def ws_sources(hass, entry, msg):
    """Where codes come from: the bundled library first, then the online ones."""
    bundled = await hass.async_add_executor_job(
        lambda: sum(len(library.models(p)) for p in library.PLATFORMS)
    )
    found = [{"name": None, "removable": False, "count": bundled}]
    for source in (online.MAIN_SOURCE, *await online.async_sources(hass)):
        found.append(
            {
                "name": source,
                "removable": source != online.MAIN_SOURCE,
                "count": await _files(hass, source),
            }
        )
    return found


@_command({vol.Required("type"): f"{DOMAIN}/add_source", vol.Required("source"): str})
async def ws_add_source(hass, entry, msg):
    """Add a GitHub repository, once it is known to hold remotes."""
    if not (source := online.repository(msg["source"])):
        raise HomeAssistantError("Not a GitHub repository")
    if not await online.async_tree(hass, source):
        raise HomeAssistantError("No .ir file in that repository")
    sources = await online.async_sources(hass)
    if source != online.MAIN_SOURCE and source not in sources:
        await online.async_save_sources(hass, [*sources, source])


@_command({vol.Required("type"): f"{DOMAIN}/remove_source", vol.Required("source"): str})
async def ws_remove_source(hass, entry, msg):
    """Forget a source; appliances made from it keep their codes."""
    sources = await online.async_sources(hass)
    await online.async_save_sources(hass, [s for s in sources if s != msg["source"]])


@callback
def async_register(hass: HomeAssistant) -> None:
    """Register the commands."""
    for handler in (
        ws_list,
        ws_learn,
        ws_add,
        ws_rename,
        ws_delete,
        ws_export,
        ws_sources,
        ws_add_source,
        ws_remove_source,
    ):
        websocket_api.async_register_command(hass, handler)
