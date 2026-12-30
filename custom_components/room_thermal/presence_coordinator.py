"""Calendar presence and house-mode coordinator (v1.1.0, opt-in control)."""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta, timezone
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .calendar_adapter import fetch_calendar_events
from .const import (
    CONF_KIND,
    CONF_KIND_ROOM,
    CONF_PRESENCE_ADULTS,
    CONF_PRESENCE_CALENDAR,
    CONF_PRESENCE_PERSON,
    CONF_PRESENCE_PERSONS,
    CONF_ROOM_NAME,
    DOMAIN,
)
from .hessen_holidays import is_school_holiday
from .presence import (
    DEFAULT_HAUS_MODUS,
    HOUSE_MODE_ENTITY,
    evaluate_presence,
    house_mode_fields,
    normalize_haus_modus,
    parse_persons,
    resolve_room_person,
)
from .presence_schedule import (
    HOUSE_MODE_OVERRIDE_ENTITY,
    LEGACY_HOUSE_MODE_AUTOMATIONS,
    adults_absent,
    derive_adults,
    evaluate_schedule,
    fallback_house_mode,
    legacy_automation_active,
    next_events as upcoming_events,
    plan_house_mode_write,
    plan_legacy_pause,
    plan_legacy_restore,
)

_LOGGER = logging.getLogger(__name__)

PRESENCE_UPDATE_INTERVAL = timedelta(minutes=5)
CALENDAR_CONTROL_STORAGE_VERSION = 1
CALENDAR_WRITE_MIN_INTERVAL_SECONDS = 300.0
_TRACKED_CONTROL_ENTITIES = (
    HOUSE_MODE_ENTITY,
    HOUSE_MODE_OVERRIDE_ENTITY,
    *LEGACY_HOUSE_MODE_AUTOMATIONS,
)


def presence_data_key(entry_id: str) -> str:
    """Key under hass.data[DOMAIN] holding the house presence coordinator."""
    return f"{entry_id}_presence"


def _calendar_control_store_key(entry_id: str) -> str:
    return f"{DOMAIN}.{entry_id}.calendar_control"


def _empty_snapshot(
    calendar_entity: str | None,
    configured_persons: tuple[str, ...],
    adults: tuple[str, ...] = (),
    haus_modus: str = DEFAULT_HAUS_MODUS,
    now: Any = None,
) -> dict[str, Any]:
    snapshot = {
        "persons": {},
        "house_absent": False,
        "school_holiday": False,
        "ferien_active": False,
        "calendar_entity": calendar_entity,
        "configured_persons": list(configured_persons),
        "adults": list(adults),
        "desired_house_mode": None,
        "fallback_mode": fallback_house_mode(now) if now is not None else None,
        "mode_source": "calendar_unavailable",
        "next_events": [],
        "calendar_ok": False,
    }
    snapshot.update(house_mode_fields(False, haus_modus))
    return snapshot


def _current_haus_modus(hass: HomeAssistant) -> str:
    state = hass.states.get(HOUSE_MODE_ENTITY)
    return normalize_haus_modus(state.state if state is not None else None)


def _entity_on(hass: HomeAssistant, entity_id: str) -> bool:
    state = hass.states.get(entity_id)
    return state is not None and state.state == STATE_ON


class HousePresenceCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Polls the configured calendar and optionally controls haus_modus.

    All writes are gated by the persistent switch (default OFF). While OFF the
    snapshot is read-only and legacy automations stay in charge.
    """

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        config = {**entry.data, **entry.options}
        raw_calendar = config.get(CONF_PRESENCE_CALENDAR)
        calendar = str(raw_calendar).strip() if raw_calendar not in (None, "") else ""
        self.calendar_entity: str | None = calendar or None
        self.persons: tuple[str, ...] = parse_persons(
            config.get(CONF_PRESENCE_PERSONS)
        )
        self.explicit_adults: tuple[str, ...] = parse_persons(
            config.get(CONF_PRESENCE_ADULTS)
        )
        self._control_store: Store = Store(
            hass,
            CALENDAR_CONTROL_STORAGE_VERSION,
            _calendar_control_store_key(entry.entry_id),
        )
        self._calendar_control_enabled = False
        self._paused_automations: set[str] = set()
        self._calendar_last_write: str | None = None
        self._calendar_last_write_ts: float | None = None
        self._calendar_last_message: str | None = None
        self._calendar_control_blocked: str | None = None
        self._calendar_lock = asyncio.Lock()
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN} presence",
            update_interval=PRESENCE_UPDATE_INTERVAL,
        )
        self.data = _empty_snapshot(
            self.calendar_entity,
            self.persons,
            self._resolve_adults(),
            _current_haus_modus(hass),
            dt_util.now(),
        )

    # ------------------------------------------------------------------
    # configuration / persistence
    # ------------------------------------------------------------------
    @property
    def calendar_control_enabled(self) -> bool:
        return bool(self._calendar_control_enabled)

    def _resolve_adults(self) -> tuple[str, ...]:
        if self.explicit_adults:
            by_key = {person.casefold(): person for person in self.persons}
            return tuple(
                by_key.get(person.casefold(), person)
                for person in self.explicit_adults
            )
        mapped: list[str] = []
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            data = {**entry.data, **entry.options}
            if data.get(CONF_KIND) != CONF_KIND_ROOM:
                continue
            person = resolve_room_person(
                data.get(CONF_PRESENCE_PERSON),
                [data.get(CONF_ROOM_NAME), getattr(entry, "title", None)],
                self.persons,
            )
            if person:
                mapped.append(person)
        return derive_adults(self.persons, mapped)

    def _store_payload(self) -> dict[str, Any]:
        return {
            "calendar_control_enabled": self._calendar_control_enabled,
            "paused_automations": sorted(self._paused_automations),
            "last_write": self._calendar_last_write,
            "last_write_ts": self._calendar_last_write_ts,
            "last_message": self._calendar_last_message,
        }

    def _save_control(self) -> None:
        self._control_store.async_delay_save(self._store_payload, 5)

    async def async_load(self) -> None:
        """Load persisted calendar control state; tolerate missing/corrupt data."""
        try:
            stored = await self._control_store.async_load()
        except Exception:  # noqa: BLE001 - never block setup because of old data
            _LOGGER.exception("Kalendersteuerung Zustand konnte nicht geladen werden")
            return
        if not isinstance(stored, dict):
            return
        self._calendar_control_enabled = bool(
            stored.get("calendar_control_enabled", False)
        )
        raw_paused = stored.get("paused_automations")
        if isinstance(raw_paused, list):
            allowed = set(LEGACY_HOUSE_MODE_AUTOMATIONS)
            self._paused_automations = {
                str(item) for item in raw_paused if str(item) in allowed
            }
        self._calendar_last_write = stored.get("last_write")
        try:
            raw_ts = stored.get("last_write_ts")
            self._calendar_last_write_ts = (
                float(raw_ts) if raw_ts is not None else None
            )
        except (TypeError, ValueError):
            self._calendar_last_write_ts = None
        self._calendar_last_message = stored.get("last_message")

    async def async_start(self) -> None:
        """Bring the legacy house-mode automation in line with the switch."""
        async with self._calendar_lock:
            if self._calendar_control_enabled:
                ok = await self._async_pause_legacy()
                if not ok:
                    self._calendar_control_blocked = "legacy_automation_active"
            else:
                await self._async_restore_legacy()
                self._calendar_control_blocked = None
            self._save_control()

    async def async_shutdown(self) -> None:
        """Restore paused automations when the entry unloads."""
        try:
            async with self._calendar_lock:
                await self._async_restore_legacy()
                await self._control_store.async_save(self._store_payload())
        except Exception:  # noqa: BLE001 - unload must always complete
            _LOGGER.exception("Kalendersteuerung Shutdown fehlgeschlagen")

    def async_setup_listeners(self) -> Any:
        """Refresh on relevant state changes while control is enabled."""
        return async_track_state_change_event(
            self.hass, list(_TRACKED_CONTROL_ENTITIES), self._handle_control_state_change
        )

    @callback
    def _handle_control_state_change(self, event: Any) -> None:
        if not self._calendar_control_enabled:
            return
        self.hass.async_create_task(self.async_request_refresh())

    # ------------------------------------------------------------------
    # legacy automation coordination
    # ------------------------------------------------------------------
    def _legacy_states(self) -> dict[str, str | None]:
        states: dict[str, str | None] = {}
        for entity_id in LEGACY_HOUSE_MODE_AUTOMATIONS:
            state = self.hass.states.get(entity_id)
            states[entity_id] = state.state if state is not None else None
        return states

    async def _async_pause_legacy(self) -> bool:
        """Turn off legacy house-mode automations that are ON; remember them."""
        plan = plan_legacy_pause(self._legacy_states())
        changed: list[str] = []
        for entity_id in plan["pause"]:
            try:
                await self.hass.services.async_call(
                    "automation",
                    "turn_off",
                    {"entity_id": entity_id},
                    blocking=True,
                )
            except Exception as err:  # noqa: BLE001 - keep the rest usable
                self._calendar_last_message = f"{entity_id}: {err}"
                _LOGGER.warning(
                    "Kalendersteuerung: Legacy-Automation %s konnte nicht pausiert werden: %s",
                    entity_id,
                    err,
                )
                continue
            self._paused_automations.add(entity_id)
            changed.append(entity_id)
        if changed:
            self._calendar_last_message = f"paused {', '.join(changed)}"
            self._save_control()
            _LOGGER.info(
                "Kalendersteuerung: Legacy-Automationen pausiert: %s",
                ", ".join(changed),
            )
        return not legacy_automation_active(self._legacy_states())

    async def _async_restore_legacy(self) -> None:
        """Restore only automations that room_thermal turned off earlier."""
        if not self._paused_automations:
            return
        plan = plan_legacy_restore(self._paused_automations, self._legacy_states())
        changed = False
        for entity_id in plan["already_on"]:
            self._paused_automations.discard(entity_id)
            changed = True
        restored: list[str] = []
        for entity_id in plan["restore"]:
            try:
                await self.hass.services.async_call(
                    "automation",
                    "turn_on",
                    {"entity_id": entity_id},
                    blocking=True,
                )
            except Exception as err:  # noqa: BLE001 - keep the rest usable
                self._calendar_last_message = f"{entity_id}: {err}"
                _LOGGER.warning(
                    "Kalendersteuerung: Legacy-Automation %s konnte nicht wiederhergestellt werden: %s",
                    entity_id,
                    err,
                )
                continue
            self._paused_automations.discard(entity_id)
            restored.append(entity_id)
            changed = True
        if restored:
            self._calendar_last_message = f"restored {', '.join(restored)}"
            _LOGGER.info(
                "Kalendersteuerung: Legacy-Automationen wiederhergestellt: %s",
                ", ".join(restored),
            )
        if changed:
            self._save_control()

    async def _async_ensure_legacy_paused(self) -> bool:
        if not self._calendar_control_enabled:
            return True
        if legacy_automation_active(self._legacy_states()):
            await self._async_pause_legacy()
        return not legacy_automation_active(self._legacy_states())

    # ------------------------------------------------------------------
    # switches / attributes
    # ------------------------------------------------------------------
    async def async_set_calendar_control_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        async with self._calendar_lock:
            self._calendar_control_enabled = enabled
            self._calendar_control_blocked = None
            if enabled:
                ok = await self._async_pause_legacy()
                if not ok:
                    self._calendar_control_blocked = "legacy_automation_active"
            else:
                await self._async_restore_legacy()
            self._save_control()
        await self.async_request_refresh()

    def calendar_control_attributes(self) -> dict[str, Any]:
        data = self.data if isinstance(self.data, dict) else {}
        return {
            "calendar_control_enabled": self._calendar_control_enabled,
            "calendar_desired_mode": data.get("desired_house_mode"),
            "calendar_mode_source": data.get("mode_source"),
            "calendar_last_write": self._calendar_last_write,
            "calendar_last_message": self._calendar_last_message,
            "calendar_control_blocked": self._calendar_control_blocked,
            "calendar_paused_automations": sorted(self._paused_automations),
            "calendar_fallback_mode": data.get("fallback_mode"),
            "calendar_ok": bool(data.get("calendar_ok", False)),
        }

    # ------------------------------------------------------------------
    # calendar control write path
    # ------------------------------------------------------------------
    async def _async_apply_calendar_control(self, snapshot: dict[str, Any]) -> None:
        async with self._calendar_lock:
            if not self._calendar_control_enabled:
                self._calendar_control_blocked = None
                return
            if self._calendar_control_blocked in (
                "write_error",
                "legacy_automation_active",
                "calendar_unavailable",
                "invalid_mode",
            ):
                self._calendar_control_blocked = None
            legacy_ok = await self._async_ensure_legacy_paused()
            if not legacy_ok:
                self._calendar_control_blocked = "legacy_automation_active"
                self._calendar_last_message = "legacy_automation_active"
                return
            current = _current_haus_modus(self.hass)
            override_on = _entity_on(self.hass, HOUSE_MODE_OVERRIDE_ENTITY)
            now_ts = dt_util.utcnow().timestamp()
            decision = plan_house_mode_write(
                enabled=True,
                desired=snapshot.get("desired_house_mode"),
                current=current,
                override_on=override_on,
                blocked=None,
                calendar_ok=bool(snapshot.get("calendar_ok", False)),
                now_ts=now_ts,
                last_write_ts=self._calendar_last_write_ts,
                min_interval=CALENDAR_WRITE_MIN_INTERVAL_SECONDS,
            )
            if not decision["write"]:
                reason = decision.get("reason")
                if decision.get("status") == "blocked":
                    self._calendar_control_blocked = decision.get("blocked") or reason
                    self._calendar_last_message = str(reason)
                elif reason in (
                    "calendar_unavailable",
                    "override_active",
                    "cooldown",
                    "invalid_mode",
                ):
                    self._calendar_last_message = str(reason)
                return
            desired = decision["desired"]
            try:
                await self.hass.services.async_call(
                    "input_select",
                    "select_option",
                    {"entity_id": HOUSE_MODE_ENTITY, "option": desired},
                    blocking=True,
                )
            except Exception as err:  # noqa: BLE001 - never fail the update on a write error
                self._calendar_control_blocked = "write_error"
                self._calendar_last_message = f"{HOUSE_MODE_ENTITY}: {err}"
                self._calendar_last_write_ts = now_ts
                self._save_control()
                _LOGGER.warning(
                    "Kalendersteuerung: haus_modus schreiben fehlgeschlagen: %s", err
                )
                return
            self._calendar_control_blocked = None
            self._calendar_last_write_ts = now_ts
            self._calendar_last_write = dt_util.now().isoformat(timespec="seconds")
            self._calendar_last_message = f"{HOUSE_MODE_ENTITY} -> {desired}"
            self._save_control()
            _LOGGER.info(
                "Kalendersteuerung: haus_modus -> %s (%s)",
                desired,
                snapshot.get("mode_source"),
            )

    # ------------------------------------------------------------------
    # calendar snapshot
    # ------------------------------------------------------------------
    async def _async_update_data(self) -> dict[str, Any]:
        haus_modus = _current_haus_modus(self.hass)
        adults = self._resolve_adults()
        now = dt_util.now()
        if not self.calendar_entity:
            snapshot = _empty_snapshot(
                self.calendar_entity, self.persons, adults, haus_modus, now
            )
            await self._async_apply_calendar_control(snapshot)
            return snapshot
        try:
            tzinfo = now.tzinfo or timezone.utc
            events = await fetch_calendar_events(
                self.hass,
                self.calendar_entity,
                now - timedelta(days=1),
                now + timedelta(days=8),
                tzinfo,
            )
            schedule = evaluate_schedule(
                now, events, adults, holiday_check=is_school_holiday
            )
            holiday = bool(schedule["school_holiday"])
            eval_persons = parse_persons(list(self.persons) + list(adults))
            presences = evaluate_presence(
                now,
                events,
                lambda _day: holiday,
                persons=eval_persons,
            )
            persons_map = {
                presence.person: {
                    "absent": bool(presence.absent),
                    "tags": list(presence.tags),
                }
                for presence in presences.values()
            }
            house_absent = adults_absent(presences, adults)
            snapshot = {
                "persons": persons_map,
                "house_absent": bool(house_absent),
                "school_holiday": holiday,
                "ferien_active": bool(schedule["ferien_active"]),
                "calendar_entity": self.calendar_entity,
                "configured_persons": list(self.persons),
                "adults": list(adults),
                "desired_house_mode": schedule["desired_house_mode"],
                "fallback_mode": schedule["fallback_mode"],
                "mode_source": schedule["mode_source"],
                "next_events": upcoming_events(now, events, horizon_days=7),
                "calendar_ok": True,
            }
            snapshot.update(house_mode_fields(house_absent, haus_modus))
            await self._async_apply_calendar_control(snapshot)
            return snapshot
        except Exception as err:  # noqa: BLE001 - keep the sensor alive
            _LOGGER.debug(
                "Presence update failed for %s: %s", self.calendar_entity, err
            )
            snapshot = _empty_snapshot(
                self.calendar_entity, self.persons, adults, haus_modus, now
            )
            await self._async_apply_calendar_control(snapshot)
            return snapshot
