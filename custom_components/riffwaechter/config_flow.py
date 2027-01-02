"""One tank per entry. Represent each physical addition exactly once."""
from time import time

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector

from . import DOMAIN


def numeric(lo, hi):
    return vol.All(vol.Coerce(float), vol.Range(min=lo, max=hi))


def fields():
    entity = selector.EntitySelector()
    return vol.Schema({
        vol.Required("kh"): entity,
        **{vol.Optional(k): entity for k in ("reefmanager_ph", "ph", "co2", "light", "schedule",
                                             "no3", "po4", "salinity", "calcium")},
        vol.Required("time_attr", default="last_measurement_utc"): str,
        vol.Required("hourly", default=True): bool,
        vol.Required("volume", default=80): numeric(1, 100000),
        vol.Required("co2_ref", default=800): numeric(300, 5000),
        vol.Required("co2_high", default=1200): numeric(300, 10000),
        vol.Required("kh_drop", default=.4): numeric(.05, .95),
        vol.Required("ph_drop", default=.12): numeric(.01, 1),
        vol.Required("add", default=True): bool,
    })


class Flow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return Options()

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            if user_input["co2_high"] <= user_input["co2_ref"]:
                errors["base"] = "bounds"
            else:
                await self.async_set_unique_id(user_input["kh"])
                self._abort_if_unique_id_configured()
                self.data = {**user_input, "sources": []}
                if self.data.pop("add"):
                    return await self.async_step_source()
                return self.finish()
        return self.async_show_form(step_id="user", data_schema=fields(), errors=errors)

    def finish(self):
        return self.async_create_entry(title="Riffwächter", data=self.data)

    async def async_step_source(self, user_input=None):
        errors = {}
        sources = self.data["sources"]
        if user_input is not None:
            src = dict(user_input)
            more = src.pop("more")
            if src["kind"] == "plan":
                src.pop("entity", None)
                src["key"] = "plan_" + str(len(sources))
            else:
                src["key"] = src.get("entity")
            name = src["name"].strip().casefold()
            if not name or not src["key"] or any(
                s["key"] == src["key"] or s["name"].strip().casefold() == name
                for s in sources
            ):
                errors["base"] = "source"
            else:
                sources.append(src)
                if not more:
                    return self.finish()
        schema = source_fields(not sources)
        return self.async_show_form(step_id="source", data_schema=schema, errors=errors)


def source_fields(first):
    return vol.Schema({
            vol.Required("name"): str,
            vol.Required("kind", default="ml"): vol.In({
                "ml": "Zähler (ml)", "dkh": "Zähler (dKH)",
                "interval": "dKH seit der letzten Probe (direkt)",
                "tank": "Kanisterfüllstand (ml, geschätzt)",
                "plan": "Sollmenge (geschätzt)"}),
            vol.Optional("entity"): selector.EntitySelector(),
            vol.Required("factor", default=706 if first else 16): numeric(.001, 1e7),
            vol.Required("daily", default=0): numeric(0, 20),
            vol.Required("more", default=False): bool,
        })


def inputs_changed(old, new, options, updated):
    """Keep thresholds and labels out of the measurement boundary."""
    keys = ("kh", "ph", "co2", "light", "schedule", "time_attr", "hourly", "volume")
    def meters(cfg):
        return [{k: v for k, v in src.items() if k != "name"} for src in cfg["sources"]]
    return (any(old.get(k) != new.get(k) for k in keys)
            or meters(old) != meters(new)
            or bool(options.get("no_dosing")) != bool(updated.get("no_dosing")))


class Options(config_entries.OptionsFlow):
    """Stage changes locally until the user finishes all edits."""

    def duplicate(self, kh):
        return any(e.entry_id != self.config_entry.entry_id and
                   (e.unique_id == kh or e.data.get("kh") == kh)
                   for e in self.hass.config_entries.async_entries(DOMAIN))

    async def async_step_init(self, user_input=None):
        entry = self.config_entry
        if not hasattr(self, "draft"):
            self.original = (dict(entry.data), dict(entry.options))
            self.draft = {**entry.data, **entry.options}
            self.sources = [dict(src) for src in entry.data["sources"]]
        errors = {}
        if user_input is not None:
            self.draft = dict(user_input)
            action = self.draft.pop("action")
            if self.draft["co2_high"] <= self.draft["co2_ref"]:
                errors["base"] = "bounds"
            elif self.duplicate(self.draft["kh"]):
                errors["base"] = "duplicate"
            elif action == "save":
                return self.finish()
            else:
                self.index = None if action == "new" else int(action)
                return await self.async_step_source()
        schema = {k: v for k, v in fields().schema.items() if str(k) != "add"}
        schema[vol.Optional("target")] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain="sensor"))
        if not self.sources:
            schema[vol.Optional("no_dosing", default=False)] = bool
        choices = {"save": "Einstellungen speichern"}
        for i, src in enumerate(self.sources):
            choices[str(i)] = f'{src["name"]} – {src.get("entity", "Sollmenge")} bearbeiten'
        choices["new"] = "Dosierweg hinzufügen"
        schema[vol.Required("action", default="save")] = vol.In(choices)
        return self.async_show_form(step_id="init", errors=errors,
            data_schema=self.add_suggested_values_to_schema(vol.Schema(schema), self.draft))

    async def async_step_source(self, user_input=None):
        new = self.index is None
        values = {} if new else self.sources[self.index]
        errors = {}
        if user_input is not None:
            values = dict(user_input)
            if not new and values.pop("remove", False):
                self.sources.pop(self.index)
                return await self.async_step_init()
            others = [s for i, s in enumerate(self.sources) if i != self.index]
            keys = {s["key"] for s in others}
            if values["kind"] == "plan":
                values.pop("entity", None)
                values["key"] = next(f"plan_{i}" for i in range(len(keys)+1)
                                     if f"plan_{i}" not in keys)
            else:
                values["key"] = values.get("entity")
            name = values["name"].strip().casefold()
            if (not name or not values["key"] or values["key"] in keys
                    or any(s["name"].strip().casefold() == name for s in others)):
                errors["base"] = "source"
            else:
                if new:
                    self.sources.append(values)
                else:
                    self.sources[self.index] = values
                self.draft.pop("no_dosing", None)
                return await self.async_step_init()
        schema = {k: v for k, v in source_fields(not self.sources).schema.items()
                  if str(k) != "more"}
        if not new:
            schema[vol.Optional("remove", default=False)] = bool
        return self.async_show_form(step_id="source", errors=errors,
            data_schema=self.add_suggested_values_to_schema(vol.Schema(schema), values))

    def finish(self):
        entry = self.config_entry
        if self.original != (dict(entry.data), dict(entry.options)):
            return self.async_abort(reason="changed")
        data = {**self.draft, "sources": self.sources}
        options = {k: data.pop(k) for k in ("target", "no_dosing") if k in data}
        if inputs_changed(entry.data, data, entry.options, options):
            data["inputs_since"] = int(time())
        elif "inputs_since" in entry.data:
            data["inputs_since"] = entry.data["inputs_since"]
        if self.hass.config_entries.async_update_entry(
            entry, data=data, unique_id=data["kh"], options=options
        ):
            self.hass.config_entries.async_schedule_reload(entry.entry_id)
        return self.async_create_entry(title="", data=options)
