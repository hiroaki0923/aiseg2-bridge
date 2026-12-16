"""Tests for diagnostics."""

from __future__ import annotations

import json

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.aiseg2_bridge.diagnostics import async_get_config_entry_diagnostics

from .conftest import HOST, FakeAiSeg2


async def test_diagnostics(hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry) -> None:
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    diagnostics = await async_get_config_entry_diagnostics(hass, config_entry)

    assert diagnostics["entry"]["data"] == {
        "host": "**REDACTED**",
        "username": "**REDACTED**",
        "password": "**REDACTED**",
    }
    assert diagnostics["entry"]["version"] == 2
    assert diagnostics["circuit_ids"] == ["8", "9"]
    assert diagnostics["energy"]["last_update_success"] is True
    assert diagnostics["energy"]["update_interval_seconds"] == 300
    assert diagnostics["energy"]["data"]["totals"]["buy_kwh"] == 7.25
    assert diagnostics["energy"]["data"]["circuits"] == {"8": 1.5, "9": 0.25}
    assert diagnostics["power"]["update_interval_seconds"] == 60
    assert diagnostics["power"]["data"] == {"flow": {"use_kw": 1.2, "gen_kw": 0.5}, "circuits": {"8": 120.0, "9": 0.0}}
    # 報告に貼られても家の情報が出ない
    text = json.dumps(diagnostics, ensure_ascii=False)
    for secret in (HOST, "secret", "回路A", "回路B"):
        assert secret not in text


async def test_diagnostics_hides_host_in_error(
    hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    for coordinator in (config_entry.runtime_data.energy, config_entry.runtime_data.power):
        coordinator.last_exception = OSError(f"Connect call failed ('{HOST}', 80)")

    diagnostics = await async_get_config_entry_diagnostics(hass, config_entry)

    assert HOST not in diagnostics["energy"]["last_exception"]
    assert HOST not in diagnostics["power"]["last_exception"]
