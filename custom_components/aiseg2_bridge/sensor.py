"""Energy and power sensors for AiSEG2."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import UnitOfEnergy, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import Circuit
from .const import DOMAIN, JST
from .coordinator import AiSeg2ConfigEntry, AiSeg2Coordinator, AiSeg2DeliveryBoxCoordinator, AiSeg2PowerCoordinator
from .entity import aiseg2_device_info

# 合計値のキー。名前は translations の entity.sensor.<translation_key> にある
TOTAL_KEYS = ["total_use_kwh", "buy_kwh", "sell_kwh", "gen_kwh"]
# 家全体の今の電力。キーとエンティティ ID は閉じた PR #3 と同じにして、それを使っていた人の履歴を引き継ぐ
POWER_KEYS = ["use_kw", "gen_kw"]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AiSeg2ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the energy and power sensors for the totals and for each circuit."""
    energy = entry.runtime_data.energy
    power = entry.runtime_data.power
    entities: list[SensorEntity] = [TotalEnergySensor(energy, key) for key in TOTAL_KEYS]
    entities.extend(CircuitEnergySensor(energy, circuit) for circuit in energy.circuits)
    entities.extend(TotalPowerSensor(power, key) for key in POWER_KEYS)
    entities.extend(CircuitPowerSensor(power, circuit) for circuit in energy.circuits)
    if (delivery_box := entry.runtime_data.delivery_box) is not None:
        entities.append(DeliveryBoxLastArrivalSensor(delivery_box))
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
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}-{key}"
        self._attr_device_info = aiseg2_device_info(coordinator.config_entry)

    @property
    def last_reset(self) -> datetime:
        """Return midnight JST of today, when AiSEG2 starts counting again."""
        return datetime.now(JST).replace(hour=0, minute=0, second=0, microsecond=0)


class TotalEnergySensor(AiSeg2EnergySensor):
    """Today's usage, purchase, sale or generation."""

    def __init__(self, coordinator: AiSeg2Coordinator, key: str) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, key)
        self._key = key
        self._attr_translation_key = key.removesuffix("_kwh")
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


class AiSeg2PowerSensor(CoordinatorEntity[AiSeg2PowerCoordinator], SensorEntity):
    """Power now. It is a measurement, not a daily total, so it has no last_reset."""

    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_has_entity_name = True

    def __init__(self, coordinator: AiSeg2PowerCoordinator, key: str) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}-{key}"
        self._attr_device_info = aiseg2_device_info(coordinator.config_entry)


class TotalPowerSensor(AiSeg2PowerSensor):
    """Power now of the whole house: usage or generation. AiSEG2 shows it in steps of 0.1 kW."""

    _attr_native_unit_of_measurement = UnitOfPower.KILO_WATT
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator: AiSeg2PowerCoordinator, key: str) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, key)
        self._key = key
        self._attr_translation_key = key
        self.entity_id = f"sensor.{DOMAIN}_{key}"

    @property
    def native_value(self) -> float | None:
        """Return the power now in kW."""
        data = self.coordinator.data
        return getattr(data.flow, self._key) if data else None


class CircuitPowerSensor(AiSeg2PowerSensor):
    """Power now of one circuit."""

    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_suggested_display_precision = 0
    _attr_translation_key = "circuit_power"

    def __init__(self, coordinator: AiSeg2PowerCoordinator, circuit: Circuit) -> None:
        """Initialize the sensor. The key and entity ID are the ones the forks use, so their users keep history."""
        super().__init__(coordinator, f"c{circuit.id}-power")
        self._circuit_id = circuit.id
        self._attr_translation_placeholders = {"circuit": circuit.name}
        self.entity_id = f"sensor.{DOMAIN}_c{circuit.id}_power"

    @property
    def native_value(self) -> float | None:
        """Return the circuit's power now in W, or None if it is not on the power pages."""
        data = self.coordinator.data
        return data.circuits.get(self._circuit_id) if data else None


class DeliveryBoxLastArrivalSensor(CoordinatorEntity[AiSeg2DeliveryBoxCoordinator], SensorEntity):
    """When the latest parcel arrived in the delivery box, from its arrival history."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_has_entity_name = True
    _attr_translation_key = "delivery_box_last_arrival"

    def __init__(self, coordinator: AiSeg2DeliveryBoxCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}-delivery-box-last-arrival"
        self._attr_device_info = aiseg2_device_info(coordinator.config_entry)
        self.entity_id = f"sensor.{DOMAIN}_delivery_box_last_arrival"

    @property
    def native_value(self) -> datetime | None:
        """Return the arrival time, or None when the history is empty or could not be read yet."""
        data = self.coordinator.data
        return data.last_arrival if data else None
