"""The online library, Flipper-IRDB (CC0): what it holds and how to use a file."""

from __future__ import annotations

import asyncio
import re
from typing import Any, NamedTuple
from urllib.parse import quote

from aiohttp import ClientError

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store

from . import flipper, irdata

MAIN_SOURCE = "Lucaslhm/Flipper-IRDB"
TREE_URL = "https://api.github.com/repos/{}/git/trees/HEAD?recursive=1"
RAW_URL = "https://raw.githubusercontent.com/{}/HEAD/{}"
# A file of an added source is referred to as "owner/repo::path".
SEP = "::"
_REPO = re.compile(r"(?:(?:https?://)?github\.com/)?([\w-]+/[\w.-]+?)(?:\.git)?(?:/.*)?")
STORE_KEY = "smart_ir_hub_sources"
CACHE = "smart_ir_hub_flipper_tree"
PREFIX = "online:"


class Kind(NamedTuple):
    """An appliance type offered in the menu."""

    # Entity platform; None means the keys are only offered as buttons.
    platform: str | None
    # Folders of Flipper-IRDB; None means every folder no other kind claims.
    folders: tuple[str, ...] | None
    device_class: str | None = None
    # Only files whose path matches this; such a kind shares its folders.
    pattern: str | None = None


KINDS = {
    "climate": Kind("climate", ("ACs",)),
    "fan": Kind("fan", ("Fans",)),
    "media_player": Kind("media_player", ("TVs",), "tv"),
    "projector": Kind("media_player", ("Projectors",), "tv"),
    "screen": Kind(
        "cover",
        ("Projectors", "Miscellaneous"),
        pattern=r"screen|curtain|shade|blind|shutter|awning",
    ),
    "speaker": Kind("media_player", ("Speakers", "SoundBars"), "speaker"),
    "receiver": Kind("media_player", ("Audio_and_Video_Receivers",), "receiver"),
    "box": Kind("media_player", ("Cable_Boxes", "Streaming_Devices", "DVB-T"), "tv"),
    "player": Kind("media_player", ("DVD_Players", "Blu-Ray", "CD_Players"), "receiver"),
    "light": Kind("light", ("LED_Lighting",)),
    "switch": Kind(
        "switch", ("Miscellaneous", "Multimedia"), pattern=r"switch|outlet|plug|relay|socket"
    ),
    "air_purifier": Kind(None, ("Air_Purifiers", "Humidifiers")),
    "heater": Kind(None, ("Heaters", "Fireplaces")),
    "more": Kind(None, None),
}
_CLAIMED = {
    folder for kind in KINDS.values() if not kind.pattern for folder in kind.folders or ()
}

# Entities an online file can drive; other platforms get buttons only.
ONLINE_PLATFORMS = ("media_player", "light", "switch", "cover")

# Key names used by Flipper files (letters, digits, + and - only) -> ours.
_ALIASES = {
    "on": ("on", "poweron"),
    "off": ("off", "poweroff"),
    "volumeUp": ("volup", "volumeup", "vol+"),
    "volumeDown": ("voldn", "voldown", "volumedown", "vol-"),
    "mute": ("mute",),
    "nextChannel": ("chnext", "chup", "channelup", "ch+"),
    "previousChannel": ("chprev", "chdn", "chdown", "channeldown", "ch-"),
    "open": ("open", "up"),
    "close": ("close", "down"),
    "stop": ("stop", "pause"),
}
_COVER_KEYS = ("open", "close", "stop")
_PLATFORM_KEYS = {
    "media_player": tuple(k for k in _ALIASES if k not in _COVER_KEYS),
    "light": ("on", "off"),
    "switch": ("on", "off"),
    "cover": _COVER_KEYS,
}


class OnlineError(Exception):
    """The library could not be reached."""


async def _get(hass: HomeAssistant, url: str, as_json: bool = False):
    try:
        async with asyncio.timeout(15):
            async with async_get_clientsession(hass).get(url) as response:
                response.raise_for_status()
                if as_json:
                    return await response.json()
                return await response.text(errors="replace")
    except (ClientError, TimeoutError, ValueError) as err:
        raise OnlineError(str(err)) from err


def repository(text: str) -> str | None:
    """Return "owner/repo" of a GitHub address, or None."""
    found = _REPO.fullmatch(text.strip())
    return found[1] if found and ".." not in found[1] else None


async def async_sources(hass: HomeAssistant) -> list[str]:
    """The sources added by the user."""
    return await Store(hass, 1, STORE_KEY).async_load() or []


async def async_save_sources(hass: HomeAssistant, sources: list[str]) -> None:
    """Remember the sources added by the user."""
    await Store(hass, 1, STORE_KEY).async_save(sources)


async def async_tree(hass: HomeAssistant, source: str = MAIN_SOURCE) -> list[str]:
    """Return the paths of every .ir file of a repository."""
    cache = hass.data.setdefault(CACHE, {})
    if source not in cache:
        tree = await _get(hass, TREE_URL.format(source), as_json=True)
        cache[source] = [
            item["path"]
            for item in tree["tree"]
            # Folders starting with "_" are unsorted dumps.
            if item["path"].endswith(".ir") and not item["path"].startswith("_")
        ]
    return cache[source]


def _words(folder: str) -> str:
    return folder.replace("_", " ")


def files(kind: str, paths: list[str]) -> list[tuple[str, str, str]]:
    """Return (brand, name, path) of the files of the main source for a kind."""
    folders, pattern = KINDS[kind].folders, KINDS[kind].pattern
    found = []
    for path in paths:
        parts = path.split("/")
        if len(parts) < 2 or (parts[0] not in folders if folders else parts[0] in _CLAIMED):
            continue
        if pattern and not re.search(pattern, "/".join(parts[1:]), re.IGNORECASE):
            continue
        brand = _words(parts[1]) if len(parts) > 2 else "?"
        if folders is None:
            brand = f"{_words(parts[0])} / {brand}"
        found.append((brand, parts[-1][:-3], path))
    return found


def extra_files(
    kind: str, source: str, paths: list[str], main: list[str]
) -> list[tuple[str, str, str]]:
    """Same for an added source, which need not be laid out like the main one."""
    known = {path.split("/")[0] for path in main}
    found = [(brand, name, path) for brand, name, path in files(kind, paths)
             if path.split("/")[0] in known]
    # Files outside the known folders are offered for every kind.
    for path in paths:
        parts = path.split("/")
        if len(parts) == 1 or parts[0] not in known:
            brand = _words(parts[-2]) if len(parts) > 1 else source.split("/")[1]
            found.append((brand, parts[-1][:-3], path))
    return [(brand, name, f"{source}{SEP}{path}") for brand, name, path in found]


async def async_download(hass: HomeAssistant, ref: str) -> str:
    """Return the text of one file."""
    source, _, path = ref.rpartition(SEP)
    return await _get(hass, RAW_URL.format(source or MAIN_SOURCE, quote(path)))


def codeset(kind: str, brand: str, path: str, text: str) -> tuple[str | None, dict[str, Any]]:
    """Turn a file into (platform, codeset); platform None means buttons only."""
    parsed, _ = flipper.parse(text)
    commands = {
        name: irdata.to_pronto(timings, carrier) for name, (timings, carrier) in parsed.items()
    }
    platform, device_class = KINDS[kind].platform, KINDS[kind].device_class
    data = {
        "manufacturer": brand,
        "supportedModels": [path.rsplit(SEP, 1)[-1].rsplit("/", 1)[-1][:-3]],
        "commandsEncoding": "Pronto",
        "device_class": device_class,
        "commands": commands,
    }
    if platform not in ONLINE_PLATFORMS:
        return None, data

    plain = {re.sub(r"[^a-z0-9+-]", "", name.lower()): name for name in reversed(commands)}
    named: dict[str, str] = {}
    used = set()
    wanted = _PLATFORM_KEYS[platform]
    for key in wanted:
        if name := next((plain[a] for a in _ALIASES[key] if a in plain), None):
            named[key] = commands[name]
            used.add(name)
    # A single power button serves as both on and off.
    if "on" in wanted and (power := plain.get("power")):
        for key in ("on", "off"):
            if key not in named:
                named[key] = commands[power]
                used.add(power)

    needed = {"light": ("on", "off"), "switch": ("on", "off"), "cover": ("open", "close")}.get(
        platform, ()
    )
    if not named or any(key not in named for key in needed):
        return None, data
    data["commands"] = named | {n: c for n, c in commands.items() if n not in used}
    return platform, data
