"""Shadow setpoint numbers (comfort/eco) per room."""
from __future__ import annotations

from typing import Any

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import RoomThermalCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if coordinator is None:
        return
    async_add_entities(
        [
            RoomThermalNumber(coordinator, entry, "comfort_temp", "Komforttemperatur"),
            RoomThermalNumber(coordinator, entry, "eco_temp", "Eco-Temperatur"),
            RoomThermalNumber(coordinator, entry, "absent_temp", "Abwesenheitstemperatur"),
            RoomThermalNumber(coordinator, entry, "night_temp", "Nachttemperatur"),
        ]
    )


class RoomThermalNumber(CoordinatorEntity[RoomThermalCoordinator], NumberEntity):
    _attr_has_entity_name = True
    _attr_native_min_value = 5.0
    _attr_native_max_value = 30.0
    _attr_native_step = 0.5
    _attr_native_unit_of_measurement = "°C"
    _attr_mode = NumberMode.BOX

    def __init__(
        self,
        coordinator: RoomThermalCoordinator,
        entry: ConfigEntry,
        key: str,
        name: str,
    ) -> None:
        super().__init__(coordinator)
        self._key = key
        self._attr_name = name
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=coordinator.room_name,
            manufacturer="Raum-Thermik",
            model="Thermisches Lernmodell",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def native_value(self) -> float | None:
        return (self.coordinator.data or {}).get(self._key)

    async def async_set_native_value(self, value: float) -> None:
        if self._key == "comfort_temp":
            await self.coordinator.async_set_comfort(value)
        elif self._key == "absent_temp":
            await self.coordinator.async_set_absent(value)
        elif self._key == "night_temp":
            await self.coordinator.async_set_night(value)
        else:
            await self.coordinator.async_set_eco(value)
