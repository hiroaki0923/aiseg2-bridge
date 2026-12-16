"""Shared parts of the AiSEG2 entities."""

from __future__ import annotations

from homeassistant.const import CONF_HOST
from homeassistant.helpers.device_registry import DeviceInfo

from .const import DOMAIN
from .coordinator import AiSeg2ConfigEntry


def aiseg2_device_info(entry: AiSeg2ConfigEntry) -> DeviceInfo:
    """Return the device that all entities of one AiSEG2 belong to."""
    host = entry.data[CONF_HOST]
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=f"AiSEG2 ({host})",
        manufacturer="Panasonic",
        model="AiSEG2",
        configuration_url=f"http://{host}",
    )
