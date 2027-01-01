from homeassistant.components.button import ButtonEntity

from . import tank_device


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(Event(entry, key, label) for key, label in {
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
            "water": "mdi:water-sync",
            "clean": "mdi:broom",
            "lime": "mdi:air-filter",
            "major": "mdi:tools",
            "reset": "mdi:restart-alert",
        }[key]
        self._attr_name = "Riffwächter " + label
        self._attr_unique_id = entry.entry_id + "_event_" + key

    async def async_press(self):
        if self.key == "reset":
            await self.monitor.reset()
            return
        self.monitor.maintenance(self.key)
