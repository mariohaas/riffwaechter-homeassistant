"""Read-only observation of one reef tank."""
from datetime import timedelta
from time import time

from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .live import capture, dashboard
from .core import HOUR, evaluate, number, sample_time

DOMAIN = "riffwaechter"
PLATFORMS = ["sensor", "button"]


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
        self.cfg = entry.data
        self.signal = DOMAIN + "_" + entry.entry_id
        self.store = Store(hass, 1, self.signal)
        self.buffer = Store(hass, 1, self.signal + "_buffer")
        self.history = []
        self.data = {}

    def read(self, key):
        entity = self.cfg.get(key)
        state = self.hass.states.get(entity) if entity else None
        return state.state if state else None

    def save(self):
        self.store.async_delay_save(lambda: self.data, 5)
        async_dispatcher_send(self.hass, self.signal)

    def maintenance(self, kind):
        now = int(time())
        self.data.setdefault("events", []).append([now, kind])
        if kind == "lime":
            self.data["lime_reset"] = now
            self.data["lime"] = "Unklar"
        self.data["pause"] = max(self.data.get("pause", 0), now + 3 * HOUR)
        self.data["quality"] = "Wartung"
        self.data["reason"] = "Lernen nach Wartung pausiert"
        self.data["lime"] = "Unklar"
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
        history.append(context)
        context["phase"] = phase_at(history, context["schedule"])
        history[:] = [r for r in history if t - r["t"] <= 3 * HOUR]
        self.buffer.async_delay_save(lambda: self.history, 5)
        if capture(data, context, cfg):
            self.save()
        kh = self.hass.states.get(cfg["kh"])
        attr = cfg["time_attr"]
        try:
            if kh is None or number(kh.state) is None:
                raise ValueError
            stamp = kh.last_updated.isoformat() if attr == "-" else kh.attributes.get(attr)
            when = sample_time(str(stamp), self.hass.config.time_zone, cfg["hourly"])
            if not 0 <= t - when < 2 * HOUR:
                raise ValueError
        except (ValueError, TypeError):
            if data.get("quality") == "KH oder Zeitstempel fehlt bzw. veraltet":
                return
            data["quality"] = "KH oder Zeitstempel fehlt bzw. veraltet"
            data["lime"] = "Unklar"
            data["dashboard"] = {}
            data["reason"] = "Keine aktuelle KH-Probe"
            self.save()
            return
        if data.get("hours") and when <= data["hours"][-1]["t"]:
            return
        close = min(history, key=lambda r: abs(r["t"] - when))
        if abs(close["t"] - when) > 90:
            close = {"phase": "unbekannt", "flags": ["Probenkontext fehlt"]}
        sample = {**close, "t": when, "kh": number(kh.state),
                  "reported": str(stamp), "received": t,
                  "config": len(data["configurations"]) - 1}
        # Original water pH reported by AquaWiz belongs to the same lab result.
        ph = self.hass.states.get(cfg["ph"]) if cfg.get("ph") else None
        if ph and attr != "-" and ph.attributes.get(attr) == stamp:
            sample["ph"] = number(ph.state)
        elif ph and attr != "-" and attr in ph.attributes:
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
        if evaluate(data, sample, cfg):
            data["dashboard"] = dashboard(data["hours"])
            self.save()


async def async_setup_entry(hass, entry):
    monitor = entry.runtime_data = Monitor(hass, entry)
    monitor.data = await monitor.store.async_load() or {}
    monitor.data.setdefault("schema", 1)
    monitor.history = await monitor.buffer.async_load() or monitor.data.pop("context", [])
    await monitor.tick()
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
