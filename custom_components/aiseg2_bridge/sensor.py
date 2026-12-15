"""Energy sensors for AiSEG2."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import CONF_HOST, UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import Circuit
from .const import DOMAIN, JST
from .coordinator import AiSeg2ConfigEntry, AiSeg2Coordinator

TOTAL_KEYS = [
    ("total_use_kwh", "Total Energy Today"),
    ("buy_kwh", "Purchased Energy Today"),
    ("sell_kwh", "Sold Energy Today"),
    ("gen_kwh", "Generated Energy Today"),
]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AiSeg2ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create a sensor for each total and each circuit."""
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = [TotalEnergySensor(coordinator, key, name) for key, name in TOTAL_KEYS]
    entities.extend(CircuitEnergySensor(coordinator, circuit) for circuit in coordinator.circuits)
    async_add_entities(entities)


class AiSeg2EnergySensor(CoordinatorEntity[AiSeg2Coordinator], SensorEntity):
    """Today's energy, reset by AiSEG2 at midnight JST."""

    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_state_class = SensorStateClass.TOTAL
    _attr_has_entity_name = True

    def __init__(self, coordinator: AiSeg2Coordinator, key: str) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        host = entry.data[CONF_HOST]
        self._attr_unique_id = f"{entry.entry_id}-{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=f"AiSEG2 ({host})",
            manufacturer="Panasonic",
            model="AiSEG2",
            configuration_url=f"http://{host}",
        )

    @property
    def last_reset(self) -> datetime:
        """Return midnight JST of today, when AiSEG2 starts counting again."""
        return datetime.now(JST).replace(hour=0, minute=0, second=0, microsecond=0)


class TotalEnergySensor(AiSeg2EnergySensor):
    """Today's usage, purchase, sale or generation."""

    def __init__(self, coordinator: AiSeg2Coordinator, key: str, name: str) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, key)
        self._key = key
        self._attr_name = name
        self.entity_id = f"sensor.{DOMAIN}_{key.removesuffix('_kwh')}"

    @property
    def native_value(self) -> float | None:
        """Return today's total in kWh."""
        return self.coordinator.data.totals.get(self._key)


class CircuitEnergySensor(AiSeg2EnergySensor):
    """Today's consumption of one circuit."""

    def __init__(self, coordinator: AiSeg2Coordinator, circuit: Circuit) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, f"c{circuit.id}")
        self._circuit_id = circuit.id
        self._attr_name = circuit.name
        self.entity_id = f"sensor.{DOMAIN}_c{circuit.id}"

    @property
    def native_value(self) -> float | None:
        """Return the circuit's consumption today in kWh, or None if it could not be read this time."""
        return self.coordinator.data.circuits.get(self._circuit_id)
