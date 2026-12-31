"""Integration smoke test against Home Assistant Core in a temporary config."""
from datetime import datetime, timezone

from pathlib import Path

import pytest
from homeassistant.setup import async_setup_component
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType


@pytest.fixture
def installed_component(hass, enable_custom_integrations, monkeypatch):
    """Expose the checkout under the temporary HA custom_components package."""
    import custom_components
    root = Path(__file__).resolve().parents[1] / "custom_components"
    assert (root / "riffwaechter" / "manifest.json").is_file()
    monkeypatch.setattr(custom_components, "__path__", [str(root), *custom_components.__path__])


@pytest.mark.asyncio
async def test_setup_reload(hass, installed_component):
    assert await async_setup_component(
        hass, "homeassistant", {})
    hass.states.async_set("sensor.reef_kh", "8.0", {
        "last_measurement_utc": datetime.now(timezone.utc).isoformat()})
    flow = hass.config_entries.flow
    result = await flow.async_init("riffwaechter", context={"source": config_entries.SOURCE_USER})
    assert result["step_id"] == "user"
    result = await flow.async_configure(result["flow_id"], {
        "kh": "sensor.reef_kh", "add": True, "time_attr": "last_measurement_utc",
        "hourly": True, "volume": 80, "co2_ref": 800, "co2_high": 1200,
        "kh_drop": .4, "ph_drop": .12})
    assert result["step_id"] == "source"
    result = await flow.async_configure(result["flow_id"], {
        "name": "Kalkwasser", "entity": "sensor.pump", "kind": "ml",
        "factor": 706, "daily": 0, "more": False})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    entry = result["result"]
    assert entry.state is config_entries.ConfigEntryState.LOADED
    assert len(hass.states.async_entity_ids("button")) == 3
    assert len(hass.states.async_entity_ids("sensor")) >= 5
    await hass.services.async_call("button", "press", {
        "entity_id": hass.states.async_entity_ids("button")[0]}, blocking=True)
    await hass.async_block_till_done()
    assert len(entry.runtime_data.data["events"]) == 1
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert len(entry.runtime_data.data["events"]) == 1
    assert len(entry.runtime_data.data["hours"]) == 1
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.asyncio
async def test_short_preset(hass, installed_component):
    from custom_components.riffwaechter import phase_at
    history = [{"t": i * 60, "light": i >= 12} for i in range(16)]
    assert phase_at(history, False) == "Nacht"
    assert phase_at(history, None) == "unbekannt"
    assert phase_at([dict(r, light=True) for r in history], False) == "Tag"
