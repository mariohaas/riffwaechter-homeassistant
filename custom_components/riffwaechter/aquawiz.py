"""Read paired AquaWiz measurements without relying on display names."""
from homeassistant.helpers import entity_registry as er

from .core import number


def paired_delta(hass, kh):
    """Match the KH sensor's AquaWiz entry, instrument and exact lab result."""
    registry = er.async_get(hass)
    anchor = registry.async_get(kh.entity_id)
    if not anchor or anchor.platform != "aquawiz" or not anchor.unique_id.endswith("_alkalinity"):
        return {}
    instrument = anchor.unique_id.removesuffix("_alkalinity")
    source = {"aw_source": anchor.unique_id}
    stamp = kh.attributes.get("last_measurement_utc")
    if not stamp:
        return source

    def sibling(key):
        entity_id = registry.async_get_entity_id("sensor", "aquawiz", f"{instrument}_{key}")
        entry = registry.async_get(entity_id) if entity_id else None
        if not entry or entry.config_entry_id != anchor.config_entry_id:
            return None
        state = hass.states.get(entity_id)
        if (state and number(state.state) is not None
                and state.attributes.get("last_measurement_utc") == stamp):
            return state
        return None

    delta = sibling("delta_ph")
    if delta and all(k in delta.attributes for k in ("ph", "ph_o")):
        ph, ph_o = (number(delta.attributes[k]) for k in ("ph", "ph_o"))
    else:
        left, right = sibling("ph"), sibling("ph_o")
        if not left or not right:
            return source
        ph, ph_o = number(left.state), number(right.state)
    if ph is None or ph_o is None or not (5 < ph < 11 and 5 < ph_o < 11):
        return source
    return {**source, "aw_delta": round(ph - ph_o, 4), "aw_ph": ph, "aw_ph_o": ph_o}
