"""Diagnostics for AiSEG2 Bridge."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import REDACTED, async_redact_data
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .coordinator import AiSeg2ConfigEntry

# 診断情報は不具合の報告に貼られることがある。接続情報のほか、回路名（部屋の名前など、家の間取りがわかる）も伏せ、
# 回路は ID と値だけを残す
TO_REDACT = {CONF_HOST, CONF_PASSWORD, CONF_USERNAME, "title", "unique_id"}


def _status(coordinator: DataUpdateCoordinator[Any], host: str) -> dict[str, Any]:
    last_exception = coordinator.last_exception
    return {
        "last_update_success": coordinator.last_update_success,
        "last_exception": repr(last_exception).replace(host, REDACTED) if last_exception else None,
        "update_interval_seconds": coordinator.update_interval.total_seconds() if coordinator.update_interval else None,
        "data": asdict(coordinator.data) if coordinator.data else None,
    }


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: AiSeg2ConfigEntry) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    host = entry.data[CONF_HOST]
    energy = entry.runtime_data.energy
    return {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "circuit_ids": [circuit.id for circuit in energy.circuits],
        "energy": _status(energy, host),
        "power": _status(entry.runtime_data.power, host),
        "delivery_box": _delivery_box_status(entry, host),
    }


def _delivery_box_status(entry: AiSeg2ConfigEntry, host: str) -> dict[str, Any] | None:
    coordinator = entry.runtime_data.delivery_box
    if coordinator is None:
        return None
    status = _status(coordinator, host)
    # 着荷時刻は家の生活がわかるので、値があるかだけを出す
    data = coordinator.data
    status["data"] = {"occupied": data.occupied, "has_last_arrival": data.last_arrival is not None} if data else None
    return status
