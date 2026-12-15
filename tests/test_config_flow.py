"""Tests for the config, reconfigure and reauth flows."""

from __future__ import annotations

import httpx
import pytest
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.aiseg2_bridge.const import DOMAIN

from .conftest import ENTRY_DATA, HOST, NEW_HOST, FakeAiSeg2


async def test_user_flow(hass: HomeAssistant, aiseg2: FakeAiSeg2) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.flow.async_configure(result["flow_id"], ENTRY_DATA)
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == f"AiSEG2 ({HOST})"
    assert result["data"] == ENTRY_DATA
    entry = result["result"]
    assert (entry.version, entry.minor_version) == (2, 1)
    assert entry.state is ConfigEntryState.LOADED


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"password": "changed"}, "invalid_auth"),
        ({"fail": httpx.ConnectError("refused")}, "cannot_connect"),
        ({"fail": 500}, "cannot_connect"),
    ],
)
async def test_user_flow_errors(hass: HomeAssistant, aiseg2: FakeAiSeg2, change: dict, error: str) -> None:
    if "password" in change:
        aiseg2.password = change["password"]
    else:
        aiseg2.fail["/page/setting/installation/734"] = change["fail"]

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], ENTRY_DATA)

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}

    # 直れば同じフォームから登録できる
    aiseg2.password = "secret"
    aiseg2.fail.clear()
    result = await hass.config_entries.flow.async_configure(result["flow_id"], ENTRY_DATA)
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_flow_rejects_duplicate(
    hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], ENTRY_DATA)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reconfigure_changes_host_and_keeps_entities(
    hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry
) -> None:
    """Reconfigure used to fail. Changing the address must keep the same entities."""
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    entity_registry = er.async_get(hass)
    before = {
        e.entity_id: e.unique_id for e in er.async_entries_for_config_entry(entity_registry, config_entry.entry_id)
    }

    result = await config_entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {**ENTRY_DATA, CONF_HOST: NEW_HOST})
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert config_entry.data[CONF_HOST] == NEW_HOST
    assert config_entry.title == f"AiSEG2 ({NEW_HOST})"
    assert config_entry.state is ConfigEntryState.LOADED
    after = {
        e.entity_id: e.unique_id for e in er.async_entries_for_config_entry(entity_registry, config_entry.entry_id)
    }
    assert after == before
    assert hass.states.get("sensor.aiseg2_bridge_buy").state == "7.25"


async def test_reconfigure_keeps_custom_title(
    hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(config_entry, title="我が家の AiSEG2")

    result = await config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {**ENTRY_DATA, CONF_HOST: NEW_HOST})

    assert result["reason"] == "reconfigure_successful"
    assert config_entry.title == "我が家の AiSEG2"


async def test_reconfigure_wrong_password(
    hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)

    result = await config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {**ENTRY_DATA, CONF_PASSWORD: "wrong"})

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}
    assert config_entry.data == ENTRY_DATA


async def test_reconfigure_rejects_host_of_other_entry(hass: HomeAssistant, aiseg2: FakeAiSeg2) -> None:
    first = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, version=2)
    second = MockConfigEntry(domain=DOMAIN, data={**ENTRY_DATA, CONF_HOST: NEW_HOST}, version=2)
    first.add_to_hass(hass)
    second.add_to_hass(hass)

    result = await second.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], ENTRY_DATA)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert second.data[CONF_HOST] == NEW_HOST


async def test_reauth(hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry) -> None:
    config_entry.add_to_hass(hass)
    aiseg2.password = "changed"

    result = await config_entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_USERNAME: "aiseg", CONF_PASSWORD: "wrong"}
    )
    assert result["errors"] == {"base": "invalid_auth"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_USERNAME: "aiseg", CONF_PASSWORD: "changed"}
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert config_entry.data == {**ENTRY_DATA, CONF_PASSWORD: "changed"}
    assert config_entry.state is ConfigEntryState.LOADED
