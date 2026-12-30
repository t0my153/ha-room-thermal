"""Heat-demand binary sensors for rooms and the house aggregate."""
from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_KIND, CONF_KIND_HOUSE, DOMAIN, NAME
from .coordinator import RoomThermalCoordinator
from .plant_coordinator import HousePlantCoordinator, plant_data_key
from .plant_model import STATE_DEVIATION
from .presence import DEFAULT_HAUS_MODUS
from .presence_coordinator import HousePresenceCoordinator, presence_data_key


def _room_device_info(
    coordinator: RoomThermalCoordinator, entry: ConfigEntry
) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=coordinator.room_name,
        manufacturer="Raum-Thermik",
        model="Thermisches Lernmodell",
        entry_type=DeviceEntryType.SERVICE,
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    if entry.data.get(CONF_KIND) == CONF_KIND_HOUSE:
        entities: list[Any] = [HouseHeatDemandBinarySensor(hass, entry)]
        presence = hass.data.get(DOMAIN, {}).get(presence_data_key(entry.entry_id))
        if isinstance(presence, HousePresenceCoordinator):
            entities.append(HousePresenceBinarySensor(presence, entry))
        plant = hass.data.get(DOMAIN, {}).get(plant_data_key(entry.entry_id))
        if isinstance(plant, HousePlantCoordinator):
            entities.append(HousePlantDeviationBinarySensor(plant, entry))
        async_add_entities(entities)
        return
    coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if coordinator is None:
        return
    async_add_entities([RoomHeatDemandBinarySensor(coordinator, entry)])


class RoomHeatDemandBinarySensor(
    CoordinatorEntity[RoomThermalCoordinator], BinarySensorEntity
):
    """Whether the room currently needs heat."""

    _attr_has_entity_name = True
    _attr_name = "Heizbedarf"
    _attr_icon = "mdi:radiator"

    def __init__(self, coordinator: RoomThermalCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_heat_demand"
        self._attr_device_info = _room_device_info(coordinator, entry)

    @property
    def is_on(self) -> bool:
        return bool((self.coordinator.data or {}).get("heat_demand"))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data or {}
        target = data.get("control_target")
        if target is None:
            target = data.get("shadow_target")
        return {
            "target": target,
            "temperature": data.get("temp"),
        }


class HouseHeatDemandBinarySensor(BinarySensorEntity):
    """Aggregate: at least one room currently needs heat."""

    _attr_has_entity_name = True
    _attr_name = "Heizbedarf"
    _attr_icon = "mdi:radiator"

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self._attr_unique_id = f"{entry.entry_id}_heat_demand"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=NAME,
            manufacturer=NAME,
            model="Haus-Aggregat",
            entry_type=DeviceEntryType.SERVICE,
        )

    def _room_coordinators(self) -> list[RoomThermalCoordinator]:
        return [
            coordinator
            for coordinator in self.hass.data.get(DOMAIN, {}).values()
            if isinstance(coordinator, RoomThermalCoordinator)
        ]

    @property
    def is_on(self) -> bool:
        return any(
            bool((coordinator.data or {}).get("heat_demand"))
            for coordinator in self._room_coordinators()
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        rooms = [
            coordinator.room_name
            for coordinator in self._room_coordinators()
            if (coordinator.data or {}).get("heat_demand")
        ]
        return {"rooms": sorted(rooms)}

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            self.hass.bus.async_listen(
                f"{DOMAIN}_demand_changed", self._handle_demand_event
            )
        )

    @callback
    def _handle_demand_event(self, event: Any) -> None:
        self.async_write_ha_state()


class HousePlantDeviationBinarySensor(
    CoordinatorEntity[HousePlantCoordinator], BinarySensorEntity
):
    """Read-only: the plant model deviates from the actual boiler/pump state."""

    _attr_has_entity_name = True
    _attr_name = "Anlagenabweichung"
    _attr_icon = "mdi:alert-circle-outline"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(
        self, coordinator: HousePlantCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_plant_deviation"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=NAME,
            manufacturer=NAME,
            model="Haus-Aggregat",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def is_on(self) -> bool:
        return (self.coordinator.data or {}).get("state") == STATE_DEVIATION

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data or {}
        return {
            "deviations": list(data.get("deviations") or []),
            "boiler_expected_mode": data.get("boiler_expected_mode"),
            "boiler_actual_mode": data.get("boiler_actual_mode"),
            "boiler_expected_target": data.get("boiler_expected_target"),
            "boiler_actual_target": data.get("boiler_actual_target"),
            "pump_expected": data.get("pump_expected"),
            "pump_actual": data.get("pump_actual"),
        }


class HousePresenceBinarySensor(
    CoordinatorEntity[HousePresenceCoordinator], BinarySensorEntity
):
    """Read-only face of the calendar presence snapshot (shadow mode)."""

    _attr_has_entity_name = True
    _attr_name = "Abwesenheit"
    _attr_icon = "mdi:account-off"

    def __init__(
        self, coordinator: HousePresenceCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_house_absent"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=NAME,
            manufacturer=NAME,
            model="Haus-Aggregat",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def is_on(self) -> bool:
        return bool((self.coordinator.data or {}).get("house_absent"))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data or {}
        return {
            "persons": data.get("persons", {}),
            "school_holiday": bool(data.get("school_holiday", False)),
            "calendar_entity": data.get("calendar_entity"),
            "configured_persons": list(data.get("configured_persons") or []),
            "adults": list(data.get("adults") or []),
            "desired_house_mode": data.get("desired_house_mode"),
            "fallback_mode": data.get("fallback_mode"),
            "mode_source": data.get("mode_source"),
            "ferien_active": bool(data.get("ferien_active", False)),
            "next_events": list(data.get("next_events") or []),
            "calendar_ok": bool(data.get("calendar_ok", False)),
            "haus_modus": data.get("haus_modus", DEFAULT_HAUS_MODUS),
            "expected_abwesend": bool(data.get("expected_abwesend", False)),
            "house_absent_matches_haus_modus": bool(
                data.get("house_absent_matches_haus_modus", False)
            ),
        }
