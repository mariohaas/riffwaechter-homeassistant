from datetime import datetime, timedelta, timezone
from time import time

from homeassistant.core import callback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from . import tank_device
from .quality import report
from .feedback import queue, selected, signed
from .live import oldest_sample, storage_mb


UNITS = {"aw_delta": None, "consumption": "dKH", "expected": "dKH", "difference": "%",
         "coverage": "h", "ph_delta": None, "observations": "h"}


NIGHT = {
    "pattern": "KH-Nachtmuster", "compensation": "KH-Tagesausgleich",
    "change": "KH-Veränderung letzte Nacht", "dose": "KH-Zugabe letzte Nacht",
    "use": "KH-Verbrauch letzte Nacht", "reference": "Erwartete KH-Änderung ohne Zugabe",
    "observed": "Typische gemessene KH-Änderung nachts",
    "morning": "Morgen-KH ohne Zugabe", "need": "Rechnerischer KH-Nachtbedarf",
}
UNITS.update({"night_" + k: "dKH" for k in NIGHT if k not in ("pattern", "compensation")})


def night_value(data, key):
    model = data.get("night", {})
    if key in ("morning", "need"):
        if (data.get("kh_error") or data.get("quality") == "KH oder Zeitstempel fehlt bzw. veraltet"
                or data.get("bio") in ("Gelb", "Rot") or data.get("quality") == "Wartung"):
            return None
        return model.get("forecast", {}).get(key)
    if key in ("change", "dose", "use"):
        if not model.get("complete"):
            return None
        last = model["nights"][-1]
        if key == "use":
            return -last["net"] if last["net"] is not None else None
        return last[key]
    return model.get(key, "Lernphase" if key == "pattern" else None)


async def async_setup_entry(hass, entry, async_add_entities):
    import voluptuous as vol
    from homeassistant.helpers import entity_platform
    entity_platform.async_get_current_platform().async_register_entity_service(
        "rueckmeldung", {vol.Required("event"): str, vol.Required("revision"): int,
                         vol.Required("action"): vol.In(["yes", "no", "later"])}, "async_review")
    async_add_entities(Status(entry, key, label) for key, label in {
        "storage_mb": "Speicherbedarf",
        "oldest_sample": "Ältester gespeicherter Messwert",
        "last_cleanup": "Letzte automatische Speicherbereinigung",
        **{"night_" + k: label for k, label in NIGHT.items()},
        "ph_offset": "pH-Offset",
        "setting": "AquaWiz Offset eingeben", "ph_status": "pH-Messstatus",
        "review_rm": "Letzte bestätigte ReefManager-Kalibrierung",
        "review_aw": "Letzte bestätigte AquaWiz-Korrektur",
        "pending": "Offene Vermutungen", "why": "Begründung der Vermutung",
        "confidence": "Erkennungssicherheit", "drift": "Offset-Änderung seit Korrektur",
        "aw_delta": "AquaWiz ΔpH",
        "bio": "Biologische Ampel", "quality": "Datenqualität", "lime": "Atemkalk",
        "pattern": "Dosiermuster", "reason": "Bewertungshinweis",
        "consumption": "KH-Verbrauch 24 h", "expected": "Erwarteter KH-Verbrauch 24 h",
        "difference": "Verbrauchsabweichung 24 h", "ph_delta": "pH-Abweichung",
        "coverage": "Bilanzierte Stunden", "observations": "Gespeicherte Stunden"}.items())


class Status(SensorEntity):
    _attr_should_poll = False

    def __init__(self, entry, key, label):
        self.monitor = entry.runtime_data
        self._attr_device_info = tank_device(entry)
        self.key = key
        self._attr_native_unit_of_measurement = UNITS.get(key)
        if key in ("storage_mb", "oldest_sample", "last_cleanup", "review_rm", "review_aw"):
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
            if key == "storage_mb":
                self._size = None
                self._attr_native_unit_of_measurement = "MB"
                self._attr_state_class = SensorStateClass.MEASUREMENT
                self._attr_suggested_display_precision = 3
            else:
                self._attr_device_class = SensorDeviceClass.TIMESTAMP
        # Unitless pH differences need an explicit numeric history marker.
        # Stored hours are a rolling count, not a cumulative total.
        if key in ("ph_offset", "pending", "drift", "aw_delta", "ph_delta", "observations"):
            self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_name = "Riffwächter " + label
        self._attr_unique_id = entry.entry_id + "_" + key

    async def async_added_to_hass(self):
        if self.key == "storage_mb":
            self.async_on_remove(async_call_later(self.hass, 10, self._measure))
            self.async_on_remove(async_track_time_interval(
                self.hass, self._measure, timedelta(minutes=5)))
            return
        update = self.async_write_ha_state
        if self.key == "quality":
            self._read_quality()
            update = self._refresh_quality
            self.async_on_remove(async_track_time_interval(
                self.hass, update, timedelta(minutes=1)))
        self.async_on_remove(async_dispatcher_connect(
            self.hass, self.monitor.signal, update))

    async def _measure(self, now):
        paths = [self.hass.config.path(".storage", self.monitor.signal + suffix)
                 for suffix in ("", "_buffer")]
        self._size = await self.hass.async_add_executor_job(storage_mb, paths)
        self.async_write_ha_state()

    def _read_quality(self):
        monitor = self.monitor
        self._quality, self._details = report(
            monitor.data, monitor.cfg, monitor.entry.options, self.hass.states.get,
            int(time()), self.hass.config.time_zone)

    @callback
    def _refresh_quality(self, now=None):
        self._read_quality()
        self.async_write_ha_state()

    @property
    def icon(self):
        if self.key == "quality":
            status = getattr(self, "_details", {}).get("status")
            return {
                "Einrichtung prüfen": "mdi:wrench",
                "Messlücke": "mdi:database-alert-outline",
                "Warten": "mdi:timer-sand",
                "Lernphase": "mdi:brain",
                "Beobachtung": "mdi:eye-outline",
                "Gut": "mdi:check-circle-outline",
            }.get(status, "mdi:database-search-outline")
        if self.key == "bio":
            return {"Grün": "mdi:check-circle-outline",
                    "Gelb": "mdi:alert-outline",
                    "Rot": "mdi:alert-circle-outline"}.get(self.native_value, "mdi:traffic-light")
        return {
            "night_pattern": "mdi:weather-night",
            "night_compensation": "mdi:weather-sunny",
            "night_change": "mdi:chart-line",
            "night_dose": "mdi:water-plus",
            "night_use": "mdi:water-minus",
            "night_reference": "mdi:chart-timeline-variant",
            "night_observed": "mdi:chart-bell-curve",
            "night_morning": "mdi:weather-sunset-up",
            "night_need": "mdi:calculator",
            "ph_offset": "mdi:plus-minus",
            "setting": "mdi:plus-minus", "pending": "mdi:clipboard-check-outline",
            "storage_mb": "mdi:harddisk",
            "oldest_sample": "mdi:calendar-clock",
            "last_cleanup": "mdi:broom",
            "aw_delta": "mdi:delta",
            "bio": "mdi:traffic-light",
            "lime": "mdi:air-filter",
            "pattern": "mdi:chart-timeline-variant",
            "reason": "mdi:information-outline",
            "consumption": "mdi:water-minus",
            "expected": "mdi:chart-line",
            "difference": "mdi:percent",
            "ph_delta": "mdi:ph",
            "coverage": "mdi:clock-check-outline",
            "observations": "mdi:database-clock-outline",
        }.get(self.key, "mdi:information-outline")

    @property
    def native_value(self):
        data = self.monitor.data
        if self.key == "storage_mb":
            return self._size
        if self.key in ("oldest_sample", "last_cleanup", "review_rm", "review_aw"):
            stamp = (oldest_sample(data, self.monitor.history)
                     if self.key == "oldest_sample" else data.get(self.key))
            return datetime.fromtimestamp(stamp, timezone.utc) if stamp is not None else None
        if self.key == "ph_delta":
            last = (data.get("hours") or [{}])[-1]
            if not data.get("rm_source") or last.get("ph_source") != data["rm_source"]:
                return None
        if self.key == "ph_offset":
            return data.get("ph_pair", {}).get("offset")
        if self.key == "setting":
            return signed(data.get("ph_pair", {}).get("offset"))
        if self.key == "drift":
            base = data.get("review_aw")
            event = next((e for e in data.get("reviews", []) if e["kind"] == "aw" and e["t"] == base), None)
            pair = data.get("ph_pair")
            return round(pair["offset"]-event["after"], 4) if event and pair and pair["hour"] >= base else None
        if self.key == "pending":
            return len(queue(data, int(time())))
        if self.key in ("why", "confidence"):
            return (selected(data) or {}).get("reason" if self.key == "why" else "confidence")
        if self.key == "quality":
            return self._quality
        if self.key == "aw_delta":
            last = (data.get("hours") or [{}])[-1]
            return None if data.get("kh_error") else last.get("aw_delta")
        if self.key.startswith("night_"):
            return night_value(data, self.key[6:])
        night = data.get("night", {})
        if night.get("level") and self.key in ("bio", "reason"):
            if data.get("bio") != "Rot" or night["level"] == "Rot":
                return night["level" if self.key == "bio" else "reason"]
        if self.key == "observations":
            return len(data.get("observations", []))
        if self.key in UNITS:
            return data.get("dashboard", {}).get(self.key)
        return data.get(self.key, "Unklar")

    @property
    def extra_state_attributes(self):
        if self.key == "pending":
            data = self.monitor.data
            return {"riffwaechter_feedback": 1, "events": [
                {k: v for k, v in e.items() if k != "log"} for e in data.get("reviews", [])]}
        if self.key in ("ph_offset", "setting"):
            data = self.monitor.data
            pair = data.get("ph_pair", {})
            return {"status": data.get("ph_status"), "quelle": data.get("rm_source"),
                    "probe_unix": pair.get("hour"), "erfasst_unix": pair.get("captured"),
                    "aquawiz_ph": pair.get("aquawiz"), "reefmanager_ph": pair.get("reefmanager"),
                    "offset": pair.get("offset"), "eingabe": signed(pair.get("offset"))}
        if self.key == "aw_delta":
            last = (self.monitor.data.get("hours") or [{}])[-1]
            ref, value = last.get("aw_reference"), last.get("aw_delta")
            return {"probe_unix": last.get("t"), "phase": last.get("phase"),
                    "orientierungswert": -0.30,
                    "probenstunde_lokal": last.get("aw_hour"),
                    "vergleichstage": last.get("aw_days", 0),
                    "untergrenze": last.get("aw_limit"),
                    "abweichung": round(value - ref, 4)
                    if value is not None and ref is not None else None,
                    "ph": last.get("aw_ph"), "ph_o": last.get("aw_ph_o"),
                    "referenz": last.get("aw_reference"),
                    "wiederholt_niedrig": last.get("aw_confirmed", False)}
        if self.key == "quality":
            cfg = self.monitor.cfg
            kh = self.hass.states.get(cfg["kh"])
            attr = cfg["time_attr"]
            return {**self._details, "kh_entitaet": cfg["kh"], "zeitattribut": attr,
                    "zeitstempel": (kh.last_updated.isoformat() if attr == "-"
                                    else kh.attributes.get(attr)) if kh else None}
        if self.key == "night_pattern":
            night = self.monitor.data.get("night", {})
            return {"referenznaechte": night.get("count", 0),
                    "verbrauch_seit_unix": night.get("consuming_since"),
                    "nachtwarnung": night.get("reason"),
                    "letzte_nacht": night["nights"][-1] if night.get("complete") else None}
        if self.key == "night_need":
            forecast = self.monitor.data.get("night", {}).get("forecast", {})
            return {"ziel_dkh": forecast.get("target"), "abend_unix": forecast.get("start")}
        if self.key == "observations":
            data = self.monitor.data
            return {"beginn_unix": data.get("started"),
                    "tageswerte": len(data.get("observation_days", [])),
                    "kh_proben": len(data.get("hours", []))}
        if self.key == "bio":
            data = self.monitor.data
            last = (data.get("hours") or [{}])[-1]
            return {"referenzen": data.get("references"), "probe_unix": last.get("t"),
                    "kh_verbrauch_dkh_h": last.get("rate"), "phase": last.get("phase"),
                    "zusatzwerte": last.get("extra")}
        return {}

    async def async_review(self, event, revision, action):
        if self.key == "pending":
            await self.monitor.respond(event, revision, action)
