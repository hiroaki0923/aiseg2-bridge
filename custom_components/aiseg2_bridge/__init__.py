"""AiSEG2 Bridge: reads energy data from Panasonic AiSEG2 into Home Assistant."""

from __future__ import annotations

import logging

from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.httpx_client import get_async_client

from .api import AiSeg2Client, AiSeg2Error
from .const import DOMAIN
from .coordinator import (
    AiSeg2ConfigEntry,
    AiSeg2Coordinator,
    AiSeg2DeliveryBoxCoordinator,
    AiSeg2PowerCoordinator,
    AiSeg2RuntimeData,
)

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: AiSeg2ConfigEntry) -> bool:
    """Set up AiSEG2 from a config entry."""
    client = AiSeg2Client(
        get_async_client(hass),
        entry.data[CONF_HOST],
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
    )
    energy = AiSeg2Coordinator(hass, entry, client)
    await energy.async_config_entry_first_refresh()
    power = AiSeg2PowerCoordinator(hass, entry, client, energy.circuits)
    # 今の電力が読めなくても設定は止めない。電力量のセンサーは使え、今の電力は次の更新で読み直す
    await power.async_refresh()
    entry.runtime_data = AiSeg2RuntimeData(
        energy=energy, power=power, delivery_box=await _async_delivery_box(hass, entry, client)
    )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_delivery_box(
    hass: HomeAssistant, entry: AiSeg2ConfigEntry, client: AiSeg2Client
) -> AiSeg2DeliveryBoxCoordinator | None:
    """Create the delivery box coordinator if AiSEG2 shows a delivery box. Never stop setup because of it."""
    page = 1
    try:
        box = await client.fetch_delivery_box()
        found = box is not None
        page = box.page if box is not None else 1
    except AiSeg2Error as err:
        # 前に宅配ボックスが見つかっていれば、センサーを残して次の更新で読み直す
        found = (
            er.async_get(hass).async_get_entity_id("binary_sensor", DOMAIN, f"{entry.entry_id}-delivery-box-occupied")
            is not None
        )
        if not found:
            _LOGGER.warning("Could not look for a delivery box on AiSEG2; reload the integration to retry: %s", err)
    if not found:
        return None
    coordinator = AiSeg2DeliveryBoxCoordinator(hass, entry, client, page)
    await coordinator.async_refresh()
    return coordinator


async def async_unload_entry(hass: HomeAssistant, entry: AiSeg2ConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_migrate_entry(hass: HomeAssistant, entry: AiSeg2ConfigEntry) -> bool:
    """Migrate an old config entry.

    Version 1 built the unique IDs of entities and of the device from the host address,
    so changing the address would have created a new set of entities and lost their history.
    Version 2 builds them from the config entry ID. The entity IDs stay the same,
    so statistics and the energy dashboard keep working.
    """
    if entry.version > 2:
        return False

    if entry.version == 1:
        # 旧形式は "aiseg2_bridge-<host>-<key>"。決まった頭の部分だけを外して "<entry_id>-<key>" にする。
        # key には "-" を含むものもある (フォーク版が作る "c12-power" など) ので、末尾で切ってはいけない
        old_device_id = f"{DOMAIN}-{entry.data[CONF_HOST]}"
        old_prefix = f"{old_device_id}-"

        @callback
        def _migrate_unique_id(entity_entry: er.RegistryEntry) -> dict[str, str] | None:
            if not entity_entry.unique_id.startswith(old_prefix):
                return None
            return {"new_unique_id": f"{entry.entry_id}-{entity_entry.unique_id.removeprefix(old_prefix)}"}

        await er.async_migrate_entries(hass, entry.entry_id, _migrate_unique_id)

        # 本体のデバイスだけを移す。フォーク版が作った別のデバイス (シャッターなど) は触らない
        device_registry = dr.async_get(hass)
        if device := device_registry.async_get_device(identifiers={(DOMAIN, old_device_id)}):
            device_registry.async_update_device(device.id, new_identifiers={(DOMAIN, entry.entry_id)})

        hass.config_entries.async_update_entry(entry, version=2, minor_version=1)
        _LOGGER.debug("Migrated config entry %s to version 2", entry.entry_id)

    return True
