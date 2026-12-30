"""Sensors exposing learned thermal values for one room."""
from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_KIND, CONF_KIND_HOUSE, DOMAIN, NAME
from .coordinator import RoomThermalCoordinator
from .plant_coordinator import HousePlantCoordinator, plant_data_key
from .plant_model import STATE_DEVIATION, STATE_OK
from .savings_coordinator import HouseSavingsCoordinator, savings_data_key

SENSORS: tuple[SensorEntityDescription, ...] = (
    SensorEntityDescription(
        key="health",
        name="Sensorik",
        device_class=SensorDeviceClass.ENUM,
        options=["green", "yellow", "red"],
        icon="mdi:traffic-light",
    ),
    SensorEntityDescription(
        key="phase",
        translation_key="phase",
        device_class=SensorDeviceClass.ENUM,
        options=["heating", "cooling", "holding", "unknown"],
        icon="mdi:radiator",
    ),
    SensorEntityDescription(
        key="temp",
        translation_key="temp",
        native_unit_of_measurement="°C",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        icon="mdi:thermometer",
    ),
    SensorEntityDescription(
        key="heat_rate",
        translation_key="heat_rate",
        native_unit_of_measurement="K/h",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        icon="mdi:trending-up",
    ),
    SensorEntityDescription(
        key="cool_rate",
        translation_key="cool_rate",
        native_unit_of_measurement="K/h",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        icon="mdi:trending-down",
    ),
    SensorEntityDescription(
        key="tau_h",
        translation_key="tau_h",
        native_unit_of_measurement=UnitOfTime.HOURS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        icon="mdi:chart-bell-curve",
    ),
    SensorEntityDescription(
        key="remaining_to_target_min",
        translation_key="remaining_to_target",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        icon="mdi:timer-sand",
    ),
    SensorEntityDescription(
        key="lead_time_min",
        translation_key="lead_time",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        icon="mdi:clock-start",
    ),
    SensorEntityDescription(
        key="cool_time_to_eco_min",
        translation_key="cool_time_to_eco",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        icon="mdi:snowflake-clock",
    ),
    SensorEntityDescription(
        key="last_warmup_min",
        translation_key="last_warmup",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        device_class=SensorDeviceClass.DURATION,
        suggested_display_precision=0,
        icon="mdi:fire-alert",
    ),
    SensorEntityDescription(
        key="last_cooldown_min",
        translation_key="last_cooldown",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        device_class=SensorDeviceClass.DURATION,
        suggested_display_precision=0,
        icon="mdi:snowflake",
    ),
    SensorEntityDescription(
        key="bias_offset",
        translation_key="bias_offset",
        native_unit_of_measurement="K",
        suggested_display_precision=2,
        icon="mdi:tune-vertical",
    ),
    SensorEntityDescription(
        key="confidence",
        translation_key="confidence",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        icon="mdi:check-decagram",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    if entry.data.get(CONF_KIND) == CONF_KIND_HOUSE:
        entities = []
        plant = hass.data.get(DOMAIN, {}).get(plant_data_key(entry.entry_id))
        if isinstance(plant, HousePlantCoordinator):
            entities.append(PlantModelSensor(plant, entry))
        savings = hass.data.get(DOMAIN, {}).get(savings_data_key(entry.entry_id))
        if isinstance(savings, HouseSavingsCoordinator):
            entities.append(GasTrackerSensor(savings, entry))
            entities.append(SavingsSimulatorSensor(savings, entry))
        async_add_entities(entities)
        return
    coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if coordinator is None:
        return
    async_add_entities(
        RoomThermalSensor(coordinator, entry, description) for description in SENSORS
    )


class PlantModelSensor(CoordinatorEntity[HousePlantCoordinator], SensorEntity):
    """Read-only expected-vs-actual state of boiler and pump."""

    _attr_has_entity_name = True
    _attr_name = "Anlagenmodell"
    _attr_icon = "mdi:factory"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [STATE_OK, STATE_DEVIATION]

    def __init__(
        self, coordinator: HousePlantCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_plant_model"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=NAME,
            manufacturer=NAME,
            model="Haus-Aggregat",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def native_value(self) -> Any:
        data = self.coordinator.data or {}
        return data.get("state", STATE_DEVIATION)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = dict(self.coordinator.data or {})
        data.pop("state", None)
        return data


class GasTrackerSensor(CoordinatorEntity[HouseSavingsCoordinator], SensorEntity):
    """Read-only gas tracker (gas only, no pump electricity)."""

    _attr_has_entity_name = True
    _attr_name = "Gas-Tracker"
    _attr_icon = "mdi:fire"
    _attr_native_unit_of_measurement = "m³"
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator: HouseSavingsCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_gas_tracker"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=NAME,
            manufacturer=NAME,
            model="Haus-Aggregat",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def native_value(self) -> Any:
        data = self.coordinator.data or {}
        return data.get("today_m3")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = dict(self.coordinator.data or {})
        data.pop("today_m3", None)
        return data


class SavingsSimulatorSensor(CoordinatorEntity[HouseSavingsCoordinator], SensorEntity):
    """Read-only what-if savings simulator; no switches, no writes."""

    _attr_has_entity_name = True
    _attr_name = "Spar-Simulator"
    _attr_icon = "mdi:calculator-variant"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["model", "fallback_document", "unavailable"]

    def __init__(self, coordinator: HouseSavingsCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_savings_simulator"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=NAME,
            manufacturer=NAME,
            model="Haus-Aggregat",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def native_value(self) -> Any:
        data = self.coordinator.data or {}
        sim = data.get("simulator") or {}
        return sim.get("source", "unavailable")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data or {}
        sim = data.get("simulator") or {}
        return {
            "model": sim.get("model"),
            "backtest": sim.get("backtest"),
            "scenarios": sim.get("scenarios", []),
            "disclaimers": sim.get("disclaimers", []),
            "assumptions": sim.get("assumptions", []),
            "non_quantifiable": sim.get("non_quantifiable", []),
            "data_days": sim.get("data_days", 0),
            "data_basis_ok": sim.get("data_basis_ok", False),
            "available": sim.get("available", False),
            "confidence": sim.get("confidence"),
            "baseline_m3_per_day": sim.get("baseline_m3_per_day"),
            "gas_kwh_per_m3": sim.get("gas_kwh_per_m3"),
            "gas_price_eur_per_kwh": sim.get("gas_price_eur_per_kwh"),
            "cost_configured": sim.get("cost_configured", False),
            "message": sim.get("message"),
        }


class RoomThermalSensor(CoordinatorEntity[RoomThermalCoordinator], SensorEntity):
    """One learned value of a room."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: RoomThermalCoordinator,
        entry: ConfigEntry,
        description: SensorEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=coordinator.room_name,
            manufacturer="Raum-Thermik",
            model="Thermisches Lernmodell",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def native_value(self) -> Any:
        data = self.coordinator.data or {}
        value = data.get(self.entity_description.key)
        if self.entity_description.key == "confidence" and value is not None:
            return round(float(value) * 100)
        return value

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data or {}
        return {
            "target_temperature": data.get("target"),
            "eco_target": data.get("eco_target"),
            "outdoor_temperature": data.get("outdoor"),
            "outdoor_bin": data.get("outdoor_bin"),
            "phase": data.get("phase"),
            "heat_samples": data.get("heat_n"),
            "cool_samples": data.get("cool_n"),
            "temperature_source": data.get("temperature_source"),
            "sensor_stale": data.get("sensor_stale"),
            "sensor_bias_mode": data.get("sensor_bias_mode"),
            "climate_count": data.get("climate_count"),
            "bias_offset": data.get("bias_offset"),
            "bias_samples": data.get("bias_n"),
            "reference_temperature": data.get("reference_value"),
            "reference_age_min": data.get("reference_age_min"),
            "cycles_qualified": data.get("cycles_qualified"),
            "cycles_total": data.get("cycles_total"),
            "cycles_avg_coverage": data.get("cycles_avg_coverage"),
            "cycle_outdoor_bins": data.get("cycle_outdoor_bins"),
            "health": data.get("health"),
            "health_reasons": data.get("health_reasons"),
            "effective_mode": data.get("effective_mode"),
            "shadow_target": data.get("shadow_target"),
            "control_active": data.get("control_active"),
            "shadow_mode": data.get("shadow_mode"),
            "boost_active": data.get("boost_active"),
            "boost_remaining_min": data.get("boost_remaining_min"),
        }
