"""Virtual climate entity per room (shadow target, optional TRV control)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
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
    async_add_entities([RoomThermalClimate(coordinator, entry)])


class RoomThermalClimate(CoordinatorEntity[RoomThermalCoordinator], ClimateEntity):
    """Read-only virtual thermostat; changing it only changes shadow setpoints."""

    _attr_has_entity_name = True
    _attr_name = "Thermik"
    _attr_temperature_unit = "°C"
    _attr_target_temperature_step = 0.5
    _attr_min_temp = 5
    _attr_max_temp = 30
    _attr_hvac_modes = [HVACMode.HEAT]
    _attr_preset_modes = ["comfort", "eco", "boost"]
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE | ClimateEntityFeature.PRESET_MODE
    )

    def __init__(self, coordinator: RoomThermalCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_climate"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=coordinator.room_name,
            manufacturer="Raum-Thermik",
            model="Thermisches Lernmodell",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def _data(self) -> dict[str, Any]:
        return self.coordinator.data or {}

    @property
    def current_temperature(self) -> float | None:
        return self._data.get("temp")

    @property
    def target_temperature(self) -> float | None:
        return self._data.get("shadow_target")

    @property
    def hvac_mode(self) -> HVACMode:
        return HVACMode.HEAT

    @property
    def hvac_action(self) -> HVACAction:
        return HVACAction.HEATING if self._data.get("heating_flag") else HVACAction.IDLE

    @property
    def preset_mode(self) -> str | None:
        mode = self._data.get("effective_mode")
        return mode if mode in ("comfort", "eco", "boost") else None

    async def async_set_temperature(self, **kwargs: Any) -> None:
        value = kwargs.get("temperature")
        if value is not None:
            await self.coordinator.async_set_active_temperature(float(value))

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        if preset_mode == "boost":
            await self.coordinator.async_boost_start()
        elif preset_mode in ("comfort", "eco"):
            await self.coordinator.async_set_override(preset_mode)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        d = self._data
        return {
            "control_active": d.get("control_active", False),
            "shadow_mode": d.get("shadow_mode", True),
            "comfort_window_active": d.get("comfort_window_active"),
            "preheat_active": d.get("preheat_active"),
            "control_target": d.get("control_target"),
            "next_comfort_start_min": d.get("next_comfort_start_min"),
            "effective_mode": d.get("effective_mode"),
            "comfort_temp": d.get("comfort_temp"),
            "eco_temp": d.get("eco_temp"),
            "override_mode": d.get("override_mode"),
            "override_until": d.get("override_until"),
            "boost_active": d.get("boost_active"),
            "boost_remaining_min": d.get("boost_remaining_min"),
            "valve_position": d.get("valve_position"),
            "health": d.get("health"),
            "health_reasons": d.get("health_reasons"),
            "presence_shadow_mode": d.get("presence_shadow_mode"),
            "presence_shadow_target": d.get("presence_shadow_target"),
            "shadow_reason": d.get("shadow_reason"),
            "room_person_absent": d.get("room_person_absent"),
            "presence_person": d.get("presence_person"),
            "house_absent": d.get("house_absent"),
            "haus_modus": d.get("haus_modus"),
            "absent_temp": d.get("absent_temp"),
            "night_temp": d.get("night_temp"),
        }
