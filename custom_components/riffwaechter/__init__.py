"""Read-only observation of one reef tank."""
from datetime import timedelta
from time import time, monotonic

from homeassistant.components import persistent_notification
from homeassistant.core import callback
from homeassistant.helpers.event import async_call_later

from .feedback import blocked, calibration, decide, refresh, watch_offset, watch_sample
from .night import update_night
from .aquawiz import paired_delta, offset_inputs

from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .live import capture, dashboard, prune
from .core import HOUR, evaluate, mark_major_intervention, number, sample_time, ph_correction

DOMAIN = "riffwaechter"
PLATFORMS = ["sensor", "button", "select"]


def tank_device(entry):
    """Use the stable entry ID even when the tank's KH source changes."""
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title or "Riffwächter",
        model="Riffwächter",
    )


def active(value):
    if value in ("on", "off"):
        return value == "on"
    n = number(value)
    return None if n is None else n > 0


def phase_at(history, schedule):
    stable = [r["light"] for r in history[-16:]]
    if len(stable) == 16 and history[-1]["t"] - history[-16]["t"] <= 1000:
        if None not in stable and len(set(stable)) == 1:
            return "Tag" if stable[0] else "Nacht"
    return "unbekannt" if schedule is None else ("Tag" if schedule else "Nacht")


class Monitor:
    def __init__(self, hass, entry):
        self.hass = hass
        self.entry = entry
        self.cfg = entry.data
        self.signal = DOMAIN + "_" + entry.entry_id
        self.store = Store(hass, 1, self.signal)
        self.buffer = Store(hass, 1, self.signal + "_buffer")
        self.history = []
        self.data = {}
        self.confirm_until = 0
        self.cancel_reset = None

    @callback
    def disarm(self, now=None):
        self.confirm_until = 0
        if self.cancel_reset:
            self.cancel_reset()
            self.cancel_reset = None
            persistent_notification.async_dismiss(self.hass, self.signal)

    async def reset(self):
        if not self.confirm_until or monotonic() >= self.confirm_until:
            self.disarm()
            self.confirm_until = monotonic() + 30
            self.cancel_reset = async_call_later(self.hass, 30, self.disarm)
            persistent_notification.async_create(
                self.hass, "Zum Löschen aller Lerndaten für " + self.cfg["kh"] +
                " innerhalb von 30 Sekunden dieselbe Taste erneut drücken. "
                "Andernfalls verfällt die Bestätigung.",
                title="Riffwächter – Becken neu starten?", notification_id=self.signal)
            return
        self.disarm()
        cutoff = int(time())
        self.history.clear()
        self.data = {"schema": 1, "reset_at": cutoff, "bio": "Lernphase",
                     "quality": "Warte auf erste neue Probe", "reason": "Becken neu gestartet"}
        await self.store.async_save(self.data)
        await self.buffer.async_save(self.history)
        async_dispatcher_send(self.hass, self.signal)

    def target(self):
        entity = getattr(self.entry, "options", {}).get("target")
        if not entity and self.cfg["kh"].endswith("_aquawiz_kh"):
            entity = self.cfg["kh"][:-3] + "_target_kh"
        value = self.hass.states.get(entity) if entity else None
        return number(value.state) if value else None

    def read(self, key):
        entity = self.cfg.get(key)
        state = self.hass.states.get(entity) if entity else None
        return state.state if state else None

    def save(self):
        self.store.async_delay_save(lambda: self.data, 5)
        async_dispatcher_send(self.hass, self.signal)

    async def respond(self, key, revision, action):
        from homeassistant.exceptions import HomeAssistantError
        try:
            decide(self.data, key, revision, action, int(time()))
        except ValueError as exc:
            raise HomeAssistantError(str(exc)) from exc
        self.save()
        await self.tick()

    def maintenance(self, kind):
        now = int(time())
        self.data.setdefault("events", []).append([now, kind])
        if kind == "lime":
            self.data["lime_reset"] = now
            self.data["lime"] = "Unklar"
        if kind == "major":
            mark_major_intervention(self.data, now)
        else:
            self.data["pause"] = max(self.data.get("pause", 0), now + 3 * HOUR)
        self.data["quality"] = "Wartung"
        self.data["reason"] = "Lernen nach Wartung pausiert"
        self.data["lime"] = "Unklar"
        self.save()

    def kh_error(self, message):
        if self.data.get("kh_error") and self.data.get("quality") == message:
            return
        self.data.update(kh_error=True, quality=message, reason="Keine aktuelle KH-Probe",
                         lime="Unklar", dashboard={})
        self.save()

    async def tick(self, now=None):
        t = int(time())
        cfg, data = self.cfg, self.data
        history = self.history
        meters = {}
        for src in cfg["sources"]:
            if src.get("entity"):
                state = self.hass.states.get(src["entity"])
                meters[src["key"]] = number(state.state) if state else None
        context = dict(t=t, meters=meters, light=active(self.read("light")),
                       co2=number(self.read("co2")), ph=number(self.read("ph")))
        context["schedule"] = active(self.read("schedule"))
        context["extra"] = {k: number(self.read(k)) for k in
                            ("no3", "po4", "salinity", "calcium")}
        source, current, result, original = offset_inputs(self.hass, cfg)
        context.update(rm_source=source, rm_ph=current)
        history.append(context)
        hour = None
        if result:
            try:
                stamp_time = sample_time(str(result), self.hass.config.time_zone, False)
                if stamp_time <= t:
                    hour = sample_time(str(result), self.hass.config.time_zone, True)
            except (ValueError, TypeError, OverflowError):
                pass
        before = repr((data.get("reviews"), data.get("buffer_run"), data.get("selected")))
        refresh(data, t)
        calibration(data, history, source, current, t)
        skip = blocked(data, source, hour, t)
        pair = {} if skip else ph_correction(history, t, source, cfg["kh"], current,
                                              data.get("ph_pair"), hour, original)
        watch_offset(data, pair)
        run = data.get("buffer_run", {})
        status = ("ReefManager-pH auswählen" if not source else
                  "ReefManager-pH nicht verfügbar" if current is None else
                  "Stabilisierung" if "back" in run else
                  "Kalibrierung vermutet" if run else
                  "Kalibrierung – Probe ausgesetzt" if skip else
                  "Warte auf passendes Messpaar" if not pair else "Aktuell")
        if (before != repr((data.get("reviews"), data.get("buffer_run"), data.get("selected")))
                or (pair, status, source) != (data.get("ph_pair"), data.get("ph_status"), data.get("rm_source"))):
            data.update(ph_pair=pair, ph_status=status, rm_source=source)
            self.save()
        if cfg.get("ph") == source and run:
            context["ph"] = None
        context["phase"] = phase_at(history, context["schedule"])
        history[:] = [r for r in history if t - r["t"] <= 3 * HOUR]
        self.buffer.async_delay_save(lambda: self.history, 5)
        if capture(data, context, cfg):
            self.save()
        kh = self.hass.states.get(cfg["kh"])
        attr = cfg["time_attr"]
        if kh is None:
            return self.kh_error("KH-Entität fehlt")
        if number(kh.state) is None:
            return self.kh_error("KH-Wert nicht verfügbar")
        stamp = kh.last_updated.isoformat() if attr == "-" else kh.attributes.get(attr)
        if not stamp:
            return self.kh_error(f"KH-Zeitattribut fehlt: {attr}")
        try:
            when = sample_time(str(stamp), self.hass.config.time_zone, cfg["hourly"])
        except (ValueError, TypeError, OverflowError):
            return self.kh_error("KH-Zeitstempel ungültig")
        if when > t:
            return self.kh_error("KH-Probenzeit liegt in der Zukunft")
        if t - when >= 2 * HOUR:
            return self.kh_error("KH-Probe mindestens zwei Stunden alt")
        last = data["hours"][-1] if data.get("hours") else None
        if when <= max(data.get("reset_at", -1), cfg.get("inputs_since", -1)):
            return self.kh_error("Warte auf erste neue Probe")
        if last and when < last["t"]:
            return self.kh_error("KH-Probe älter als letzte Auswertung")
        recovered = data.pop("kh_error", False) or data.get("quality") == "KH oder Zeitstempel fehlt bzw. veraltet"
        if last and when == last["t"]:
            # The measurement was already evaluated. Restore its display only.
            if recovered:
                data["quality"] = ", ".join(dict.fromkeys(last["flags"])) or "Gut"
                data["reason"] = last["reason"]
                data["lime"] = last["lime"]
                data["dashboard"] = dashboard(data["hours"])
                if t <= data.get("pause", -1):
                    data.update(quality="Wartung", reason="Lernen nach Wartung pausiert", lime="Unklar")
                self.save()
            return
        close = min(history, key=lambda r: abs(r["t"] - when))
        if abs(close["t"] - when) > 90:
            close = {"phase": "unbekannt", "flags": ["Probenkontext fehlt"]}
        sample = {**close, "t": when, "kh": number(kh.state),
                  "reported": str(stamp), "received": t,
                  "config": len(data["configurations"]) - 1}
        sample.update(paired_delta(self.hass, kh))
        sample['time_zone'] = self.hass.config.time_zone
        # Original water pH reported by AquaWiz belongs to the same lab result.
        ph = self.hass.states.get(cfg["ph"]) if cfg.get("ph") else None
        if ph and attr != "-" and ph.attributes.get(attr) == stamp:
            sample["ph"] = number(ph.state)
        elif ph and attr != "-" and attr in ph.attributes:
            sample["ph"] = None
        if cfg.get("ph") == source and blocked(data, source, when, t):
            sample["ph"] = None
        sample["meters"] = dict(sample.get("meters", {}))
        for src in cfg["sources"]:
            if src["kind"] == "interval":
                value = self.hass.states.get(src["entity"])
                # Only a matching measurement can confirm an interval dose.
                if value and attr != "-" and value.attributes.get(attr) == stamp:
                    sample["meters"][src["key"]] = number(value.state)
                else:
                    sample["meters"][src["key"]] = None
        # No configured sources means unknown, unless explicitly confirmed.
        options = getattr(self.entry, "options", {})
        if not cfg.get("sources") and options.get("no_dosing"):
            cfg = {**cfg, "sources": [{"kind": "interval", "key": "no_dosing"}]}
            sample["meters"]["no_dosing"] = 0
        if evaluate(data, sample, cfg):
            update_night(data, self.target())
            watch_sample(data)
            data["dashboard"] = dashboard(data["hours"])
            self.save()


async def async_setup_entry(hass, entry):
    from pathlib import Path
    import logging
    try:
        from homeassistant.components.http import StaticPathConfig
        from homeassistant.components.frontend import add_extra_js_url
        url = "/riffwaechter/feedback-card.js"
        if url not in hass.data:
            hass.data[url] = True
            try:
                await hass.http.async_register_static_paths([
                    StaticPathConfig(url, str(Path(__file__).with_name("feedback-card.js")), False)])
                add_extra_js_url(hass, url + "?v=15")
            except Exception:
                hass.data.pop(url, None)
                raise
    except Exception:
        logging.getLogger(__name__).exception("Dashboard-Karte konnte nicht geladen werden")
    monitor = entry.runtime_data = Monitor(hass, entry)
    entry.async_on_unload(monitor.disarm)
    monitor.data = await monitor.store.async_load() or {}
    monitor.data.setdefault("schema", 1)
    monitor.data.pop("ph_corrected", None)
    from homeassistant.helpers import entity_registry as er
    registry = er.async_get(hass)
    old = registry.async_get_entity_id("sensor", DOMAIN, entry.entry_id + "_ph_corrected")
    if old:
        registry.async_remove(old)
    monitor.history = await monitor.buffer.async_load() or monitor.data.pop("context", [])
    if "reset_at" in monitor.data:
        monitor.history = [r for r in monitor.history if r["t"] > monitor.data["reset_at"]]
    cutoff = entry.data.get("inputs_since", -1)
    if cutoff >= 0:
        monitor.history = [r for r in monitor.history if r["t"] > cutoff]
        if monitor.data.get("inputs_since") != cutoff:
            monitor.data["inputs_since"] = cutoff
            monitor.data["quality"] = "Sensorwechsel – warte auf neue Probe"
            monitor.data["dashboard"] = {}
            monitor.data.get("night", {}).pop("forecast", None)
            monitor.data.setdefault("configurations", []).append(
                {"from": cutoff, "values": dict(entry.data)})
            monitor.save()
    prune(monitor.data, int(time()))
    await monitor.tick()
    monitor.save()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(async_track_time_interval(hass, monitor.tick, timedelta(minutes=1)))
    return True


async def async_unload_entry(hass, entry):
    if await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        monitor = entry.runtime_data
        await monitor.store.async_save(monitor.data)
        await monitor.buffer.async_save(monitor.history)
        return True
    return False
