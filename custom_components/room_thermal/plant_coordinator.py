"""House plant coordinator: read-only model plus opt-in plant control (v0.11.0).

Reads hass.states and room_thermal coordinator data. Active writes happen only
while the house master switch is ON, the manual override is OFF and all safety
gates pass. While OFF the legacy automations stay the only writers.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta, timezone
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    CONF_OUTDOOR_SENSOR,
    DEFAULT_PLANT_FROST_THRESHOLD,
    DOMAIN,
    LEGACY_PLANT_AUTOMATIONS,
    PLANT_PUMP_MIN_OFF_SECONDS,
    PLANT_PUMP_MIN_ON_SECONDS,
    PLANT_WRITE_MIN_INTERVAL_SECONDS,
)
from .coordinator import RoomThermalCoordinator
from .plant_control import STATUS_WRITE, plan_plant_control
from .plant_model import evaluate_plant, plant_settings

_LOGGER = logging.getLogger(__name__)

PLANT_UPDATE_INTERVAL = timedelta(minutes=5)
CONTROL_STORAGE_VERSION = 1


def plant_data_key(entry_id: str) -> str:
    """Key under hass.data[DOMAIN] holding the house plant coordinator."""
    return f"{entry_id}_plant"


def _plant_control_store_key(entry_id: str) -> str:
    """Storage key for the persisted house plant control state."""
    return f"{DOMAIN}.{entry_id}.plant_control"


def _state_value(hass: HomeAssistant, entity_id: str) -> str | None:
    state = hass.states.get(entity_id)
    if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None
    return state.state


def _state_float(hass: HomeAssistant, entity_id: str | None) -> float | None:
    if not entity_id:
        return None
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
    """Computes expected boiler/pump values and applies them when opted in."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN} plant",
            update_interval=PLANT_UPDATE_INTERVAL,
        )
        self._control_store: Store = Store(
            hass, CONTROL_STORAGE_VERSION, _plant_control_store_key(entry.entry_id)
        )
        self._control_enabled = False
        self._manual_override = False
        self._paused_automations: set[str] = set()
        self._last_write_ts: dict[str, float] = {}
        self._last_pump_change_ts: float | None = None
        self._control_last_write: str | None = None
        self._control_last_target: Any = None
        self._control_last_message: str | None = None
        self._control_last_action: str | None = None
        self._control_blocked: str | None = None
        self._control_boiler_status: str | None = None
        self._control_boiler_reason: str | None = None
        self._control_pump_status: str | None = None
        self._control_pump_reason: str | None = None
        self._control_tick_handle: Any = None
        self._control_lock = asyncio.Lock()
        self.data = self._compute()

    # ------------------------------------------------------------------
    # configuration / persistence
    # ------------------------------------------------------------------
    def _config(self) -> dict[str, Any]:
        return {**self.entry.data, **self.entry.options}

    @property
    def control_enabled(self) -> bool:
        return self._control_enabled

    @property
    def manual_override(self) -> bool:
        return self._manual_override

    def _store_payload(self) -> dict[str, Any]:
        return {
            "control_enabled": self._control_enabled,
            "manual_override": self._manual_override,
            "paused_automations": sorted(self._paused_automations),
            "last_writes": dict(self._last_write_ts),
            "last_write": self._control_last_write,
            "last_target": self._control_last_target,
            "last_message": self._control_last_message,
            "last_action": self._control_last_action,
        }

    def _save_control(self) -> None:
        self._control_store.async_delay_save(self._store_payload, 5)

    async def async_load(self) -> None:
        """Load persisted control state; tolerate missing or corrupt data."""
        try:
            stored = await self._control_store.async_load()
        except Exception:  # noqa: BLE001 - never block setup because of old data
            _LOGGER.exception("Anlagenregelung Zustand konnte nicht geladen werden")
            return
        if not isinstance(stored, dict):
            return
        self._control_enabled = bool(stored.get("control_enabled", False))
        self._manual_override = bool(stored.get("manual_override", False))
        raw_paused = stored.get("paused_automations")
        if isinstance(raw_paused, list):
            self._paused_automations = {
                str(item)
                for item in raw_paused
                if str(item) in LEGACY_PLANT_AUTOMATIONS
            }
        raw_last = stored.get("last_writes")
        if isinstance(raw_last, dict):
            for key, value in raw_last.items():
                try:
                    self._last_write_ts[str(key)] = float(value)
                except (TypeError, ValueError):
                    continue
        self._control_last_write = stored.get("last_write")
        self._control_last_target = stored.get("last_target")
        self._control_last_message = stored.get("last_message")
        self._control_last_action = stored.get("last_action")

    async def async_start(self) -> None:
        """Bring legacy automations in line with the persisted control flag."""
        async with self._control_lock:
            if self._control_enabled:
                await self._async_pause_legacy_automations()
            else:
                await self._async_restore_legacy_automations()
            self._save_control()

    async def async_shutdown(self) -> None:
        """Restore paused legacy automations when the entry unloads."""
        self._cancel_control_tick()
        try:
            async with self._control_lock:
                await self._async_restore_legacy_automations()
                await self._control_store.async_save(self._store_payload())
        except Exception:  # noqa: BLE001 - unload must always complete
            _LOGGER.exception("Anlagenregelung Shutdown fehlgeschlagen")

    # ------------------------------------------------------------------
    # read-only model data
    # ------------------------------------------------------------------
    def _room_coordinators(self) -> list[RoomThermalCoordinator]:
        return [
            coordinator
            for coordinator in self.hass.data.get(DOMAIN, {}).values()
            if isinstance(coordinator, RoomThermalCoordinator)
        ]

    def _demand_rooms(self) -> tuple[list[str], list[str]]:
        rooms = self._room_coordinators()
        heat = [
            coordinator.room_name
            for coordinator in rooms
            if (coordinator.data or {}).get("heat_demand")
        ]
        boost = [
            coordinator.room_name
            for coordinator in rooms
            if (coordinator.data or {}).get("boost_active")
        ]
        return heat, boost

    def control_attributes(self) -> dict[str, Any]:
        return {
            "control_enabled": self._control_enabled,
            "manual_override": self._manual_override,
            "legacy_automations_paused": bool(self._paused_automations),
            "paused_automations": sorted(self._paused_automations),
            "control_blocked": self._control_blocked,
            "control_last_write": self._control_last_write,
            "control_last_target": self._control_last_target,
            "control_last_message": self._control_last_message,
            "control_last_action": self._control_last_action,
            "control_boiler_status": self._control_boiler_status,
            "control_boiler_reason": self._control_boiler_reason,
            "control_pump_status": self._control_pump_status,
            "control_pump_reason": self._control_pump_reason,
            "control_frost_threshold": DEFAULT_PLANT_FROST_THRESHOLD,
        }

    def _compute(self) -> dict[str, Any]:
        settings = plant_settings(self._config())
        heat_demand_rooms, boost_rooms = self._demand_rooms()
        boiler_state = _state_value(self.hass, settings["boiler_climate"])
        hydraulic_state = _state_value(self.hass, settings["hydraulic_sensor"])
        snapshot = evaluate_plant(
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
        snapshot.update(self.control_attributes())
        return snapshot

    # ------------------------------------------------------------------
    # legacy automation coordination
    # ------------------------------------------------------------------
    def _legacy_automations_on(self) -> list[str]:
        active: list[str] = []
        for entity_id in LEGACY_PLANT_AUTOMATIONS:
            state = self.hass.states.get(entity_id)
            if state is not None and state.state == STATE_ON:
                active.append(entity_id)
        return active

    async def _async_pause_legacy_automations(self) -> None:
        """Turn off legacy plant automations that are ON; remember them."""
        changed: list[str] = []
        for entity_id in LEGACY_PLANT_AUTOMATIONS:
            state = self.hass.states.get(entity_id)
            if state is None or state.state != STATE_ON:
                continue
            try:
                await self.hass.services.async_call(
                    "automation",
                    "turn_off",
                    {"entity_id": entity_id},
                    blocking=True,
                )
            except Exception as err:  # noqa: BLE001 - keep the rest usable
                self._control_last_message = f"{entity_id}: {err}"
                _LOGGER.warning(
                    "Anlagenregelung: Legacy-Automation %s konnte nicht pausiert werden: %s",
                    entity_id,
                    err,
                )
                continue
            self._paused_automations.add(entity_id)
            changed.append(entity_id)
        if changed:
            self._control_last_action = "legacy paused"
            self._control_last_message = f"paused {', '.join(changed)}"
            _LOGGER.info(
                "Anlagenregelung: Legacy-Automationen pausiert: %s",
                ", ".join(changed),
            )
            self._save_control()

    async def _async_restore_legacy_automations(self) -> None:
        """Restore only automations that room_thermal turned off earlier."""
        if not self._paused_automations:
            return
        restored: list[str] = []
        changed = False
        for entity_id in sorted(self._paused_automations):
            state = self.hass.states.get(entity_id)
            if state is not None and state.state == STATE_ON:
                self._paused_automations.discard(entity_id)
                changed = True
                continue
            try:
                await self.hass.services.async_call(
                    "automation",
                    "turn_on",
                    {"entity_id": entity_id},
                    blocking=True,
                )
            except Exception as err:  # noqa: BLE001 - keep the rest usable
                self._control_last_message = f"{entity_id}: {err}"
                _LOGGER.warning(
                    "Anlagenregelung: Legacy-Automation %s konnte nicht wiederhergestellt werden: %s",
                    entity_id,
                    err,
                )
                continue
            self._paused_automations.discard(entity_id)
            restored.append(entity_id)
            changed = True
        if restored or changed:
            if restored:
                self._control_last_action = "legacy restored"
                self._control_last_message = f"restored {', '.join(restored)}"
                _LOGGER.info(
                    "Anlagenregelung: Legacy-Automationen wiederhergestellt: %s",
                    ", ".join(restored),
                )
            self._save_control()

    async def _async_ensure_legacy_paused(self) -> bool:
        """Pause legacy writers while active control is enabled."""
        if not self._control_enabled:
            return True
        if self._legacy_automations_on():
            await self._async_pause_legacy_automations()
        return not self._legacy_automations_on()

    # ------------------------------------------------------------------
    # switches
    # ------------------------------------------------------------------
    async def async_set_control_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        self._cancel_control_tick()
        async with self._control_lock:
            self._control_enabled = enabled
            if enabled:
                await self._async_pause_legacy_automations()
            else:
                await self._async_restore_legacy_automations()
            self._save_control()
        await self._async_control_refresh()

    async def async_set_manual_override(self, enabled: bool) -> None:
        """Pause active control without restoring legacy automations."""
        enabled = bool(enabled)
        self._cancel_control_tick()
        async with self._control_lock:
            self._manual_override = enabled
            self._save_control()
        await self._async_control_refresh()

    # ------------------------------------------------------------------
    # control tick
    # ------------------------------------------------------------------
    def _control_observations(self, settings: dict[str, Any]) -> dict[str, Any]:
        boiler_state = _state_value(self.hass, settings["boiler_climate"])
        pump_state = _state_value(self.hass, settings["pump_switch"])
        hydraulic_state = _state_value(self.hass, settings["hydraulic_sensor"])
        outdoor_entity = self._config().get(CONF_OUTDOOR_SENSOR)
        return {
            "boiler_available": boiler_state is not None,
            "boiler_actual_mode": boiler_state,
            "boiler_actual_target": _climate_target(
                self.hass, settings["boiler_climate"]
            ),
            "pump_available": pump_state in ("on", "off"),
            "pump_actual_state": pump_state,
            "hydraulic_available": hydraulic_state in ("on", "off"),
            "hydraulic_open": hydraulic_state == STATE_ON,
            "flow_temperature": _state_float(self.hass, settings["flow_sensor"]),
            "ww_temperature": _state_float(self.hass, settings["ww_sensor"]),
            "outdoor_temperature": _state_float(
                self.hass, str(outdoor_entity) if outdoor_entity else None
            ),
        }

    def _pump_change_ts(self, entity_id: str) -> float | None:
        state = self.hass.states.get(entity_id)
        ts: float | None = None
        if state is not None:
            changed = getattr(state, "last_changed", None) or getattr(
                state, "last_updated", None
            )
            if changed is not None:
                if changed.tzinfo is None:
                    changed = changed.replace(tzinfo=timezone.utc)
                ts = changed.timestamp()
        if self._last_pump_change_ts is not None and (
            ts is None or self._last_pump_change_ts > ts
        ):
            ts = self._last_pump_change_ts
        return ts

    async def _async_apply_control(self) -> None:
        async with self._control_lock:
            settings = plant_settings(self._config())
            heat_demand_rooms, _boost_rooms = self._demand_rooms()
            observations = self._control_observations(settings)
            now_ts = dt_util.utcnow().timestamp()
            plan = plan_plant_control(
                enabled=self._control_enabled,
                manual_override=self._manual_override,
                demand=bool(heat_demand_rooms),
                settings=settings,
                boiler_available=observations["boiler_available"],
                boiler_actual_mode=observations["boiler_actual_mode"],
                boiler_actual_target=observations["boiler_actual_target"],
                pump_available=observations["pump_available"],
                pump_actual_state=observations["pump_actual_state"],
                hydraulic_available=observations["hydraulic_available"],
                hydraulic_open=observations["hydraulic_open"],
                flow_temperature=observations["flow_temperature"],
                ww_temperature=observations["ww_temperature"],
                outdoor_temperature=observations["outdoor_temperature"],
                now_ts=now_ts,
                last_boiler_write_ts=self._last_write_ts.get(
                    settings["boiler_climate"]
                ),
                last_pump_write_ts=self._last_write_ts.get(settings["pump_switch"]),
                last_pump_change_ts=self._pump_change_ts(settings["pump_switch"]),
            )
            boiler_decision = plan["boiler"]
            pump_decision = plan["pump"]
            self._control_boiler_status = boiler_decision.get("status")
            self._control_boiler_reason = boiler_decision.get("reason")
            self._control_pump_status = pump_decision.get("status")
            self._control_pump_reason = pump_decision.get("reason")
            legacy_ok = await self._async_ensure_legacy_paused()
            self._control_blocked = (
                "legacy_automation_active" if not legacy_ok else plan["blocked"]
            )
            if not legacy_ok:
                return
            local_now = dt_util.now()
            await self._async_execute_boiler(
                boiler_decision, settings, now_ts, local_now
            )
            await self._async_execute_pump(pump_decision, settings, now_ts, local_now)

    async def _async_execute_boiler(
        self,
        decision: dict[str, Any],
        settings: dict[str, Any],
        now_ts: float,
        local_now: Any,
    ) -> None:
        if decision.get("status") != STATUS_WRITE:
            return
        entity_id = settings["boiler_climate"]
        mode = decision["mode"]
        target = decision["target"]
        try:
            if decision.get("write_mode"):
                await self.hass.services.async_call(
                    "climate",
                    "set_hvac_mode",
                    {"entity_id": entity_id, "hvac_mode": mode},
                    blocking=True,
                )
            if (
                decision.get("write_target")
                and mode == "auto"
                and target is not None
            ):
                await self.hass.services.async_call(
                    "climate",
                    "set_temperature",
                    {"entity_id": entity_id, "temperature": float(target)},
                    blocking=True,
                )
        except Exception as err:  # noqa: BLE001 - never fail the update on a write error
            self._control_blocked = "write_error"
            self._control_last_message = f"{entity_id}: {err}"
            # Treat the failed attempt like a write for the per-entity cooldown.
            self._last_write_ts[entity_id] = now_ts
            self._save_control()
            _LOGGER.warning(
                "Anlagenregelung: Kessel %s schreiben fehlgeschlagen: %s",
                entity_id,
                err,
            )
            return
        self._last_write_ts[entity_id] = now_ts
        self._control_last_write = local_now.isoformat(timespec="seconds")
        self._control_last_target = target if mode == "auto" else None
        target_text = f" {float(target):g}" if target is not None else ""
        self._control_last_action = f"boiler -> {mode}{target_text}"
        self._control_last_message = f"{entity_id} -> {mode}{target_text}"
        self._save_control()
        _LOGGER.info(
            "Anlagenregelung: Kessel %s -> %s%s (%s)",
            entity_id,
            mode,
            target_text,
            decision.get("reason"),
        )

    async def _async_execute_pump(
        self,
        decision: dict[str, Any],
        settings: dict[str, Any],
        now_ts: float,
        local_now: Any,
    ) -> None:
        if decision.get("status") != STATUS_WRITE:
            return
        entity_id = settings["pump_switch"]
        desired = decision["state"]
        service = "turn_on" if desired == "on" else "turn_off"
        try:
            await self.hass.services.async_call(
                "switch", service, {"entity_id": entity_id}, blocking=True
            )
        except Exception as err:  # noqa: BLE001 - never fail the update on a write error
            self._control_blocked = "write_error"
            self._control_last_message = f"{entity_id}: {err}"
            # Treat the failed attempt like a write for the per-entity cooldown.
            self._last_write_ts[entity_id] = now_ts
            self._save_control()
            _LOGGER.warning(
                "Anlagenregelung: Pumpe %s schalten fehlgeschlagen: %s",
                entity_id,
                err,
            )
            return
        self._last_write_ts[entity_id] = now_ts
        self._last_pump_change_ts = now_ts
        self._control_last_write = local_now.isoformat(timespec="seconds")
        self._control_last_target = desired
        self._control_last_action = f"pump -> {desired}"
        self._control_last_message = f"{entity_id} -> {desired}"
        self._save_control()
        _LOGGER.info(
            "Anlagenregelung: Pumpe %s -> %s (%s)",
            entity_id,
            desired,
            decision.get("reason"),
        )

    async def _async_control_refresh(self) -> None:
        try:
            await self._async_apply_control()
        except Exception:  # noqa: BLE001 - keep the coordinator alive
            self._control_blocked = "control_error"
            _LOGGER.exception("Anlagenregelung: Steuerlauf fehlgeschlagen")
        self.async_set_updated_data(self._compute())

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            await self._async_apply_control()
        except Exception:  # noqa: BLE001 - keep the coordinator alive
            self._control_blocked = "control_error"
            _LOGGER.exception("Anlagenregelung: Steuerlauf fehlgeschlagen")
        return self._compute()

    def _cancel_control_tick(self) -> None:
        if self._control_tick_handle is not None:
            try:
                self._control_tick_handle()
            except Exception:  # noqa: BLE001 - cancel is best effort
                pass
            self._control_tick_handle = None

    @callback
    def _schedule_control_tick(self, delay: float = 2.0) -> None:
        if not (self._control_enabled and not self._manual_override):
            return
        if self._control_tick_handle is not None:
            return

        @callback
        def _run(_now: Any) -> None:
            self._control_tick_handle = None
            self.hass.async_create_task(self._async_control_refresh())

        self._control_tick_handle = async_call_later(self.hass, delay, _run)

    def async_setup_listeners(self) -> Any:
        """Refresh on dependency changes and schedule debounced control ticks."""
        settings = plant_settings(self._config())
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
                f"{DOMAIN}_demand_changed", self._handle_demand_change
            ),
        ]

        def _unsub() -> None:
            self._cancel_control_tick()
            for unsub in unsubs:
                unsub()

        return _unsub

    @callback
    def _handle_dependency_change(self, event: Any) -> None:
        self.async_set_updated_data(self._compute())
        self._schedule_control_tick()

    @callback
    def _handle_demand_change(self, event: Any) -> None:
        self.async_set_updated_data(self._compute())
        self._schedule_control_tick()
