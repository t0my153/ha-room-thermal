"""Comfort/eco override and boost switches (shadow-only)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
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
            RoomComfortSwitch(coordinator, entry),
            RoomBoostSwitch(coordinator, entry),
        ]
    )


def _device_info(coordinator: RoomThermalCoordinator, entry: ConfigEntry) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=coordinator.room_name,
        manufacturer="Raum-Thermik",
        model="Thermisches Lernmodell",
        entry_type=DeviceEntryType.SERVICE,
    )


class RoomComfortSwitch(CoordinatorEntity[RoomThermalCoordinator], SwitchEntity):
    _attr_has_entity_name = True
    _attr_name = "Komfort"

    def __init__(self, coordinator: RoomThermalCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_comfort"
        self._attr_device_info = _device_info(coordinator, entry)

    @property
    def is_on(self) -> bool:
        return (self.coordinator.data or {}).get("effective_mode") in ("comfort", "boost")

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_override("comfort")

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_override("eco")


class RoomBoostSwitch(CoordinatorEntity[RoomThermalCoordinator], SwitchEntity):
    _attr_has_entity_name = True
    _attr_name = "Boost"

    def __init__(self, coordinator: RoomThermalCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_boost"
        self._attr_device_info = _device_info(coordinator, entry)

    @property
    def is_on(self) -> bool:
        return bool((self.coordinator.data or {}).get("boost_active"))

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_boost_start()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_boost_cancel()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        d = self.coordinator.data or {}
        return {
            "boost_until": d.get("boost_until"),
            "boost_remaining_min": d.get("boost_remaining_min"),
            "boost_target": 21.0,
            "control_active": False,
            "shadow_mode": True,
        }
