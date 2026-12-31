"""One tank per entry. Represent each physical addition exactly once."""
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
        **{vol.Optional(k): entity for k in ("ph", "co2", "light", "schedule",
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
        schema = vol.Schema({
            vol.Required("name"): str,
            vol.Required("kind", default="ml"): vol.In({
                "ml": "Zähler (ml)", "dkh": "Zähler (dKH)",
                "interval": "dKH seit der letzten Probe (direkt)",
                "tank": "Kanisterfüllstand (ml, geschätzt)",
                "plan": "Sollmenge (geschätzt)"}),
            vol.Optional("entity"): selector.EntitySelector(),
            vol.Required("factor", default=706 if not sources else 16): numeric(.001, 1e7),
            vol.Required("daily", default=0): numeric(0, 20),
            vol.Required("more", default=False): bool,
        })
        return self.async_show_form(step_id="source", data_schema=schema, errors=errors)


class Options(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)
        field = vol.Optional("target", description={"suggested_value": self.config_entry.options.get("target")})
        schema = {field: selector.EntitySelector(selector.EntitySelectorConfig(domain="sensor"))}
        if not self.config_entry.data.get("sources"):
            schema[vol.Optional("no_dosing", default=self.config_entry.options.get("no_dosing", False))] = bool
        return self.async_show_form(step_id="init", data_schema=vol.Schema(schema))
