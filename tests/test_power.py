"""Tests for the power now: the whole house and each circuit (issue #2)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from .conftest import CIRCUIT_POWER_MORE_PAGE, HOST, POWER_FLOW_PATH, FakeAiSeg2

POWER_INTERVAL = timedelta(seconds=30)


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _poll_power(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.tick(POWER_INTERVAL)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


def _state(hass: HomeAssistant, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    assert state is not None, entity_id
    return state.state


async def test_power_sensors(hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry) -> None:
    await _setup(hass, config_entry)

    expected = {
        "sensor.aiseg2_bridge_use_kw": ("1.2", "kW", "Power Usage Now"),
        "sensor.aiseg2_bridge_gen_kw": ("0.5", "kW", "Power Generation Now"),
        "sensor.aiseg2_bridge_c8_power": ("120.0", "W", "回路A Power Now"),
        # 値が空の回路は使っていない回路で、0 W
        "sensor.aiseg2_bridge_c9_power": ("0.0", "W", "回路B Power Now"),
    }
    for entity_id, (value, unit, name) in expected.items():
        state = hass.states.get(entity_id)
        assert state is not None, entity_id
        assert state.state == value, entity_id
        assert state.attributes["unit_of_measurement"] == unit
        assert state.attributes["device_class"] == "power"
        assert state.attributes["state_class"] == "measurement"
        assert state.attributes["friendly_name"] == f"AiSEG2 ({HOST}) {name}"
        # 1日の積算値ではないので last_reset は付けない (付けると Home Assistant が状態を書けない)
        assert "last_reset" not in state.attributes


async def test_power_sensor_names_in_japanese(
    hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry
) -> None:
    hass.config.language = "ja"

    await _setup(hass, config_entry)

    names = {
        entity_id: hass.states.get(entity_id).attributes["friendly_name"].removeprefix(f"AiSEG2 ({HOST}) ")
        for entity_id in ("sensor.aiseg2_bridge_use_kw", "sensor.aiseg2_bridge_gen_kw", "sensor.aiseg2_bridge_c8_power")
    }
    assert names == {
        "sensor.aiseg2_bridge_use_kw": "現在の使用電力",
        "sensor.aiseg2_bridge_gen_kw": "現在の発電電力",
        "sensor.aiseg2_bridge_c8_power": "回路A 現在の電力",
    }


async def test_power_updates_more_often_than_energy(
    hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, config_entry)
    aiseg2.power_flow["u_capacity"] = "1.5"
    aiseg2.circuit_power = [("回路A", "1.2kW"), ("回路B", " 30W")]
    aiseg2.requests.clear()

    await _poll_power(hass, freezer)

    assert _state(hass, "sensor.aiseg2_bridge_use_kw") == "1.5"
    assert _state(hass, "sensor.aiseg2_bridge_c8_power") == "1200.0"
    assert _state(hass, "sensor.aiseg2_bridge_c9_power") == "30.0"
    # 電力量のページは 5 分ごとのまま
    assert not [path for path in aiseg2.requests if path.startswith("/page/graph/")]


async def test_power_follows_the_further_pages(
    hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry
) -> None:
    """AiSEG2 shows 10 circuits per page, sorted by usage, with links to the other pages."""
    aiseg2.circuits = {"8": "回路A", "9": "回路B", "10": "回路C"}
    aiseg2.circuit_kwh["10"] = "0.5"
    aiseg2.circuit_power = [("回路C", " 300W"), ("回路A", " 120W"), ("回路B", "")]
    aiseg2.power_page_size = 1

    await _setup(hass, config_entry)

    assert _state(hass, "sensor.aiseg2_bridge_c10_power") == "300.0"
    assert _state(hass, "sensor.aiseg2_bridge_c8_power") == "120.0"
    assert _state(hass, "sensor.aiseg2_bridge_c9_power") == "0.0"
    assert f"{CIRCUIT_POWER_MORE_PAGE}?id=2" in aiseg2.requests
    assert f"{CIRCUIT_POWER_MORE_PAGE}?id=3" in aiseg2.requests


async def test_circuits_with_the_same_name(
    hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """The power pages have no circuit IDs. Same-named circuits get a value only when they all show the same."""
    aiseg2.circuits = {"8": "予備", "9": "予備", "10": "回路C"}
    aiseg2.circuit_kwh = {"8": "0", "9": "0", "10": "0.5"}
    aiseg2.circuit_power = [("回路C", " 300W"), ("予備", ""), ("予備", "")]

    await _setup(hass, config_entry)

    assert _state(hass, "sensor.aiseg2_bridge_c8_power") == "0.0"
    assert _state(hass, "sensor.aiseg2_bridge_c9_power") == "0.0"

    aiseg2.circuit_power = [("回路C", " 300W"), ("予備", " 15W"), ("予備", "")]
    await _poll_power(hass, freezer)

    assert _state(hass, "sensor.aiseg2_bridge_c8_power") == STATE_UNKNOWN
    assert _state(hass, "sensor.aiseg2_bridge_c9_power") == STATE_UNKNOWN
    assert _state(hass, "sensor.aiseg2_bridge_c10_power") == "300.0"


async def test_missing_values_are_unknown(
    hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry
) -> None:
    """No generation shown ("-"), a circuit missing from the pages, or text that is not a value: unknown, not 0."""
    aiseg2.power_flow["g_capacity"] = "-"
    aiseg2.circuit_power = [("回路A", "---")]

    await _setup(hass, config_entry)

    assert _state(hass, "sensor.aiseg2_bridge_use_kw") == "1.2"
    assert _state(hass, "sensor.aiseg2_bridge_gen_kw") == STATE_UNKNOWN
    assert _state(hass, "sensor.aiseg2_bridge_c8_power") == STATE_UNKNOWN
    assert _state(hass, "sensor.aiseg2_bridge_c9_power") == STATE_UNKNOWN


@pytest.mark.parametrize("failure", [500, 302])
async def test_power_failure_keeps_energy_sensors(
    hass: HomeAssistant,
    aiseg2: FakeAiSeg2,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    failure: int,
) -> None:
    """Firmware without the power pages, or a failure there, must not stop setup or the energy sensors."""
    aiseg2.fail[POWER_FLOW_PATH] = failure

    await _setup(hass, config_entry)

    assert config_entry.state is ConfigEntryState.LOADED
    assert _state(hass, "sensor.aiseg2_bridge_buy") == "7.25"
    assert _state(hass, "sensor.aiseg2_bridge_c8") == "1.5"
    assert _state(hass, "sensor.aiseg2_bridge_use_kw") == STATE_UNAVAILABLE
    assert _state(hass, "sensor.aiseg2_bridge_c8_power") == STATE_UNAVAILABLE

    del aiseg2.fail[POWER_FLOW_PATH]
    await _poll_power(hass, freezer)

    assert _state(hass, "sensor.aiseg2_bridge_use_kw") == "1.2"
    assert _state(hass, "sensor.aiseg2_bridge_c8_power") == "120.0"


async def test_power_without_circuit_list(
    hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without a circuit list there is nothing to match, so the circuit power pages are not read."""
    monkeypatch.setattr("tests.conftest.catalog_page", lambda circuits: "<html><head></head></html>")

    await _setup(hass, config_entry)

    assert _state(hass, "sensor.aiseg2_bridge_use_kw") == "1.2"
    assert hass.states.get("sensor.aiseg2_bridge_c8_power") is None
    assert not [path for path in aiseg2.requests if path.startswith("/page/electricflow/")]


async def test_busy_aiseg2_makes_power_unavailable(
    hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry
) -> None:
    """When another screen holds AiSEG2, it answers with a redirect target instead of the values."""
    aiseg2.power_flow = {"conflict": "1", "redirectURL": "/page/top"}

    await _setup(hass, config_entry)

    assert _state(hass, "sensor.aiseg2_bridge_use_kw") == STATE_UNAVAILABLE
    assert _state(hass, "sensor.aiseg2_bridge_buy") == "7.25"
