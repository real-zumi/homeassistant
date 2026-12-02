from datetime import timedelta
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.zabbix_sender.const import DOMAIN


import asyncio
async def _wait(hass):
    for _ in range(20):
        await hass.async_block_till_done()
        await asyncio.sleep(0.02)


async def _setup(hass, fake):
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert r["type"] is FlowResultType.FORM and r["step_id"] == "user"
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {
        "host": "127.0.0.1", "port": fake.port, "zabbix_host": "homeassistant", "interval": 30})
    assert r["step_id"] == "entities", r
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {
        "domains": ["sensor", "binary_sensor"], "include_entities": ["switch.pumpe"],
        "exclude_entities": ["sensor.geheim"]})
    assert r["type"] is FlowResultType.CREATE_ENTRY, r
    await hass.async_block_till_done()
    return r["result"]


async def test_cannot_connect(hass):
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {
        "host": "127.0.0.1", "port": 1, "zabbix_host": "x", "interval": 30})
    assert r["errors"] == {"base": "cannot_connect"}


async def test_send_cycle(hass, fake_zabbix):
    hass.states.async_set("sensor.temperatur_wohnzimmer", "21.5",
                          {"unit_of_measurement": "°C", "friendly_name": "Temperatur Wohnzimmer"})
    hass.states.async_set("sensor.geheim", "1")
    hass.states.async_set("sensor.kaputt", "unavailable")
    hass.states.async_set("binary_sensor.fenster", "on")
    hass.states.async_set("switch.pumpe", "off")
    hass.states.async_set("switch.andere", "on")
    hass.states.async_set("sensor.text", "Sonnig")
    entry = await _setup(hass, fake_zabbix)
    assert entry.state is config_entries.ConfigEntryState.LOADED

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
    await _wait(hass)
    assert len(fake_zabbix.requests) == 2
    assert [d["key"] for d in fake_zabbix.requests[0]["data"]] == ["homeassistant.discovery"]
    data = {d["key"]: d for r in fake_zabbix.requests for d in r["data"]}
    print(fake_zabbix.requests[0])
    assert data["homeassistant[sensor.temperatur_wohnzimmer]"]["value"] == "21.5"
    assert data["homeassistant[sensor.temperatur_wohnzimmer]"]["host"] == "homeassistant"
    assert data["homeassistant[binary_sensor.fenster]"]["value"] == "1"
    assert data["homeassistant[switch.pumpe]"]["value"] == "0"
    assert data["homeassistant[sensor.text]"]["value"] == "Sonnig"
    assert "homeassistant[sensor.geheim]" not in data
    assert "homeassistant[sensor.kaputt]" not in data
    assert "homeassistant[switch.andere]" not in data
    import json
    lld = json.loads(data["homeassistant.discovery"]["value"])
    row = next(r for r in lld if r["{#ENTITY_ID}"] == "sensor.temperatur_wohnzimmer")
    assert row == {"{#ENTITY_ID}": "sensor.temperatur_wohnzimmer", "{#DOMAIN}": "sensor",
                   "{#NAME}": "Temperatur Wohnzimmer", "{#UNIT}": "°C", "{#TYPE}": "numeric"}

    # second cycle: no discovery (unchanged)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=62))
    await _wait(hass)
    assert len(fake_zabbix.requests) == 3
    assert all(d["key"] != "homeassistant.discovery" for d in fake_zabbix.requests[2]["data"])

    # service
    await hass.services.async_call(DOMAIN, "send_now", blocking=True)
    assert len(fake_zabbix.requests) == 4

    st = [s for s in hass.states.async_all("sensor") if s.entity_id.startswith("sensor.zabbix")]
    print([(s.entity_id, s.state) for s in st])
    assert any(s.state == "4" for s in st)


async def test_options_flow(hass, fake_zabbix):
    entry = await _setup(hass, fake_zabbix)
    r = await hass.config_entries.options.async_init(entry.entry_id)
    assert r["step_id"] == "init"
    r = await hass.config_entries.options.async_configure(r["flow_id"], {
        "host": "127.0.0.1", "port": fake_zabbix.port, "zabbix_host": "ha2", "interval": 120})
    assert r["step_id"] == "entities"
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"domains": ["light"], "key_prefix": "ha"})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    m = entry.runtime_data
    assert m.interval == 120 and m.zabbix_host == "ha2" and m.domains == {"light"} and m.item_key("light.x") == "ha[light.x]"


async def test_discovery_retried_when_rejected(hass, fake_zabbix):
    hass.states.async_set("sensor.a", "1")
    fake_zabbix.known_keys = set()  # Zabbix rejects everything
    entry = await _setup(hass, fake_zabbix)
    m = entry.runtime_data
    for _ in range(2):
        await m.async_send_now()
    keys = [[d["key"] for d in r["data"]] for r in fake_zabbix.requests]
    assert keys.count(["homeassistant.discovery"]) == 2
    assert m.discovery_accepted is False
    fake_zabbix.known_keys = None  # now accepted
    await m.async_send_now()
    await m.async_send_now()
    keys = [[d["key"] for d in r["data"]] for r in fake_zabbix.requests]
    assert keys.count(["homeassistant.discovery"]) == 3
    assert m.discovery_accepted is True and m.processed == 1


async def test_filters(hass, fake_zabbix):
    from homeassistant.helpers import entity_registry as er, label_registry as lr
    from homeassistant.const import EntityCategory
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    reg = er.async_get(hass)
    other = MockConfigEntry(domain="test"); other.add_to_hass(hass)
    lbl = lr.async_get(hass).async_create("Zabbix")
    def mk(uid, **kw):
        e = reg.async_get_or_create("sensor", "test", uid, config_entry=other, **kw)
        return e.entity_id
    temp = mk("temp"); reg.async_update_entity(temp, labels={lbl.label_id})
    batt = mk("batt", entity_category=EntityCategory.DIAGNOSTIC); reg.async_update_entity(batt, labels={lbl.label_id})
    hidden = mk("hid", hidden_by=er.RegistryEntryHider.USER)
    nolabel = mk("nolabel")
    for eid in (temp, batt, hidden, nolabel):
        hass.states.async_set(eid, "5", {"state_class": "measurement"})
    hass.states.async_set("sensor.nosc", "7")
    entry = await _setup(hass, fake_zabbix)
    m = entry.runtime_data

    items, _ = m.collect()
    sent = {i.key for i in items}
    assert f"homeassistant[{temp}]" in sent and f"homeassistant[{nolabel}]" in sent
    assert f"homeassistant[{batt}]" not in sent and f"homeassistant[{hidden}]" not in sent
    assert "homeassistant[sensor.nosc]" in sent

    m.only_state_class = True
    assert "homeassistant[sensor.nosc]" not in {i.key for i in m.collect()[0]}

    m.labels = {lbl.label_id}
    assert {i.key for i in m.collect()[0]} == {f"homeassistant[{temp}]"}

    m.labels = set(); m.only_state_class = False; m.only_changed = True
    first = len(m.collect()[0]); assert first > 0
    assert len(m.collect()[0]) == 0
    hass.states.async_set(temp, "6", {"state_class": "measurement"})
    assert {i.key for i in m.collect()[0]} == {f"homeassistant[{temp}]"}

