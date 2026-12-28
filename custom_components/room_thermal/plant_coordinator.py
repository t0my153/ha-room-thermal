"""Read-only coordinator for the house plant model (v0.10.0).

Reads hass.states and room_thermal coordinator data only. Never calls services
and never writes heating entities.
"""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import DOMAIN
from .coordinator import RoomThermalCoordinator
from .plant_model import evaluate_plant, plant_settings

_LOGGER = logging.getLogger(__name__)

PLANT_UPDATE_INTERVAL = timedelta(minutes=5)


def plant_data_key(entry_id: str) -> str:
    """Key under hass.data[DOMAIN] holding the house plant coordinator."""
    return f"{entry_id}_plant"


def _state_value(hass: HomeAssistant, entity_id: str) -> str | None:
    state = hass.states.get(entity_id)
    if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None
    return state.state


def _state_float(hass: HomeAssistant, entity_id: str) -> float | None:
    state = hass.states.get(entity_id)
    if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None
    try:
        return float(state.state)
    except (TypeError, ValueError):
        return None


def _climate_target(hass: HomeAssistant, entity_id: str) -> float | None:
    state = hass.states.get(entity_id)
    if state is None:
        return None
    value = (state.attributes or {}).get("temperature")
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


class HousePlantCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Computes expected boiler/pump values and compares them to actual state."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN} plant",
            update_interval=PLANT_UPDATE_INTERVAL,
        )
        self.data = self._compute()

    def _room_coordinators(self) -> list[RoomThermalCoordinator]:
        return [
            coordinator
            for coordinator in self.hass.data.get(DOMAIN, {}).values()
            if isinstance(coordinator, RoomThermalCoordinator)
        ]

    def _compute(self) -> dict[str, Any]:
        settings = plant_settings({**self.entry.data, **self.entry.options})
        rooms = self._room_coordinators()
        heat_demand_rooms = [
            coordinator.room_name
            for coordinator in rooms
            if (coordinator.data or {}).get("heat_demand")
        ]
        boost_rooms = [
            coordinator.room_name
            for coordinator in rooms
            if (coordinator.data or {}).get("boost_active")
        ]
        boiler_state = _state_value(self.hass, settings["boiler_climate"])
        hydraulic_state = _state_value(self.hass, settings["hydraulic_sensor"])
        return evaluate_plant(
            demand=bool(heat_demand_rooms),
            heat_demand_rooms=heat_demand_rooms,
            boost_rooms=boost_rooms,
            settings=settings,
            boiler_actual_mode=boiler_state,
            boiler_actual_target=_climate_target(
                self.hass, settings["boiler_climate"]
            ),
            pump_actual_state=_state_value(self.hass, settings["pump_switch"]),
            hydraulic_open=hydraulic_state == STATE_ON,
            flow_temperature=_state_float(self.hass, settings["flow_sensor"]),
            ww_temperature=_state_float(self.hass, settings["ww_sensor"]),
        )

    async def _async_update_data(self) -> dict[str, Any]:
        return self._compute()

    def async_setup_listeners(self) -> Any:
        """Refresh immediately on relevant state changes and demand events."""
        settings = plant_settings({**self.entry.data, **self.entry.options})
        entities = [
            settings["boiler_climate"],
            settings["flow_sensor"],
            settings["ww_sensor"],
            settings["pump_switch"],
            settings["hydraulic_sensor"],
        ]
        unsubs: list[Any] = [
            async_track_state_change_event(
                self.hass, entities, self._handle_dependency_change
            ),
            self.hass.bus.async_listen(
                f"{DOMAIN}_demand_changed", self._handle_dependency_change
            ),
        ]

        def _unsub() -> None:
            for unsub in unsubs:
                unsub()

        return _unsub

    @callback
    def _handle_dependency_change(self, event: Any) -> None:
        self.async_set_updated_data(self._compute())
