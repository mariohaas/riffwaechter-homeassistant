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


def offset_inputs(hass, cfg):
    """Find the raw ReefManager pH and same-result AquaWiz original water pH."""
    registry = er.async_get(hass)
    sources = []
    for entry in hass.config_entries.async_entries("reefmanager"):
        entity = registry.async_get_entity_id("sensor", "reefmanager", entry.entry_id + "_ph")
        if entity:
            sources.append(entity)
    source = cfg.get("reefmanager_ph") or (sources[0] if len(sources) == 1 else None)
    if source not in sources:
        source = None
    raw = hass.states.get(source) if source else None
    current = number(raw.state) if raw else None
    anchor = registry.async_get(cfg["kh"])
    kh = hass.states.get(cfg["kh"])
    if (anchor and anchor.platform == "aquawiz" and anchor.unique_id.endswith("_alkalinity")
            and kh and number(kh.state) is not None):
        stamp = kh.attributes.get("last_measurement_utc")
        key = anchor.unique_id.removesuffix("_alkalinity") + "_ph"
        entity = registry.async_get_entity_id("sensor", "aquawiz", key)
        ph = hass.states.get(entity) if entity else None
        if (stamp and ph and registry.async_get(entity).config_entry_id == anchor.config_entry_id
                and ph.attributes.get("last_measurement_utc") == stamp):
            return source, current, stamp, number(ph.state)
    return source, current, None, None
