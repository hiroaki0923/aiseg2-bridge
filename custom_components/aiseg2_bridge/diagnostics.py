"""Diagnostics for AiSEG2 Bridge."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import REDACTED, async_redact_data
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from .coordinator import AiSeg2ConfigEntry

# 診断情報は不具合の報告に貼られることがある。接続情報のほか、回路名（部屋の名前など、家の間取りがわかる）も伏せ、
# 回路は ID と値だけを残す
TO_REDACT = {CONF_HOST, CONF_PASSWORD, CONF_USERNAME, "title", "unique_id"}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: AiSeg2ConfigEntry) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    last_exception = coordinator.last_exception
    error = repr(last_exception).replace(entry.data[CONF_HOST], REDACTED) if last_exception else None
    return {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "coordinator": {
            "last_update_success": coordinator.last_update_success,
            "last_exception": error,
            "update_interval_seconds": (
                coordinator.update_interval.total_seconds() if coordinator.update_interval else None
            ),
        },
        "circuit_ids": [circuit.id for circuit in coordinator.circuits],
        "data": asdict(coordinator.data) if coordinator.data else None,
    }
