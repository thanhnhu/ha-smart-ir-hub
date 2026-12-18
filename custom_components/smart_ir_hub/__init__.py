"""Smart IR Hub: infrared appliances with two-way remote sync."""

from __future__ import annotations

from pathlib import Path
import zlib

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from . import websocket
from .const import CONF_LEARNED, CONF_PLATFORM, DOMAIN, PLATFORM_CUSTOM
from .runtime import Runtime, options

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Serve the remote card and the management panel."""
    websocket.async_register(hass)
    if "frontend" not in hass.config.components:
        return True
    from homeassistant.components import panel_custom
    from homeassistant.components.frontend import add_extra_js_url
    from homeassistant.components.http import StaticPathConfig

    urls = {}
    for name in ("remote-card", "panel"):
        path = Path(__file__).parent / "www" / f"{name}.js"
        url = f"/{DOMAIN}_static/{name}.js"
        await hass.http.async_register_static_paths([StaticPathConfig(url, str(path), False)])
        # The version stays the same during development, so tag the content.
        tag = zlib.crc32(await hass.async_add_executor_job(path.read_bytes))
        urls[name] = f"{url}?v={tag:x}"
    add_extra_js_url(hass, urls["remote-card"])
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=DOMAIN,
        webcomponent_name="smart-ir-hub-panel",
        sidebar_title="Smart IR Hub",
        sidebar_icon="mdi:remote",
        module_url=urls["panel"],
        require_admin=True,
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up one appliance."""
    kind = entry.data[CONF_PLATFORM]
    main = [] if kind == PLATFORM_CUSTOM else [Platform(kind)]
    learned = bool(options(entry).get(CONF_LEARNED))
    extra = [Platform.BUTTON]
    if (main or learned) and options(entry).get("receiver"):
        extra.append(Platform.EVENT)
    # Covers have no "off" to time.
    if main and main != [Platform.COVER]:
        extra.append(Platform.NUMBER)
    entry.runtime_data = Runtime(platforms=[*main, *extra])
    # The buttons depend on the main entity, so it has to come first.
    if main:
        await hass.config_entries.async_forward_entry_setups(entry, main)
    await hass.config_entries.async_forward_entry_setups(entry, extra)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload one appliance."""
    return await hass.config_entries.async_unload_platforms(entry, entry.runtime_data.platforms)
