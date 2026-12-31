from homeassistant.components.sensor import SensorEntity
from homeassistant.helpers.dispatcher import async_dispatcher_connect


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(Status(entry, key, label) for key, label in {
        "bio": "Biologische Ampel", "quality": "Datenqualität", "lime": "Atemkalk",
        "pattern": "Dosiermuster"}.items())


class Status(SensorEntity):
    _attr_should_poll = False

    def __init__(self, entry, key, label):
        self.monitor = entry.runtime_data
        self.key = key
        self._attr_name = "Riffwächter " + label
        self._attr_unique_id = entry.entry_id + "_" + key

    async def async_added_to_hass(self):
        self.async_on_remove(async_dispatcher_connect(
            self.hass, self.monitor.signal, self.async_write_ha_state))

    @property
    def native_value(self):
        return self.monitor.data.get(self.key, "Unklar")

    @property
    def extra_state_attributes(self):
        if self.key == "bio":
            data = self.monitor.data
            last = (data.get("hours") or [{}])[-1]
            return {"referenzen": data.get("references"), "probe_unix": last.get("t"),
                    "kh_verbrauch_dkh_h": last.get("rate"), "phase": last.get("phase"),
                    "zusatzwerte": last.get("extra")}
        return {}
