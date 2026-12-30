"""Comfort/eco override, boost and control enable switches."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_KIND, CONF_KIND_HOUSE, DOMAIN, NAME
from .coordinator import RoomThermalCoordinator
from .plant_coordinator import HousePlantCoordinator, plant_data_key
from .presence_coordinator import HousePresenceCoordinator, presence_data_key


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    if entry.data.get(CONF_KIND) == CONF_KIND_HOUSE:
        entities: list[Any] = []
        plant = hass.data.get(DOMAIN, {}).get(plant_data_key(entry.entry_id))
        if isinstance(plant, HousePlantCoordinator):
            entities.extend(
                [
                    HousePlantControlSwitch(plant, entry),
                    HousePlantManualOverrideSwitch(plant, entry),
                ]
            )
        presence = hass.data.get(DOMAIN, {}).get(
            presence_data_key(entry.entry_id)
        )
        if isinstance(presence, HousePresenceCoordinator):
            entities.append(HouseCalendarControlSwitch(presence, entry))
        if entities:
            async_add_entities(entities)
        return
    coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if coordinator is None:
        return
    async_add_entities(
        [
            RoomComfortSwitch(coordinator, entry),
            RoomBoostSwitch(coordinator, entry),
            RoomControlSwitch(coordinator, entry),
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


def _house_device_info(entry: ConfigEntry) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=NAME,
        manufacturer=NAME,
        model="Haus-Aggregat",
        entry_type=DeviceEntryType.SERVICE,
    )


class HousePlantControlSwitch(CoordinatorEntity[HousePlantCoordinator], SwitchEntity):
    """Opt-in master switch for active boiler/pump control (default off)."""

    _attr_has_entity_name = True
    _attr_name = "Anlage Steuerung"
    _attr_icon = "mdi:factory"

    def __init__(self, coordinator: HousePlantCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_plant_control"
        self._attr_device_info = _house_device_info(entry)

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.control_enabled)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_control_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_control_enabled(False)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self.coordinator.control_attributes()


class HouseCalendarControlSwitch(
    CoordinatorEntity[HousePresenceCoordinator], SwitchEntity
):
    """Opt-in house-mode calendar control switch (default off)."""

    _attr_has_entity_name = True
    _attr_name = "Kalender Steuerung"
    _attr_icon = "mdi:calendar-clock"

    def __init__(
        self, coordinator: HousePresenceCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_calendar_control"
        self._attr_device_info = _house_device_info(entry)

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.calendar_control_enabled)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_calendar_control_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_calendar_control_enabled(False)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self.coordinator.calendar_control_attributes()


class HousePlantManualOverrideSwitch(
    CoordinatorEntity[HousePlantCoordinator], SwitchEntity
):
    """Pauses active control without restoring the legacy automations."""

    _attr_has_entity_name = True
    _attr_name = "Anlage manuell"
    _attr_icon = "mdi:hand-back-right"

    def __init__(self, coordinator: HousePlantCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_plant_manual"
        self._attr_device_info = _house_device_info(entry)

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.manual_override)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_manual_override(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_manual_override(False)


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
            "control_active": d.get("control_active", False),
            "shadow_mode": d.get("shadow_mode", True),
        }


class RoomControlSwitch(CoordinatorEntity[RoomThermalCoordinator], SwitchEntity):
    _attr_has_entity_name = True
    _attr_name = "Steuerung"

    def __init__(self, coordinator: RoomThermalCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_control"
        self._attr_device_info = _device_info(coordinator, entry)

    @property
    def is_on(self) -> bool:
        return bool((self.coordinator.data or {}).get("control_enabled", False))

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_control_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_control_enabled(False)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        d = self.coordinator.data or {}
        return {
            "control_active": d.get("control_active", False),
            "shadow_mode": d.get("shadow_mode", True),
            "control_blocked": d.get("control_blocked"),
            "control_last_write": d.get("control_last_write"),
            "control_last_target": d.get("control_last_target"),
            "control_last_message": d.get("control_last_message"),
        }
