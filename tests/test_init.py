"""Tests for setup, migration, options and updates."""

from __future__ import annotations

from datetime import timedelta

import httpx
import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import InvalidData
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import async_get_integration
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.aiseg2_bridge.const import CONF_POWER_SCAN_INTERVAL, CONF_SCAN_INTERVAL, DOMAIN

from .conftest import ENTRY_DATA, HOST, FakeAiSeg2

EXPECTED_ENTITIES = {
    "sensor.aiseg2_bridge_total_use": "12.345",
    "sensor.aiseg2_bridge_buy": "7.25",
    "sensor.aiseg2_bridge_sell": "3.5",
    "sensor.aiseg2_bridge_gen": "12.0",
    "sensor.aiseg2_bridge_c8": "1.5",
    "sensor.aiseg2_bridge_c9": "0.25",
}
POWER_ENTITIES = {
    "sensor.aiseg2_bridge_use_kw",
    "sensor.aiseg2_bridge_gen_kw",
    "sensor.aiseg2_bridge_c8_power",
    "sensor.aiseg2_bridge_c9_power",
}


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _poll(hass: HomeAssistant, freezer: FrozenDateTimeFactory, entry: MockConfigEntry) -> None:
    freezer.tick(entry.runtime_data.energy.update_interval)
    async_fire_time_changed(hass)
    # 定期更新はバックグラウンドタスクで走り、リトライの間に一度手放すので、それも待つ
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_setup_creates_sensors(hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry) -> None:
    await _setup(hass, config_entry)

    assert config_entry.state is ConfigEntryState.LOADED
    for entity_id, value in EXPECTED_ENTITIES.items():
        state = hass.states.get(entity_id)
        assert state is not None, entity_id
        assert state.state == value
        assert state.attributes["state_class"] == "total"
        assert state.attributes["device_class"] == "energy"
        assert state.attributes["unit_of_measurement"] == "kWh"
        assert "last_reset" in state.attributes
    assert hass.states.get("sensor.aiseg2_bridge_c8").attributes["friendly_name"] == f"AiSEG2 ({HOST}) 回路A"
    assert (
        hass.states.get("sensor.aiseg2_bridge_buy").attributes["friendly_name"]
        == f"AiSEG2 ({HOST}) Purchased Energy Today"
    )


async def test_sensor_names_in_japanese(hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry) -> None:
    hass.config.language = "ja"

    await _setup(hass, config_entry)

    names = {
        entity_id: hass.states.get(entity_id).attributes["friendly_name"].removeprefix(f"AiSEG2 ({HOST}) ")
        for entity_id in (
            "sensor.aiseg2_bridge_total_use",
            "sensor.aiseg2_bridge_buy",
            "sensor.aiseg2_bridge_sell",
            "sensor.aiseg2_bridge_gen",
        )
    }
    assert names == {
        "sensor.aiseg2_bridge_total_use": "本日の使用電力量",
        "sensor.aiseg2_bridge_buy": "本日の購入電力量",
        "sensor.aiseg2_bridge_sell": "本日の売電量",
        "sensor.aiseg2_bridge_gen": "本日の発電量",
    }


async def test_brand_icon(hass: HomeAssistant) -> None:
    """Home Assistant shows the icon of a custom integration from its brand directory."""
    integration = await async_get_integration(hass, DOMAIN)

    assert integration.has_branding
    assert (integration.file_path / "brand" / "icon.png").is_file()


async def test_setup_retries_when_unreachable(
    hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry
) -> None:
    aiseg2.fail["/page/setting/installation/734"] = httpx.ConnectError("refused")
    config_entry.add_to_hass(hass)

    await hass.config_entries.async_setup(config_entry.entry_id)

    assert config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_setup_without_circuit_list(
    hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Firmware whose installation page has no circuit list still gets the totals, as before."""
    monkeypatch.setattr("tests.conftest.catalog_page", lambda circuits: "<html><head></head></html>")

    await _setup(hass, config_entry)

    assert config_entry.state is ConfigEntryState.LOADED
    assert hass.states.get("sensor.aiseg2_bridge_buy").state == "7.25"
    assert hass.states.get("sensor.aiseg2_bridge_c8") is None


async def test_migration_keeps_entity_ids(hass: HomeAssistant, aiseg2: FakeAiSeg2) -> None:
    """Version 1 used the host in unique IDs. Migration must keep entity IDs, so history is not lost."""
    entry = MockConfigEntry(domain=DOMAIN, title=f"AiSEG2 ({HOST})", data=ENTRY_DATA, version=1, entry_id="01OLD")
    entry.add_to_hass(hass)
    device_registry = dr.async_get(hass)
    device = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, f"{DOMAIN}-{HOST}")}, name=f"AiSEG2 ({HOST})"
    )
    entity_registry = er.async_get(hass)
    for key, object_id in [("buy_kwh", "aiseg2_bridge_buy"), ("c8", "aiseg2_bridge_c8")]:
        entity_registry.async_get_or_create(
            "sensor",
            DOMAIN,
            f"{DOMAIN}-{HOST}-{key}",
            suggested_object_id=object_id,
            config_entry=entry,
            device_id=device.id,
        )

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.version == 2
    assert entity_registry.async_get_entity_id("sensor", DOMAIN, "01OLD-buy_kwh") == "sensor.aiseg2_bridge_buy"
    assert entity_registry.async_get_entity_id("sensor", DOMAIN, "01OLD-c8") == "sensor.aiseg2_bridge_c8"
    entity_ids = {e.entity_id for e in er.async_entries_for_config_entry(entity_registry, entry.entry_id)}
    assert entity_ids == set(EXPECTED_ENTITIES) | POWER_ENTITIES  # "_2" 付きの重複ができていない
    assert hass.states.get("sensor.aiseg2_bridge_buy").state == "7.25"
    migrated = device_registry.async_get(device.id)
    assert migrated.identifiers == {(DOMAIN, entry.entry_id)}
    assert len(dr.async_entries_for_config_entry(device_registry, entry.entry_id)) == 1


async def test_migration_from_fork_ids(hass: HomeAssistant, aiseg2: FakeAiSeg2) -> None:
    """Forks add keys with "-" and devices of their own. Migration must keep them distinct and leave them alone."""
    entry = MockConfigEntry(domain=DOMAIN, title=f"AiSEG2 ({HOST})", data=ENTRY_DATA, version=1, entry_id="01OLD")
    entry.add_to_hass(hass)
    device_registry = dr.async_get(hass)
    main_device = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, f"{DOMAIN}-{HOST}")}
    )
    # 部屋の温度センサーなどを別のデバイスとして作るフォーク版の形
    sensor_device = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, f"{DOMAIN}-sensor-node1")},
        via_device_id=main_device.id,
    )
    entity_registry = er.async_get(hass)
    old_keys = [
        "buy_kwh",
        "c8",
        "c8-power",  # 回路ごとの電力 (フォーク版)
        "c9-power",
        "node1-temperature",  # 部屋の温度 (フォーク版)
        "node2-temperature",
        "gen_kw",  # 瞬時電力 (閉じた PR #3)
    ]
    for key in old_keys:
        entity_registry.async_get_or_create(
            "sensor", DOMAIN, f"{DOMAIN}-{HOST}-{key}", config_entry=entry, suggested_object_id=f"old_{key}"
        )

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.version == 2
    for key in old_keys:
        assert entity_registry.async_get_entity_id("sensor", DOMAIN, f"01OLD-{key}") is not None, key
    assert device_registry.async_get(main_device.id).identifiers == {(DOMAIN, "01OLD")}
    assert device_registry.async_get(sensor_device.id).identifiers == {(DOMAIN, f"{DOMAIN}-sensor-node1")}
    assert device_registry.async_get(sensor_device.id).via_device_id == main_device.id


async def test_options_change_reloads(hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry) -> None:
    """Saving options used to unload the sensors and fail to set them up again."""
    await _setup(hass, config_entry)

    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    assert result["step_id"] == "init"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_SCAN_INTERVAL: 60, CONF_POWER_SCAN_INTERVAL: 15}
    )
    await hass.async_block_till_done()

    assert result["type"] == "create_entry"
    assert config_entry.options == {CONF_SCAN_INTERVAL: 60, CONF_POWER_SCAN_INTERVAL: 15}
    assert config_entry.state is ConfigEntryState.LOADED
    assert config_entry.runtime_data.energy.update_interval == timedelta(seconds=60)
    assert config_entry.runtime_data.power.update_interval == timedelta(seconds=15)
    assert hass.states.get("sensor.aiseg2_bridge_buy").state == "7.25"


async def test_options_reject_out_of_range(
    hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry
) -> None:
    await _setup(hass, config_entry)
    result = await hass.config_entries.options.async_init(config_entry.entry_id)

    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(result["flow_id"], {CONF_SCAN_INTERVAL: 5})
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_SCAN_INTERVAL: 300, CONF_POWER_SCAN_INTERVAL: 5}
        )


async def test_options_keep_power_interval_default_for_old_entries(
    hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry
) -> None:
    """Entries saved before the power interval existed have only scan_interval; the form fills in the default."""
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(config_entry, options={CONF_SCAN_INTERVAL: 300})
    await _setup(hass, config_entry)

    assert config_entry.runtime_data.power.update_interval == timedelta(seconds=60)
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {CONF_SCAN_INTERVAL: 300})

    assert config_entry.options == {CONF_SCAN_INTERVAL: 300, CONF_POWER_SCAN_INTERVAL: 60}


async def test_missing_total_makes_sensors_unavailable(
    hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """A page without the value must not be recorded as 0 kWh."""
    await _setup(hass, config_entry)
    aiseg2.totals["buy_kwh"] = None

    await _poll(hass, freezer, config_entry)

    assert hass.states.get("sensor.aiseg2_bridge_buy").state == STATE_UNAVAILABLE

    aiseg2.totals["buy_kwh"] = "7.5"
    await _poll(hass, freezer, config_entry)

    assert hass.states.get("sensor.aiseg2_bridge_buy").state == "7.5"


async def test_failed_circuit_is_unknown_not_zero(
    hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, config_entry)
    aiseg2.circuit_kwh["8"] = None

    await _poll(hass, freezer, config_entry)

    assert hass.states.get("sensor.aiseg2_bridge_c8").state == STATE_UNKNOWN
    assert hass.states.get("sensor.aiseg2_bridge_c9").state == "0.25"
    assert hass.states.get("sensor.aiseg2_bridge_buy").state == "7.25"


def _graph_pages(aiseg2: FakeAiSeg2) -> list[str]:
    """The energy pages read, without their queries."""
    return sorted(path.split("?", 1)[0] for path in aiseg2.requests if path.startswith("/page/graph/"))


async def test_circuits_are_read_from_the_list_pages(
    hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """The list pages hold 10 circuits each, so no circuit needs a page of its own."""
    await _setup(hass, config_entry)
    aiseg2.circuit_kwh = {"8": "1.75", "9": "0.5"}
    aiseg2.requests.clear()

    await _poll(hass, freezer, config_entry)

    assert hass.states.get("sensor.aiseg2_bridge_c8").state == "1.75"
    assert hass.states.get("sensor.aiseg2_bridge_c9").state == "0.5"
    assert _graph_pages(aiseg2) == [
        "/page/graph/51111",
        "/page/graph/52111",
        "/page/graph/53111",
        "/page/graph/54111",
        "/page/graph/583",
    ]


async def test_circuit_missing_from_the_list_is_read_alone(
    hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, config_entry)
    aiseg2.listed_kwh = {"8": " 1.5kWh"}
    aiseg2.circuit_kwh["9"] = "0.75"
    aiseg2.requests.clear()

    await _poll(hass, freezer, config_entry)

    assert hass.states.get("sensor.aiseg2_bridge_c9").state == "0.75"
    assert _graph_pages(aiseg2).count("/page/graph/584") == 1


async def test_lower_value_on_the_same_day_is_checked(
    hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """A drop within the day would show up in the statistics, so the circuit's own page decides."""
    freezer.move_to("2026-01-10 03:00:00+00:00")  # 日本時間の 12:00
    await _setup(hass, config_entry)
    aiseg2.listed_kwh = {"8": "", "9": " 0.25kWh"}
    aiseg2.circuit_kwh["8"] = "1.6"
    aiseg2.requests.clear()

    await _poll(hass, freezer, config_entry)

    assert hass.states.get("sensor.aiseg2_bridge_c8").state == "1.6"
    assert _graph_pages(aiseg2).count("/page/graph/584") == 1


async def test_new_day_starts_from_zero(
    hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """After midnight JST the values start again from 0, and the list pages are asked for the new day."""
    freezer.move_to("2026-01-10 14:57:00+00:00")  # 日本時間の 23:57
    await _setup(hass, config_entry)
    aiseg2.listed_kwh = {"8": "", "9": ""}
    aiseg2.requests.clear()

    await _poll(hass, freezer, config_entry)

    assert hass.states.get("sensor.aiseg2_bridge_c8").state == "0.0"
    assert "/page/graph/584" not in _graph_pages(aiseg2)
    assert aiseg2.listed_days[-1] == "2026/01/11"


async def test_list_page_failure_reads_each_circuit(
    hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """An AiSEG2 without the list pages, or one that fails on them, still gets every circuit."""
    await _setup(hass, config_entry)
    aiseg2.fail["/page/graph/583"] = 500
    aiseg2.circuit_kwh = {"8": "2.0", "9": "1.0"}

    await _poll(hass, freezer, config_entry)

    assert hass.states.get("sensor.aiseg2_bridge_c8").state == "2.0"
    assert hass.states.get("sensor.aiseg2_bridge_c9").state == "1.0"


async def test_transient_error_is_retried(
    hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, config_entry)
    calls = 0
    original = aiseg2.handle

    def flaky(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        if request.url.path == "/page/graph/53111":
            calls += 1
            if calls == 1:
                raise httpx.ReadTimeout("slow")
        return original(request)

    aiseg2.handle = flaky  # type: ignore[method-assign]
    aiseg2.totals["buy_kwh"] = "8.0"

    await _poll(hass, freezer, config_entry)

    assert hass.states.get("sensor.aiseg2_bridge_buy").state == "8.0"


async def test_password_change_starts_reauth(
    hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, config_entry)
    aiseg2.password = "changed"

    await _poll(hass, freezer, config_entry)

    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [flow["context"]["source"] for flow in flows] == [SOURCE_REAUTH]


async def test_unload(hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry) -> None:
    await _setup(hass, config_entry)

    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.NOT_LOADED
    assert hass.states.get("sensor.aiseg2_bridge_buy").state == STATE_UNAVAILABLE
