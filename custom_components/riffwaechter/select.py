from datetime import datetime, timezone

from homeassistant.components.select import SelectEntity
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.util import dt
from . import tank_device


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([ReviewSelect(entry)])


class ReviewSelect(SelectEntity):
    _attr_should_poll = False
    _attr_name = "Riffwächter Vermutung auswählen"
    _attr_icon = "mdi:clipboard-list-outline"

    def __init__(self, entry):
        self.monitor = entry.runtime_data
        self._attr_unique_id = entry.entry_id + "_review_select"
        self._attr_device_info = tank_device(entry)

    async def async_added_to_hass(self):
        self.async_on_remove(async_dispatcher_connect(
            self.hass, self.monitor.signal, self.async_write_ha_state))

    def items(self):
        out = {}
        for e in reversed(self.monitor.data.get("reviews", [])):
            stamp = dt.as_local(datetime.fromtimestamp(e["t"], timezone.utc))
            out[f'{stamp:%d.%m.%Y %H:%M:%S %z} · {e["title"]} · {e["state"]}'] = e["id"]
        return out

    @property
    def options(self):
        return list(self.items()) or ["Keine Vermutungen"]

    @property
    def current_option(self):
        items = self.items()
        return next((k for k, v in items.items() if v == self.monitor.data.get("selected")),
                    None if items else "Keine Vermutungen")

    async def async_select_option(self, option):
        self.monitor.data["selected"] = self.items().get(option)
        self.monitor.save()
