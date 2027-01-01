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
    assert len(hass.states.async_entity_ids("button")) == 5
    assert len(hass.states.async_entity_ids("sensor")) >= 5
    from homeassistant.helpers import entity_registry as er
    water = er.async_get(hass).async_get_entity_id("button", "riffwaechter", entry.entry_id + "_event_water")
    assert water is not None
    await hass.services.async_call("button", "press", {"entity_id": water}, blocking=True)
    await hass.async_block_till_done()
    assert len(entry.runtime_data.data["events"]) == 1
    major = er.async_get(hass).async_get_entity_id("button", "riffwaechter", entry.entry_id + "_event_major")
    assert major is not None
    assert hass.states.get(major).attributes["icon"] == "mdi:tools"
    await hass.services.async_call("button", "press", {"entity_id": major}, blocking=True)
    await hass.async_block_till_done()
    assert entry.runtime_data.data["events"][-1][1] == "major"
    assert entry.runtime_data.data["major_until"] - entry.runtime_data.data["major_at"] == 48 * 3600
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert len(entry.runtime_data.data["events"]) == 2
    assert entry.runtime_data.data["major_until"] > entry.runtime_data.data["major_at"]
    assert len(entry.runtime_data.data["hours"]) == 1
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.asyncio
async def test_short_preset(hass, installed_component):
    from custom_components.riffwaechter import phase_at
    history = [{"t": i * 60, "light": i >= 12} for i in range(16)]
    assert phase_at(history, False) == "Nacht"
    assert phase_at(history, None) == "unbekannt"
    assert phase_at([dict(r, light=True) for r in history], False) == "Tag"


@pytest.mark.asyncio
async def test_live_observation_without_kh(hass, installed_component, monkeypatch):
    from types import SimpleNamespace
    import custom_components.riffwaechter as reef

    entry = SimpleNamespace(entry_id="live", data={"kh": "sensor.kh", "ph": "sensor.ph",
        "co2": "sensor.co2", "sources": [], "time_attr": "last_measurement_utc",
        "hourly": True})
    monitor = reef.Monitor(hass, entry)
    hass.states.async_set("sensor.co2", "544")
    hass.states.async_set("sensor.ph", "8.0")
    start = int(datetime.now(timezone.utc).timestamp()) // 3600 * 3600
    monkeypatch.setattr(reef, "time", lambda: start)
    await monitor.tick()
    assert monitor.data["observations"][0]["co2"] == 544
    assert "hours" not in monitor.data
    monkeypatch.setattr(reef, "time", lambda: start + 44 * 60)
    stamp = datetime.fromtimestamp(start + 44 * 60, timezone.utc).isoformat()
    hass.states.async_set("sensor.kh", "7.5", {"last_measurement_utc": stamp})
    hass.states.async_set("sensor.ph", "8.1", {"last_measurement_utc": stamp})
    hass.states.async_set("sensor.co2", "1400")
    await monitor.tick()
    await monitor.tick()
    assert len(monitor.data["hours"]) == 1
    row = monitor.data["hours"][0]
    assert (row["t"], row["co2"], row["ph"]) == (start, 544, 8.1)
    await monitor.store.async_save(monitor.data)
    await monitor.buffer.async_save(monitor.history)
    restored = await reef.Monitor(hass, entry).store.async_load()
    assert restored["observations"] == monitor.data["observations"]


@pytest.mark.asyncio
async def test_reset_requires_confirmation(hass, installed_component, monkeypatch):
    from types import SimpleNamespace
    import custom_components.riffwaechter as reef

    entry = SimpleNamespace(entry_id="restart", data={"kh": "sensor.kh", "sources": [],
        "time_attr": "last_measurement_utc", "hourly": True})
    monitor = reef.Monitor(hass, entry)
    monitor.data = {"night": {"consuming_since": 1}, "hours": [{"t": 1}]}
    monitor.history = [{"t": 1}]
    monkeypatch.setattr(reef, "monotonic", lambda: 10)
    await monitor.reset()
    assert monitor.data["night"]["consuming_since"] == 1
    monkeypatch.setattr(reef, "monotonic", lambda: 41)
    await monitor.reset()
    assert monitor.data["hours"]
    await monitor.reset()
    assert monitor.history == []
    restored = await reef.Monitor(hass, entry).store.async_load()
    assert "night" not in restored and "hours" not in restored
    assert await monitor.buffer.async_load() == []
    assert entry.data["kh"] == "sensor.kh"
    hass.states.async_set("sensor.kh", "7.6", {"last_measurement_utc":
        datetime.now(timezone.utc).isoformat()})
    await monitor.tick()
    assert "hours" not in monitor.data
    await monitor.store.async_save(monitor.data)
    await monitor.buffer.async_save(monitor.history)


@pytest.mark.asyncio
async def test_full_options(hass, installed_component):
    """Edit a sensor and one pump, preserve the entry and the other pump."""
    assert await async_setup_component(hass, "homeassistant", {})
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    base = {"kh": "sensor.kh", "ph": "sensor.ph", "co2": "sensor.co2",
            "time_attr": "last_measurement_utc", "hourly": True, "volume": 80,
            "co2_ref": 750, "co2_high": 1150, "kh_drop": .35, "ph_drop": .1}
    def pump(name):
        return {"name": name, "entity": "sensor." + name, "key": "sensor." + name,
                "kind": "ml", "factor": 16, "daily": 0}
    entry = MockConfigEntry(domain="riffwaechter", unique_id=base["kh"],
        data={**base, "sources": [pump("first"), pump("second")]},
        options={"target": "sensor.target"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    monitor = entry.runtime_data
    monitor.data["night"] = {"consuming_since": 1}
    flow = hass.config_entries.options
    result = await flow.async_init(entry.entry_id)
    fields = {str(k): k for k in result["data_schema"].schema}
    assert "add" not in fields
    assert fields["ph"].description["suggested_value"] == "sensor.ph"
    assert fields["target"].description["suggested_value"] == "sensor.target"
    assert fields["co2_ref"].description["suggested_value"] == 750
    changed = {**base, "kh": "sensor.new_kh", "ph": "sensor.new_ph", "target": "sensor.target"}
    changed.pop("co2")
    result = await flow.async_configure(result["flow_id"], {**changed, "action": "0"})
    assert result["step_id"] == "source"
    assert entry.data["kh"] == "sensor.kh"
    src = pump("replacement")
    src.pop("key")
    result = await flow.async_configure(result["flow_id"], src)
    assert result["step_id"] == "init"
    result = await flow.async_configure(result["flow_id"], {**changed, "action": "save"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.unique_id == "sensor.new_kh"
    assert entry.data["sources"] == [pump("replacement"), pump("second")]
    assert "co2" not in entry.data
    assert entry.runtime_data is not monitor
    assert entry.runtime_data.cfg["ph"] == "sensor.new_ph"
    assert entry.runtime_data.data["night"]["consuming_since"] == 1
    assert entry.options["target"] == "sensor.target"
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.asyncio
async def test_same_sample_after_outage(hass, installed_component, monkeypatch):
    from types import SimpleNamespace
    import custom_components.riffwaechter as reef

    entry = SimpleNamespace(entry_id="outage", data={"kh": "sensor.kh", "sources": [],
        "time_attr": "last_measurement_utc", "hourly": True})
    monitor = reef.Monitor(hass, entry)
    start = int(datetime.now(timezone.utc).timestamp()) // 3600 * 3600
    monkeypatch.setattr(reef, "time", lambda: start)
    stamp = {"last_measurement_utc": datetime.fromtimestamp(start, timezone.utc).isoformat()}
    hass.states.async_set("sensor.kh", "7.6", stamp)
    await monitor.tick()
    original = dict(monitor.data)
    hass.states.async_set("sensor.kh", "unavailable")
    await monitor.tick()
    assert monitor.data["quality"] == "KH-Wert nicht verfügbar"
    hass.states.async_set("sensor.kh", "7.6", stamp)
    await monitor.tick()
    assert monitor.data == original
    assert len(monitor.data["hours"]) == 1
    monitor.data.update(quality="KH oder Zeitstempel fehlt bzw. veraltet", dashboard={})
    await monitor.tick()
    assert monitor.data == original
    hass.states.async_set("sensor.kh", "7.6")
    await monitor.tick()
    assert "Zeitattribut fehlt" in monitor.data["quality"]
    hass.states.async_set("sensor.kh", "7.6", stamp)
    monkeypatch.setattr(reef, "time", lambda: start + 7200)
    await monitor.tick()
    assert "zwei Stunden" in monitor.data["quality"]
    assert len(monitor.data["hours"]) == 1
    await monitor.store.async_save(monitor.data)
    await monitor.buffer.async_save(monitor.history)


@pytest.mark.asyncio
async def test_device_upgrade_and_isolation(hass, installed_component):
    """Existing entity IDs survive grouping. Separate tanks stay separate."""
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    assert await async_setup_component(hass, "homeassistant", {})
    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    device_ids = set()
    for tank in ("first", "second"):
        entry = MockConfigEntry(domain="riffwaechter", title="Riffwächter",
            unique_id="sensor." + tank, data={"kh": "sensor." + tank, "sources": [],
                "time_attr": "last_measurement_utc", "hourly": True})
        entry.add_to_hass(hass)
        legacy = {}
        for domain, suffix in (("sensor", "_quality"), ("button", "_event_water")):
            uid = entry.entry_id + suffix
            old = registry.async_get_or_create(domain, "riffwaechter", uid,
                config_entry=entry, suggested_object_id="custom_" + tank)
            assert old.device_id is None
            legacy[uid] = old.entity_id
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        [device] = dr.async_entries_for_config_entry(devices, entry.entry_id)
        assert ("riffwaechter", entry.entry_id) in device.identifiers
        assert device is not None and device.id not in device_ids
        device_ids.add(device.id)
        assert device.entry_type is None
        before = {}
        for attempt in range(2):
            entities = er.async_entries_for_config_entry(registry, entry.entry_id)
            assert len(entities) == 26
            assert {e.device_id for e in entities} == {device.id}
            current = {e.unique_id: e.entity_id for e in entities}
            assert legacy.items() <= current.items()
            if attempt:
                assert current == before
                break
            before = current
            hass.config_entries.async_update_entry(entry, data={**entry.data, "kh": "sensor.new_" + tank},
                                                   unique_id="sensor.new_" + tank)
            assert await hass.config_entries.async_reload(entry.entry_id)
            await hass.async_block_till_done()
        assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.asyncio
async def test_aquawiz_pair(hass, installed_component):
    from homeassistant.helpers import entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from custom_components.riffwaechter.aquawiz import paired_delta

    reg = er.async_get(hass)
    entry = MockConfigEntry(domain="aquawiz")
    entry.add_to_hass(hass)
    stamp = {"last_measurement_utc": "2026-12-31T17:32:13+00:00"}

    def publish(key, value, attrs, tank="tank"):
        entity = reg.async_get_or_create("sensor", "aquawiz", tank + "_" + key,
            config_entry=entry, suggested_object_id="renamed_" + tank + key)
        hass.states.async_set(entity.entity_id, value, attrs)
        return hass.states.get(entity.entity_id)

    kh = publish("alkalinity", "7.8", stamp)
    publish("ph", "7.986", stamp)
    publish("ph_o", "8.288", stamp, "other")
    assert "aw_delta" not in paired_delta(hass, kh)
    publish("ph_o", "8.288", {"last_measurement_utc": "2026-12-31T16:32:13+00:00"})
    assert "aw_delta" not in paired_delta(hass, kh)
    publish("ph_o", "8.288", stamp)
    assert paired_delta(hass, kh)["aw_delta"] == -.302
    publish("delta_ph", "-0.400", {**stamp, "ph": 7.9, "ph_o": 8.3})
    assert paired_delta(hass, kh)["aw_delta"] == -.4


@pytest.mark.asyncio
async def test_numeric_history(hass, installed_component):
    """Check all sensors with and without data, including unitless pH deltas."""
    from homeassistant.helpers import entity_registry as er
    from homeassistant.helpers.dispatcher import async_dispatcher_send
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    assert await async_setup_component(hass, "homeassistant", {})
    entry = MockConfigEntry(domain="riffwaechter", title="Riffwächter",
        data={"kh": "sensor.kh", "sources": [], "time_attr": "last_measurement_utc",
              "hourly": True})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    sensors = {r.unique_id.removeprefix(entry.entry_id + "_"): r.entity_id
               for r in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
               if r.domain == "sensor"}
    numeric = {"aw_delta": -.302, "ph_delta": -.051, "observations": 2,
               "coverage": 24, "consumption": .6, "expected": .75, "difference": -20,
               "night_change": -.2, "night_dose": 0, "night_use": .2,
               "night_reference": -.23, "night_observed": -.21,
               "night_morning": 7.6, "night_need": 0}
    assert set(sensors) - set(numeric) == {
        "bio", "quality", "lime", "pattern", "reason", "night_pattern", "night_compensation"}
    for key, entity_id in sensors.items():
        state = hass.states.get(entity_id)
        attrs = state.attributes
        assert ("state_class" in attrs or "unit_of_measurement" in attrs) == (key in numeric)
        if key in ("aw_delta", "ph_delta", "observations"):
            assert attrs["state_class"] == "measurement"
        if key in ("aw_delta", "ph_delta"):
            assert "unit_of_measurement" not in attrs
        if key == "observations":
            assert attrs["unit_of_measurement"] == "h"
        elif key in numeric:
            assert state.state == "unknown"
    monitor = entry.runtime_data
    original = monitor.data
    monitor.data = dict(hours=[{"aw_delta": -.302}], observations=[{}, {}],
        dashboard=dict(coverage=24, consumption=.6, expected=.75, difference=-20, ph_delta=-.051),
        night=dict(complete=True, nights=[dict(change=-.2, dose=0, net=-.2)],
                   reference=-.23, observed=-.21, forecast=dict(morning=7.6, need=0)))
    async_dispatcher_send(hass, monitor.signal)
    await hass.async_block_till_done()
    for key, value in numeric.items():
        assert float(hass.states.get(sensors[key]).state) == pytest.approx(value), key
    monitor.data = original
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.asyncio
async def test_quality_categories(hass, installed_component):
    from homeassistant.helpers import entity_registry as er
    from homeassistant.helpers.dispatcher import async_dispatcher_send
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from time import time

    assert await async_setup_component(hass, "homeassistant", {})
    for entity, state in (("sensor.ph", "8"), ("sensor.co2", "450"), ("light.tank", "on")):
        hass.states.async_set(entity, state)
    entry = MockConfigEntry(domain="riffwaechter", title="Riffwächter",
        data={"kh": "sensor.kh", "ph": "sensor.ph", "co2": "sensor.co2", "light": "light.tank",
              "sources": [], "time_attr": "last_measurement_utc", "hourly": True},
        options={"no_dosing": True})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    entity_id = next(e.entity_id for e in er.async_entries_for_config_entry(
        er.async_get(hass), entry.entry_id) if e.unique_id == entry.entry_id + "_quality")
    state = hass.states.get(entity_id)
    assert state.attributes["status"] == "Einrichtung prüfen"
    assert "sensor.kh" in state.state
    monitor = entry.runtime_data
    original = monitor.data
    monitor.data = {"hours": [{"t": int(time()), "phase": "Tag", "flags": []}]}
    async_dispatcher_send(hass, monitor.signal)
    await hass.async_block_till_done()
    state = hass.states.get(entity_id)
    assert state.state.startswith("Lernphase")
    assert "KH Tag 0/6" in state.attributes["lernfortschritt"]
    assert state.attributes["kh_entitaet"] == "sensor.kh"
    assert state.attributes["einrichtung_pruefen"] == []
    monitor.data = original
    assert await hass.config_entries.async_unload(entry.entry_id)
