from homeassistant.components.button import ButtonEntity

from . import tank_device
from .feedback import selected, ACTIONS


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(Event(entry, key, label) for key, label in {
        "yes": "Vermutung bestätigen", "no": "Vermutung verwerfen", "later": "Sechs Stunden zurückstellen",
        "water": "Wasserwechsel", "clean": "Technik gereinigt",
        "lime": "Atemkalk gewechselt", "major": "Großer Eingriff",
        "reset": "Alles verlernen / Becken neu starten"}.items())


class Event(ButtonEntity):
    _attr_should_poll = False

    def __init__(self, entry, key, label):
        self.monitor = entry.runtime_data
        self._attr_device_info = tank_device(entry)
        self.key = key
        self._attr_icon = {
            "yes": "mdi:check", "no": "mdi:close", "later": "mdi:clock-outline",
            "water": "mdi:water-sync",
            "clean": "mdi:broom",
            "lime": "mdi:air-filter",
            "major": "mdi:tools",
            "reset": "mdi:restart-alert",
        }[key]
        self._attr_name = "Riffwächter " + label
        self._attr_unique_id = entry.entry_id + "_event_" + key

    async def async_added_to_hass(self):
        from homeassistant.helpers.dispatcher import async_dispatcher_connect
        self.async_on_remove(async_dispatcher_connect(self.hass, self.monitor.signal, self.async_write_ha_state))

    @property
    def available(self):
        return self.key not in ACTIONS or selected(self.monitor.data) is not None

    async def async_press(self):
        if self.key in ACTIONS:
            e = selected(self.monitor.data)
            if e:
                await self.monitor.respond(e["id"], e["rev"], self.key)
            return
        if self.key == "reset":
            await self.monitor.reset()
            return
        self.monitor.maintenance(self.key)
