"""Tests for the delivery box: whether a parcel is in it, and when the latest one arrived."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.aiseg2_bridge.const import DOMAIN
from custom_components.aiseg2_bridge.diagnostics import async_get_config_entry_diagnostics

from .conftest import ARRIVAL_HISTORY_PAGE, DEVICE_PAGE, ENTRY_DATA, HOST, FakeAiSeg2

OCCUPIED = "binary_sensor.aiseg2_bridge_delivery_box_occupied"
LAST_ARRIVAL = "sensor.aiseg2_bridge_delivery_box_last_arrival"
POLL = timedelta(seconds=60)


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _poll(hass: HomeAssistant, freezer: FrozenDateTimeFactory, interval: timedelta = POLL) -> None:
    freezer.tick(interval)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


def _state(hass: HomeAssistant, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    assert state is not None, entity_id
    return state.state


@pytest.fixture
def box(aiseg2: FakeAiSeg2) -> FakeAiSeg2:
    """A fake AiSEG2 with an empty delivery box and two arrivals in its history."""
    aiseg2.delivery_box = "荷物なし"
    aiseg2.arrivals = ["2026/01/10 09:30", "2026/01/09 18:05"]
    return aiseg2


async def test_no_delivery_box(
    hass: HomeAssistant, aiseg2: FakeAiSeg2, config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Without a delivery box there are no entities, and the device page is read only once, at setup."""
    await _setup(hass, config_entry)
    await _poll(hass, freezer)

    assert hass.states.get(OCCUPIED) is None
    assert hass.states.get(LAST_ARRIVAL) is None
    assert aiseg2.requests.count(DEVICE_PAGE) == 1


async def test_delivery_box_sensors(hass: HomeAssistant, box: FakeAiSeg2, config_entry: MockConfigEntry) -> None:
    await _setup(hass, config_entry)

    occupied = hass.states.get(OCCUPIED)
    assert occupied.state == STATE_OFF
    assert occupied.attributes["device_class"] == "occupancy"
    assert occupied.attributes["friendly_name"] == f"AiSEG2 ({HOST}) Delivery Box Parcel"
    last_arrival = hass.states.get(LAST_ARRIVAL)
    # 履歴の日時は日本時間。いちばん新しいもの
    assert last_arrival.state == "2026-01-10T00:30:00+00:00"
    assert last_arrival.attributes["device_class"] == "timestamp"
    assert last_arrival.attributes["friendly_name"] == f"AiSEG2 ({HOST}) Delivery Box Last Arrival"


async def test_delivery_box_names_in_japanese(
    hass: HomeAssistant, box: FakeAiSeg2, config_entry: MockConfigEntry
) -> None:
    hass.config.language = "ja"

    await _setup(hass, config_entry)

    prefix = f"AiSEG2 ({HOST}) "
    assert hass.states.get(OCCUPIED).attributes["friendly_name"].removeprefix(prefix) == "宅配ボックスの荷物"
    assert hass.states.get(LAST_ARRIVAL).attributes["friendly_name"].removeprefix(prefix) == "宅配ボックスの最終着荷"


async def test_parcel_arrives(
    hass: HomeAssistant, box: FakeAiSeg2, config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """A change in the box reads the history again at once, so the arrival time follows the status."""
    await _setup(hass, config_entry)
    box.delivery_box = "荷物あり"
    box.arrivals.insert(0, "2026/01/11 14:02")

    await _poll(hass, freezer)

    assert _state(hass, OCCUPIED) == STATE_ON
    assert _state(hass, LAST_ARRIVAL) == "2026-01-11T05:02:00+00:00"


async def test_history_is_read_every_five_minutes_otherwise(
    hass: HomeAssistant, box: FakeAiSeg2, config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, config_entry)
    box.requests.clear()

    await _poll(hass, freezer)

    assert box.requests.count(DEVICE_PAGE) == 1
    assert not [path for path in box.requests if path.startswith(ARRIVAL_HISTORY_PAGE)]

    box.arrivals.insert(0, "2026/01/11 14:02")
    for _ in range(5):
        await _poll(hass, freezer)

    assert len([path for path in box.requests if path.startswith(ARRIVAL_HISTORY_PAGE)]) == 1
    assert _state(hass, LAST_ARRIVAL) == "2026-01-11T05:02:00+00:00"


async def test_delivery_box_on_a_later_page(
    hass: HomeAssistant, box: FakeAiSeg2, config_entry: MockConfigEntry
) -> None:
    """AiSEG2 shows 4 devices per page. The delivery box may be on a later one."""
    box.other_devices = 4

    await _setup(hass, config_entry)

    assert _state(hass, OCCUPIED) == STATE_OFF
    assert f"{DEVICE_PAGE}?page=2&old_page=1&request_by_form=1" in box.requests


def _device_pages(box: FakeAiSeg2) -> list[str]:
    return [path for path in box.requests if path.split("?", 1)[0] == DEVICE_PAGE]


async def test_delivery_box_page_is_remembered(
    hass: HomeAssistant, box: FakeAiSeg2, config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Once the box is found on a later page, only that page is read."""
    box.other_devices = 4
    await _setup(hass, config_entry)
    box.requests.clear()

    await _poll(hass, freezer)

    assert _device_pages(box) == [f"{DEVICE_PAGE}?page=2&old_page=1&request_by_form=1"]


async def test_delivery_box_moved_to_another_page(
    hass: HomeAssistant, box: FakeAiSeg2, config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """When devices are removed, the box moves to an earlier page and is looked for again from the first page."""
    box.other_devices = 4
    await _setup(hass, config_entry)
    box.other_devices = 1
    box.delivery_box = "荷物あり"

    await _poll(hass, freezer)

    assert _state(hass, OCCUPIED) == STATE_ON


async def test_unknown_status(
    hass: HomeAssistant,
    box: FakeAiSeg2,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A status that is neither "なし" nor "あり" is unknown, not empty, and is logged once to be reported."""
    box.delivery_box = "通信エラー"

    await _setup(hass, config_entry)
    await _poll(hass, freezer)

    assert _state(hass, OCCUPIED) == STATE_UNKNOWN
    assert caplog.text.count("Unknown delivery box status on AiSEG2: '通信エラー'") == 1


async def test_empty_history(hass: HomeAssistant, box: FakeAiSeg2, config_entry: MockConfigEntry) -> None:
    box.arrivals = []

    await _setup(hass, config_entry)

    assert _state(hass, OCCUPIED) == STATE_OFF
    assert _state(hass, LAST_ARRIVAL) == STATE_UNKNOWN


async def test_device_page_failure_at_setup(
    hass: HomeAssistant, box: FakeAiSeg2, config_entry: MockConfigEntry
) -> None:
    """Looking for the delivery box must never stop setup."""
    box.fail[DEVICE_PAGE] = 500

    await _setup(hass, config_entry)

    assert config_entry.state is ConfigEntryState.LOADED
    assert hass.states.get(OCCUPIED) is None
    assert _state(hass, "sensor.aiseg2_bridge_buy") == "7.25"


async def test_device_page_failure_at_setup_keeps_known_box(
    hass: HomeAssistant, box: FakeAiSeg2, config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """A box found before keeps its sensors when AiSEG2 does not answer at startup, and they recover."""
    await _setup(hass, config_entry)
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    box.fail[DEVICE_PAGE] = 500

    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert _state(hass, OCCUPIED) == STATE_UNAVAILABLE
    del box.fail[DEVICE_PAGE]
    await _poll(hass, freezer)
    assert _state(hass, OCCUPIED) == STATE_OFF


async def test_device_page_failure_later(
    hass: HomeAssistant, box: FakeAiSeg2, config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, config_entry)
    box.fail[DEVICE_PAGE] = 500

    await _poll(hass, freezer)

    assert _state(hass, OCCUPIED) == STATE_UNAVAILABLE
    assert _state(hass, LAST_ARRIVAL) == STATE_UNAVAILABLE
    assert _state(hass, "sensor.aiseg2_bridge_use_kw") == "1.2"

    del box.fail[DEVICE_PAGE]
    await _poll(hass, freezer)

    assert _state(hass, OCCUPIED) == STATE_OFF


async def test_history_failure_keeps_the_status(
    hass: HomeAssistant, box: FakeAiSeg2, config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, config_entry)
    box.fail[ARRIVAL_HISTORY_PAGE] = 500
    box.delivery_box = "荷物あり"

    await _poll(hass, freezer)

    assert _state(hass, OCCUPIED) == STATE_ON
    # 読めなかったときは前の値のまま
    assert _state(hass, LAST_ARRIVAL) == "2026-01-10T00:30:00+00:00"

    # 次の更新で読み直す (5分待たない)
    del box.fail[ARRIVAL_HISTORY_PAGE]
    box.arrivals.insert(0, "2026/01/11 14:02")
    await _poll(hass, freezer)

    assert _state(hass, LAST_ARRIVAL) == "2026-01-11T05:02:00+00:00"


async def test_migration_keeps_the_fork_entity(hass: HomeAssistant, box: FakeAiSeg2) -> None:
    """A fork created the same sensor. After migration it is reused, with its history."""
    entry = MockConfigEntry(domain=DOMAIN, title=f"AiSEG2 ({HOST})", data=ENTRY_DATA, version=1, entry_id="01OLD")
    entry.add_to_hass(hass)
    entity_registry = er.async_get(hass)
    entity_registry.async_get_or_create(
        "binary_sensor",
        DOMAIN,
        f"{DOMAIN}-{HOST}-delivery-box-occupied",
        suggested_object_id="aiseg2_bridge_delivery_box_occupied",
        config_entry=entry,
    )

    await _setup(hass, entry)

    assert entity_registry.async_get_entity_id("binary_sensor", DOMAIN, "01OLD-delivery-box-occupied") == OCCUPIED
    assert _state(hass, OCCUPIED) == STATE_OFF
    assert hass.states.get(f"{OCCUPIED}_2") is None


async def test_diagnostics_hide_arrival_times(
    hass: HomeAssistant, box: FakeAiSeg2, config_entry: MockConfigEntry
) -> None:
    """Arrival times tell when someone is home. Diagnostics only say whether there is one."""
    await _setup(hass, config_entry)

    diagnostics = await async_get_config_entry_diagnostics(hass, config_entry)

    assert diagnostics["delivery_box"]["data"] == {"occupied": False, "has_last_arrival": True}
    text = json.dumps(diagnostics, ensure_ascii=False, default=str)
    assert "2026-01-10" not in text
    assert "nodeIdentNum" not in text
