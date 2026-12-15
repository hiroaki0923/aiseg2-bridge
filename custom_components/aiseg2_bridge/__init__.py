"""AiSEG2 Bridge: reads energy data from Panasonic AiSEG2 into Home Assistant."""

from __future__ import annotations

import logging

from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.httpx_client import get_async_client

from .api import AiSeg2Client
from .const import DOMAIN
from .coordinator import AiSeg2ConfigEntry, AiSeg2Coordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: AiSeg2ConfigEntry) -> bool:
    """Set up AiSEG2 from a config entry."""
    client = AiSeg2Client(
        get_async_client(hass),
        entry.data[CONF_HOST],
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
    )
    coordinator = AiSeg2Coordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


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
        old_prefix = f"{DOMAIN}-"

        @callback
        def _migrate_unique_id(entity_entry: er.RegistryEntry) -> dict[str, str] | None:
            # 旧形式は "aiseg2_bridge-<host>-<key>"。key ("total_use_kwh", "c12" など) は "-" を含まない
            if not entity_entry.unique_id.startswith(old_prefix):
                return None
            key = entity_entry.unique_id.rsplit("-", 1)[1]
            return {"new_unique_id": f"{entry.entry_id}-{key}"}

        await er.async_migrate_entries(hass, entry.entry_id, _migrate_unique_id)

        device_registry = dr.async_get(hass)
        for device in dr.async_entries_for_config_entry(device_registry, entry.entry_id):
            if any(domain == DOMAIN and ident.startswith(old_prefix) for domain, ident in device.identifiers):
                device_registry.async_update_device(device.id, new_identifiers={(DOMAIN, entry.entry_id)})

        hass.config_entries.async_update_entry(entry, version=2, minor_version=1)
        _LOGGER.debug("Migrated config entry %s to version 2", entry.entry_id)

    return True
