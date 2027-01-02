"""Serve the card locally and load it with the Lovelace panel."""
import asyncio
import logging
from pathlib import Path

URL = "/riffwaechter/feedback-card.js"
TARGET = URL + "?v=16"
_LOG = logging.getLogger(__name__)


async def sync_resource(resources):
    await resources.async_get_info()
    matches = [item for item in resources.async_items()
               if item["url"].partition("?")[0] == URL]
    if not matches:
        await resources.async_create_item({"url": TARGET, "res_type": "module"})
    else:
        for item in matches:
            if item["url"] != TARGET or item.get("type") != "module":
                await resources.async_update_item(item["id"], {"url": TARGET, "res_type": "module"})


async def setup_card(hass):
    from homeassistant.components.http import StaticPathConfig

    lock = hass.data.setdefault(URL + ":lock", asyncio.Lock())
    async with lock:
        if not hass.data.get(URL):
            path = Path(__file__).with_name("feedback-card.js")
            if not await hass.async_add_executor_job(path.is_file):
                raise FileNotFoundError(path)
            await hass.http.async_register_static_paths([StaticPathConfig(URL, str(path), False)])
            hass.data[URL] = True

        from homeassistant.components.lovelace import LOVELACE_DATA
        from homeassistant.components.lovelace.resources import ResourceStorageCollection

        panel = hass.data.get(LOVELACE_DATA)
        resources = getattr(panel, "resources", None)
        if isinstance(resources, ResourceStorageCollection):
            await sync_resource(resources)
        elif not resources or not any(
                item["url"].partition("?")[0] == URL for item in resources.async_items() or []):
            _LOG.warning("Riffwächter: %s in Lovelace als JavaScript-Modul eintragen", TARGET)
