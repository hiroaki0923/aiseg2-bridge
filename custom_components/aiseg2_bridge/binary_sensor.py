"""Binary sensors for AiSEG2: the delivery box."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import AiSeg2ConfigEntry, AiSeg2DeliveryBoxCoordinator
from .entity import aiseg2_device_info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AiSeg2ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the delivery box sensor if AiSEG2 has a delivery box."""
    if (coordinator := entry.runtime_data.delivery_box) is not None:
        async_add_entities([DeliveryBoxOccupiedSensor(coordinator)])


class DeliveryBoxOccupiedSensor(CoordinatorEntity[AiSeg2DeliveryBoxCoordinator], BinarySensorEntity):
    """Whether a parcel is in the delivery box.

    The key and entity ID are the ones a fork uses, so its users keep their history.
    """

    _attr_device_class = BinarySensorDeviceClass.OCCUPANCY
    _attr_has_entity_name = True
    _attr_translation_key = "delivery_box_occupied"

    def __init__(self, coordinator: AiSeg2DeliveryBoxCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}-delivery-box-occupied"
        self._attr_device_info = aiseg2_device_info(coordinator.config_entry)
        self.entity_id = f"binary_sensor.{DOMAIN}_delivery_box_occupied"

    @property
    def is_on(self) -> bool | None:
        """Return True when a parcel is in the box, None when AiSEG2's status could not be read."""
        data = self.coordinator.data
        return data.occupied if data else None
