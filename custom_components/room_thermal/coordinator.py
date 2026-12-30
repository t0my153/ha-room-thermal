"""Data coordinator for one room."""
from __future__ import annotations

import asyncio
import logging
import math
from bisect import bisect_right
from datetime import datetime, timedelta, timezone
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CLIMATE_ENTITY,
    CONF_HEATER_SWITCH,
    CONF_ECO_ENTITY,
    CONF_KIND,
    CONF_KIND_HOUSE,
    CONF_OUTDOOR_SENSOR,
    CONF_SAFETY_MARGIN,
    CONF_MAX_LEAD_MIN,
    CONF_TARGET_ENTITY,
    CONF_TEMP_OFFSET,
    CONF_TEMP_SENSOR,
    CONF_VALVE_ENTITY,
    CONF_SENSOR_BIAS,
    CONF_SENSOR_MAX_AGE,
    CONF_BACKFILL_DAYS,
    CONF_INFLUX_URL,
    CONF_INFLUX_DB,
    CONF_INFLUX_USER,
    CONF_INFLUX_PASSWORD,
    CONF_SCHEDULE_WEEKDAY_START,
    CONF_SCHEDULE_WEEKDAY_END,
    CONF_SCHEDULE_WEEKEND_START,
    CONF_SCHEDULE_WEEKEND_END,
    CONF_PREHEAT_ENABLED,
    CONF_WRITE_SCRIPT,
    CONF_PRESENCE_PERSON,
    CONF_PRESENCE_PERSONS,
    DEFAULT_BACKFILL_DAYS,
    DEFAULT_SAFETY_MARGIN,
    DEFAULT_MAX_LEAD_MIN,
    DEFAULT_SENSOR_MAX_AGE_MIN,
    DEFAULT_TEMP_OFFSET,
    DEFAULT_COMFORT_TEMP,
    DEFAULT_ECO_TEMP,
    DEFAULT_SCHEDULE_WEEKDAY_START,
    DEFAULT_SCHEDULE_WEEKDAY_END,
    DEFAULT_SCHEDULE_WEEKEND_START,
    DEFAULT_SCHEDULE_WEEKEND_END,
    DEFAULT_PREHEAT_ENABLED,
    DEFAULT_PREHEAT_MIN_CONFIDENCE,
    DEFAULT_WRITE_SCRIPT,
    BOOST_DEFAULT_MIN,
    SCHEDULE_BOUNDARIES,
    TARGET_TOLERANCE,
    MIN_WRITE_INTERVAL_SECONDS,
    MIN_CONTROL_TARGET,
    MAX_CONTROL_TARGET,
    SWITCH_MIN_ON_SECONDS,
    SWITCH_MIN_OFF_SECONDS,
    DOMAIN,
    STORAGE_VERSION,
    UPDATE_INTERVAL_SECONDS,
)
from .control import (
    demand_decision,
    in_window,
    next_window_start_min,
    parse_hhmm,
    preheat_lead,
    switch_decision,
)
from .model import RoomModel
from .presence import (
    HOUSE_MODE_ENTITY,
    normalize_haus_modus,
    parse_persons,
    resolve_room_person,
    room_person_absent,
)
from .presence_coordinator import HousePresenceCoordinator
from .shadow import compute_active_target, compute_shadow_target

_LOGGER = logging.getLogger(__name__)
_UNSET = object()


def get_house_config(hass: HomeAssistant) -> dict[str, Any]:
    """Return merged house config from the single house config entry."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.data.get(CONF_KIND) == CONF_KIND_HOUSE:
            return {**entry.data, **entry.options}
    return {}


def _as_entity_list(value: Any) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, str):
        return [value]
    try:
        return [str(item) for item in value if item not in (None, "")]
    except TypeError:
        return [str(value)]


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


def _state_age_seconds(state: Any) -> float | None:
    updated = getattr(state, "last_updated", None) or getattr(state, "last_reported", None)
    if updated is None:
        return None
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=timezone.utc)
    return (dt_util.utcnow() - updated).total_seconds()


def _attr_float(state: Any, key: str) -> float | None:
    try:
        value = state.attributes.get(key)
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError, AttributeError):
        return None


def _local_cycle_key(ts: float) -> str:
    """Return the local calendar-day key for a UTC epoch timestamp."""
    utc_dt = datetime.fromtimestamp(float(ts), tz=timezone.utc)
    return dt_util.as_local(utc_dt).date().isoformat()


def _next_boundary_ts(ts: float) -> float:
    """Return the next local schedule boundary after ts."""
    local = dt_util.as_local(datetime.fromtimestamp(float(ts), tz=timezone.utc))
    minutes = local.hour * 60 + local.minute
    target = None
    for boundary in SCHEDULE_BOUNDARIES:
        if boundary > minutes:
            target = boundary
            break
    day_shift = 0
    if target is None:
        target = SCHEDULE_BOUNDARIES[0]
        day_shift = 1
    boundary_dt = local.replace(hour=target // 60, minute=target % 60, second=0, microsecond=0) + timedelta(days=day_shift)
    return boundary_dt.timestamp()


class RoomThermalCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Polls one room, feeds the pure-Python RoomModel and learns continuously."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, config: dict[str, Any]) -> None:
        self.entry = entry
        self.config = config
        self.room_name: str = config["room_name"]
        self.heater_switch: str | None = str(config.get(CONF_HEATER_SWITCH) or "").strip() or None
        raw_margin = config.get(CONF_SAFETY_MARGIN, DEFAULT_SAFETY_MARGIN)
        self.safety_margin_min = float(
            DEFAULT_SAFETY_MARGIN if raw_margin is None else raw_margin
        )
        raw_max_lead = config.get(CONF_MAX_LEAD_MIN, DEFAULT_MAX_LEAD_MIN)
        self.max_lead_min = float(
            DEFAULT_MAX_LEAD_MIN if raw_max_lead is None else raw_max_lead
        )
        self.model = RoomModel(
            safety_margin_min=self.safety_margin_min,
            max_lead_min=self.max_lead_min,
        )
        self._backfill_lock = asyncio.Lock()
        self._store: Store = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
        self._setpoint_store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.setpoints")
        self._setpoints: dict[str, Any] = {}
        self._last_writes: dict[str, dict[str, float]] = {}
        self._control_last_write: str | None = None
        self._control_last_target: float | None = None
        self._control_last_message: str | None = None
        self._demand_announced = False
        self._unsub_listeners: list[Any] = []
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN} {self.room_name}",
            update_interval=timedelta(seconds=UPDATE_INTERVAL_SECONDS),
        )
        self._setpoints = self._default_setpoints()

    def _default_setpoints(self) -> dict[str, Any]:
        comfort = DEFAULT_COMFORT_TEMP
        eco = DEFAULT_ECO_TEMP
        eco_id = self.config.get(CONF_ECO_ENTITY)
        ev = _state_float(self.hass, eco_id) if eco_id else None
        if ev is not None:
            eco = ev
        if eco_id:
            comfort_id = str(eco_id).replace("_eco_temperature", "_comfort_temperature")
            cv = _state_float(self.hass, comfort_id) if comfort_id != eco_id else None
            if cv is not None:
                comfort = cv
        return {
            "comfort_temp": round(float(comfort), 1),
            "eco_temp": round(float(eco), 1),
            "override_mode": None,
            "override_until": None,
            "boost_until": None,
            "last_house_mode": None,
            "control_enabled": False,
        }

    async def async_load(self) -> None:
        """Load persisted learning data; tolerate missing/corrupt data."""
        try:
            stored = await self._store.async_load()
            if stored:
                self.model = RoomModel.from_dict(
                    stored,
                    safety_margin_min=self.safety_margin_min,
                    max_lead_min=self.max_lead_min,
                )
        except Exception:  # noqa: BLE001 - never block setup because of old data
            _LOGGER.exception("Gespeicherte Lernwerte fuer %s konnten nicht geladen werden", self.room_name)
            self.model = RoomModel(
                safety_margin_min=self.safety_margin_min,
                max_lead_min=self.max_lead_min,
            )
        try:
            stored_points = await self._setpoint_store.async_load()
            if isinstance(stored_points, dict):
                self._setpoints.update(stored_points)
            else:
                await self._setpoint_store.async_save(self._setpoints)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Gespeicherte Sollwerte fuer %s konnten nicht geladen werden", self.room_name)

    def _save_setpoints(self) -> None:
        self._setpoint_store.async_delay_save(lambda: dict(self._setpoints), 5)

    async def async_set_comfort(self, value: float) -> None:
        self._setpoints["comfort_temp"] = round(max(5.0, min(30.0, float(value))), 1)
        self._save_setpoints()
        await self.async_request_refresh()

    async def async_set_eco(self, value: float) -> None:
        self._setpoints["eco_temp"] = round(max(5.0, min(30.0, float(value))), 1)
        self._save_setpoints()
        await self.async_request_refresh()

    async def async_set_absent(self, value: float) -> None:
        """Store the absent daytime target (active when calendar control is on)."""
        self._setpoints["absent_temp"] = round(max(5.0, min(30.0, float(value))), 1)
        self._save_setpoints()
        await self.async_request_refresh()

    async def async_set_night(self, value: float) -> None:
        """Store the night target (active when calendar control is on)."""
        self._setpoints["night_temp"] = round(max(5.0, min(30.0, float(value))), 1)
        self._save_setpoints()
        await self.async_request_refresh()

    async def async_set_control_enabled(self, enabled: bool) -> None:
        self._setpoints["control_enabled"] = bool(enabled)
        self._save_setpoints()
        await self.async_request_refresh()

    @property
    def control_enabled(self) -> bool:
        return bool(self._setpoints.get("control_enabled", False))

    def _notify_demand_changed(self) -> None:
        """Fire the demand event after the coordinator has published new data."""
        async def _notify() -> None:
            await asyncio.sleep(0)
            self.hass.bus.async_fire(f"{DOMAIN}_demand_changed")

        self.hass.async_create_task(
            _notify(), name=f"room_thermal demand event {self.entry.entry_id}"
        )

    async def _async_apply_switch(
        self,
        entity_id: str,
        turn_on: bool,
        now_ts: float,
        control_target: float | None,
        local_now: datetime,
        effective_mode: str = "unknown",
    ) -> bool:
        """Write the ceiling-heating switch; never raise into the update loop."""
        service = "turn_on" if turn_on else "turn_off"
        try:
            await self.hass.services.async_call(
                "switch", service, {"entity_id": entity_id}, blocking=True
            )
        except Exception as err:  # noqa: BLE001 - never fail the update on a write error
            self._control_last_message = f"{entity_id}: {err}"
            _LOGGER.warning(
                "room_thermal %s: Deckenheizung %s schreiben fehlgeschlagen: %s",
                self.room_name, entity_id, err,
            )
            return False
        self._last_writes[entity_id] = {"ts": now_ts, "target": control_target}
        self._control_last_write = local_now.isoformat(timespec="seconds")
        self._control_last_target = control_target
        self._control_last_message = f"{entity_id} -> {'on' if turn_on else 'off'}"
        _LOGGER.info(
            "room_thermal %s: Deckenheizung %s auf %s geschaltet (Modus %s)",
            self.room_name, entity_id, "ein" if turn_on else "aus", effective_mode,
        )
        return True

    def _degraded_switch_payload(
        self,
        reason: str,
        ref_age_min: float | None,
        local_now: datetime,
    ) -> dict[str, Any]:
        """Payload for a switch room without a usable temperature sensor."""
        now_ts = dt_util.utcnow().timestamp()
        if self._setpoints.get("heat_demand"):
            self._setpoints["heat_demand"] = False
            self._save_setpoints()
            self._notify_demand_changed()
        payload: dict[str, Any] = {
            "available": False,
            "phase": "unknown",
            "temp": None,
            "target": None,
            "eco_target": None,
            "temperature_source": "sensor",
            "sensor_stale": True,
            "reference_age_min": ref_age_min,
            "sensor_bias_mode": bool(self.config.get(CONF_SENSOR_BIAS)),
            "climate_count": 0,
            "heating_flag": False,
            "valve_position": None,
            "last_update": now_ts,
            "comfort_temp": self._setpoints.get("comfort_temp"),
            "eco_temp": self._setpoints.get("eco_temp"),
            "effective_mode": "unknown",
            "shadow_target": None,
            "override_mode": self._setpoints.get("override_mode"),
            "override_until": self._setpoints.get("override_until"),
            "boost_active": False,
            "boost_until": self._setpoints.get("boost_until"),
            "boost_remaining_min": 0.0,
            "health": "red",
            "health_reasons": [reason],
            **self._idle_control_data(),
        }
        payload["health"] = "red"
        payload["health_reasons"] = [reason]
        payload["heat_demand"] = False
        return payload

    def _parse_schedule_time(self, key: str, default: str) -> int:
        raw = self.config.get(key, default)
        try:
            return parse_hhmm(raw if raw not in (None, "") else default)
        except ValueError:
            _LOGGER.warning(
                "room_thermal %s: ungueltige Zeit %r fuer %s, nutze %s",
                self.room_name, raw, key, default,
            )
            return parse_hhmm(default)

    def schedule_minutes(self) -> dict[str, int]:
        """Return the four schedule boundaries as minutes after midnight."""
        return {
            "weekday_start": self._parse_schedule_time(CONF_SCHEDULE_WEEKDAY_START, DEFAULT_SCHEDULE_WEEKDAY_START),
            "weekday_end": self._parse_schedule_time(CONF_SCHEDULE_WEEKDAY_END, DEFAULT_SCHEDULE_WEEKDAY_END),
            "weekend_start": self._parse_schedule_time(CONF_SCHEDULE_WEEKEND_START, DEFAULT_SCHEDULE_WEEKEND_START),
            "weekend_end": self._parse_schedule_time(CONF_SCHEDULE_WEEKEND_END, DEFAULT_SCHEDULE_WEEKEND_END),
        }

    def schedule_strings(self) -> dict[str, str]:
        """Return the configured schedule boundaries as HH:MM strings."""
        return {
            "weekday_start": str(self.config.get(CONF_SCHEDULE_WEEKDAY_START) or DEFAULT_SCHEDULE_WEEKDAY_START),
            "weekday_end": str(self.config.get(CONF_SCHEDULE_WEEKDAY_END) or DEFAULT_SCHEDULE_WEEKDAY_END),
            "weekend_start": str(self.config.get(CONF_SCHEDULE_WEEKEND_START) or DEFAULT_SCHEDULE_WEEKEND_START),
            "weekend_end": str(self.config.get(CONF_SCHEDULE_WEEKEND_END) or DEFAULT_SCHEDULE_WEEKEND_END),
        }

    def async_setup_listeners(self) -> None:
        """Refresh immediately when the house mode or setpoint helpers change."""
        entity_ids: list[str] = ["input_select.haus_modus"]
        for key in (CONF_TARGET_ENTITY, CONF_ECO_ENTITY):
            entity = self.config.get(key)
            if entity and str(entity) not in entity_ids:
                entity_ids.append(str(entity))
        if entity_ids:
            self._unsub_listeners.append(
                async_track_state_change_event(self.hass, entity_ids, self._async_state_changed)
            )

    def async_unsub_listeners(self) -> None:
        """Remove all registered state listeners."""
        while self._unsub_listeners:
            unsub = self._unsub_listeners.pop()
            try:
                unsub()
            except Exception:  # noqa: BLE001 - unsub must never block unload
                pass

    async def _async_state_changed(self, event: Any) -> None:
        await self.async_request_refresh()

    async def async_set_override(self, mode: str | None) -> None:
        if mode not in ("comfort", "eco"):
            mode = None
        self._setpoints["override_mode"] = mode
        self._setpoints["override_until"] = (
            _next_boundary_ts(dt_util.utcnow().timestamp()) if mode else None
        )
        self._save_setpoints()
        await self.async_request_refresh()

    async def async_set_active_temperature(self, value: float) -> None:
        effective = (self.data or {}).get("effective_mode")
        if effective == "eco":
            await self.async_set_eco(value)
        else:
            await self.async_set_comfort(value)

    async def async_boost_start(self, minutes: float = BOOST_DEFAULT_MIN) -> None:
        now = dt_util.utcnow().timestamp()
        current = self._setpoints.get("boost_until") or now
        self._setpoints["boost_until"] = max(now, float(current)) + float(minutes) * 60.0
        self._save_setpoints()
        await self.async_request_refresh()

    async def async_boost_adjust(self, minutes: float) -> None:
        now = dt_util.utcnow().timestamp()
        current = self._setpoints.get("boost_until")
        if not current or float(current) <= now:
            if float(minutes) > 0:
                await self.async_boost_start(minutes)
            return
        new_until = float(current) + float(minutes) * 60.0
        self._setpoints["boost_until"] = new_until if new_until > now else None
        self._save_setpoints()
        await self.async_request_refresh()

    async def async_boost_cancel(self) -> None:
        self._setpoints["boost_until"] = None
        self._save_setpoints()
        await self.async_request_refresh()

    async def async_backfill_history(self, days: float | None = None, reset: bool = False) -> int:
        """Replay historical InfluxDB data, skipping incomplete reference segments."""
        async with self._backfill_lock:
            return await self._async_backfill_history_locked(days=days, reset=reset)

    async def _async_backfill_history_locked(self, days: float | None = None, reset: bool = False) -> int:
        """Backfill implementation; caller holds the backfill lock."""
        import aiohttp
        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        if days is None:
            days = self.config.get(CONF_BACKFILL_DAYS, DEFAULT_BACKFILL_DAYS)
        try:
            days = float(days)
        except (TypeError, ValueError):
            days = float(DEFAULT_BACKFILL_DAYS)
        if not math.isfinite(days):
            days = float(DEFAULT_BACKFILL_DAYS)
        days = min(days, 180.0)
        if days <= 0:
            if reset:
                self.model.reset_learning()
                await self._store.async_save(self.model.to_dict())
                _LOGGER.info(
                    "room_thermal Lernen fuer %s zurueckgesetzt (Backfill deaktiviert)",
                    self.room_name,
                )
            return 0

        house = get_house_config(self.hass)
        url = house.get(CONF_INFLUX_URL)
        db = house.get(CONF_INFLUX_DB)
        if not url or not db:
            _LOGGER.warning("room_thermal Backfill: InfluxDB ist nicht konfiguriert")
            return 0
        climate_ids = _as_entity_list(self.config.get(CONF_CLIMATE_ENTITY))
        if not climate_ids:
            _LOGGER.warning(
                "room_thermal Backfill %s: keine Klima-Entity konfiguriert",
                self.room_name,
            )
            return 0

        user = house.get(CONF_INFLUX_USER) or ""
        password = house.get(CONF_INFLUX_PASSWORD) or ""
        session = async_get_clientsession(self.hass)
        query_url = str(url).rstrip("/") + "/query"
        auth = aiohttp.BasicAuth(str(user), str(password)) if user or password else None

        async def influx_query(query: str) -> list[dict[str, Any]]:
            async with session.get(
                query_url, params={"db": db, "q": query}, auth=auth, timeout=aiohttp.ClientTimeout(total=90)
            ) as resp:
                resp.raise_for_status()
                payload = await resp.json(content_type=None)
            results = payload.get("results") or []
            if results and results[0].get("error"):
                raise RuntimeError(str(results[0].get("error")))
            return (results[0].get("series") or []) if results else []

        start = dt_util.utcnow() - timedelta(days=days)
        end = dt_util.utcnow()
        fetch_start = start - timedelta(days=1)
        start_s = fetch_start.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        end_s = end.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        def tag_for(entity_id: str) -> str:
            return entity_id.split(".", 1)[1] if "." in entity_id else entity_id

        def parse_ts(value: Any) -> float | None:
            dt = dt_util.parse_datetime(str(value)) if value is not None else None
            if dt is None:
                return None
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()

        async def numeric_stream(entity_id: str, measurement: str) -> tuple[list[float], list[float]]:
            tag = tag_for(entity_id).replace("'", "\\'")
            query = (
                f'SELECT "value" FROM "{measurement}" '
                f"WHERE \"entity_id\"='{tag}' AND time >= '{start_s}' AND time <= '{end_s}'"
            )
            series = await influx_query(query)
            times: list[float] = []
            values: list[float] = []
            for item in series:
                for row in item.get("values") or []:
                    ts = parse_ts(row[0])
                    try:
                        val = float(row[1])
                    except (TypeError, ValueError):
                        continue
                    if ts is not None:
                        times.append(ts)
                        values.append(val)
            pairs = sorted(zip(times, values))
            return [p[0] for p in pairs], [p[1] for p in pairs]

        async def climate_stream(entity_id: str) -> tuple[list[float], list[dict[str, Any]]]:
            tag = tag_for(entity_id).replace("'", "\\'")
            query = (
                'SELECT "temperature","current_temperature","hvac_action_str","state" FROM "state" '
                f"WHERE \"entity_id\"='{tag}' AND time >= '{start_s}' AND time <= '{end_s}'"
            )
            series = await influx_query(query)
            times: list[float] = []
            rows: list[dict[str, Any]] = []
            for item in series:
                cols = item.get("columns") or []
                idx = {name: i for i, name in enumerate(cols)}
                for row in item.get("values") or []:
                    ts = parse_ts(row[0])
                    if ts is None:
                        continue
                    def num(name: str) -> float | None:
                        i = idx.get(name)
                        if i is None or i >= len(row) or row[i] is None:
                            return None
                        try:
                            return float(row[i])
                        except (TypeError, ValueError):
                            return None
                    action = row[idx["hvac_action_str"]] if "hvac_action_str" in idx and idx["hvac_action_str"] < len(row) else None
                    times.append(ts)
                    rows.append({
                        "temperature": num("temperature"),
                        "current_temperature": num("current_temperature"),
                        "hvac_action": action,
                    })
            pairs = sorted(zip(times, rows), key=lambda x: x[0])
            return [p[0] for p in pairs], [p[1] for p in pairs]

        def latest(stream: tuple[list[float], list[Any]] | None, at: float) -> Any | None:
            if not stream:
                return None
            times, values = stream
            idx = bisect_right(times, at) - 1
            if idx < 0:
                return None
            return times[idx], values[idx]

        try:
            climate_streams = {cid: await climate_stream(cid) for cid in climate_ids}
            temp_sensor = self.config.get(CONF_TEMP_SENSOR)
            temp_stream = await numeric_stream(temp_sensor, "°C") if temp_sensor else None
            target_entity = self.config.get(CONF_TARGET_ENTITY)
            target_stream = await numeric_stream(target_entity, "°C") if target_entity else None
            eco_entity = self.config.get(CONF_ECO_ENTITY)
            eco_stream = await numeric_stream(eco_entity, "°C") if eco_entity else None
            outdoor_entity = house.get(CONF_OUTDOOR_SENSOR)
            outdoor_stream = await numeric_stream(outdoor_entity, "°C") if outdoor_entity else None
            valve_ids = _as_entity_list(self.config.get(CONF_VALVE_ENTITY))
            valve_streams = {vid: await numeric_stream(vid, "%") for vid in valve_ids}
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("room_thermal Backfill fuer %s fehlgeschlagen: %s", self.room_name, err)
            return 0

        if outdoor_entity and (outdoor_stream is None or not outdoor_stream[0]):
            _LOGGER.warning(
                "room_thermal Backfill %s: Aussentemperatur-Stream ist leer, Abbruch",
                self.room_name,
            )
            return 0

        # Only clear/break existing learning after all streams were fetched.
        if reset:
            self.model.reset_learning()
        self.model.break_continuity()

        max_age_sec = max(1, int(self.config.get(CONF_SENSOR_MAX_AGE, DEFAULT_SENSOR_MAX_AGE_MIN) or DEFAULT_SENSOR_MAX_AGE_MIN)) * 60
        bias_mode = bool(self.config.get(CONF_SENSOR_BIAS))
        offset = float(self.config.get(CONF_TEMP_OFFSET, DEFAULT_TEMP_OFFSET) or 0.0)

        now_ts = end.timestamp()
        t = int(start.timestamp())
        t = ((t // 300) + 1) * 300
        last_ok: int | None = None
        accepted = 0
        skipped = 0
        iterations = 0
        while t <= now_ts:
            iterations += 1
            if iterations % 200 == 0:
                await asyncio.sleep(0)
            clim = []
            climate_fresh = True
            for cid in climate_ids:
                ev = latest(climate_streams.get(cid), t)
                if ev is None or t - ev[0] > 3600:
                    climate_fresh = False
                    break
                clim.append(ev[1])
            if not climate_fresh or not clim:
                skipped += 1
                t += 300
                continue
            targets = [r["temperature"] for r in clim if r.get("temperature") is not None]
            current_temps = [r["current_temperature"] for r in clim if r.get("current_temperature") is not None]
            heating_any = any(r.get("hvac_action") == "heating" for r in clim)
            target = None
            if target_stream is not None:
                ev = latest(target_stream, t)
                if ev is None:
                    skipped += 1
                    t += 300
                    continue
                target = ev[1]
            if target is None and targets:
                target = round(sum(targets) / len(targets), 2)
            if target is None:
                skipped += 1
                t += 300
                continue
            eco_target = None
            if eco_stream is not None:
                ev = latest(eco_stream, t)
                if ev is None:
                    skipped += 1
                    t += 300
                    continue
                eco_target = ev[1]
            if eco_target is None:
                eco_target = max(7.0, target - 2.0)

            temp: float | None = None
            if temp_stream is not None and not bias_mode:
                ev = latest(temp_stream, t)
                if ev is None or t - ev[0] > max_age_sec:
                    skipped += 1
                    t += 300
                    continue
                temp = ev[1] + offset
            else:
                if not current_temps:
                    skipped += 1
                    t += 300
                    continue
                temp = sum(current_temps) / len(current_temps) + offset
                if bias_mode:
                    temp += self.model.bias_offset

            outdoor_val = None
            if outdoor_stream is not None:
                ev = latest(outdoor_stream, t)
                if ev is None or t - ev[0] > 3600:
                    skipped += 1
                    t += 300
                    continue
                outdoor_val = ev[1]

            valve_vals = []
            for vid, stream in valve_streams.items():
                ev = latest(stream, t)
                if ev is not None and t - ev[0] <= 21600:
                    valve_vals.append(ev[1])
            valve = max(valve_vals) if valve_vals else None
            heating = heating_any or (
                valve is not None and valve >= 5 and target is not None and temp < target + 0.2
            )

            if last_ok is not None and t - last_ok > 600:
                self.model.break_continuity()
            self.model.update(
                now=float(t),
                temp=temp,
                target=target,
                eco_target=eco_target,
                heating=heating,
                valve_position=valve,
                outdoor=outdoor_val,
                cycle_key=_local_cycle_key(float(t)),
            )
            last_ok = t
            accepted += 1
            t += 300

        self.model.break_continuity()
        await self._store.async_save(self.model.to_dict())
        _LOGGER.info(
            "room_thermal Backfill %s: %d Zeitpunkte gelernt, %d wegen Datenluecken uebersprungen (%.1f Tage)",
            self.room_name, accepted, skipped, days,
        )
        return accepted

    def _presence_coordinator(self) -> HousePresenceCoordinator | None:
        for value in (self.hass.data.get(DOMAIN) or {}).values():
            if isinstance(value, HousePresenceCoordinator):
                return value
        return None

    def _house_presence_snapshot(self) -> dict[str, Any]:
        coordinator = self._presence_coordinator()
        if coordinator is not None and isinstance(coordinator.data, dict):
            return coordinator.data
        return {}

    def _calendar_control_enabled(self) -> bool:
        coordinator = self._presence_coordinator()
        return bool(
            coordinator is not None
            and getattr(coordinator, "calendar_control_enabled", False)
        )

    def _resolve_presence_person(self, snapshot: dict[str, Any]) -> str | None:
        configured_raw = snapshot.get("configured_persons") if snapshot else None
        if configured_raw:
            configured = parse_persons(configured_raw)
        else:
            configured = parse_persons(
                get_house_config(self.hass).get(CONF_PRESENCE_PERSONS)
            )
        return resolve_room_person(
            self.config.get(CONF_PRESENCE_PERSON),
            [self.room_name, getattr(self.entry, "title", None)],
            configured,
        )

    def _shadow_fields(
        self,
        *,
        comfort_window_active: bool | None = None,
        boost_active: bool | None = None,
        override_mode: Any = _UNSET,
        now_ts: float | None = None,
    ) -> dict[str, Any]:
        """Read-only presence/shadow target proposal; never feeds control or writes."""
        if now_ts is None:
            now_ts = dt_util.utcnow().timestamp()
        if comfort_window_active is None:
            local_now = dt_util.now()
            now_min = local_now.hour * 60 + local_now.minute
            weekday = local_now.weekday()
            schedule = self.schedule_minutes()
            if weekday >= 5:
                window_start = schedule["weekend_start"]
                window_end = schedule["weekend_end"]
            else:
                window_start = schedule["weekday_start"]
                window_end = schedule["weekday_end"]
            comfort_window_active = in_window(now_min, window_start, window_end)
        if boost_active is None:
            boost_until = self._setpoints.get("boost_until")
            try:
                boost_active = bool(boost_until and now_ts < float(boost_until))
            except (TypeError, ValueError):
                boost_active = False
        if override_mode is _UNSET:
            override_mode = self._setpoints.get("override_mode")
        snapshot = self._house_presence_snapshot()
        house_absent = bool(snapshot.get("house_absent", False))
        mode_state = self.hass.states.get(HOUSE_MODE_ENTITY)
        haus_modus = normalize_haus_modus(
            mode_state.state if mode_state is not None else None
        )
        person = self._resolve_presence_person(snapshot)
        person_absent = room_person_absent(snapshot, person)
        comfort_temp = float(self._setpoints.get("comfort_temp", DEFAULT_COMFORT_TEMP))
        eco_temp = float(self._setpoints.get("eco_temp", DEFAULT_ECO_TEMP))
        raw_absent = self._setpoints.get("absent_temp")
        raw_night = self._setpoints.get("night_temp")

        def _effective(value: Any) -> float:
            try:
                number = float(value)
            except (TypeError, ValueError):
                return round(eco_temp, 1)
            if not math.isfinite(number):
                return round(eco_temp, 1)
            return round(number, 1)

        result = compute_shadow_target(
            boost_active=bool(boost_active),
            override_mode=override_mode if isinstance(override_mode, str) else None,
            haus_modus=haus_modus,
            house_absent=house_absent,
            room_person_absent=person_absent,
            comfort_window_active=bool(comfort_window_active),
            comfort_temp=comfort_temp,
            eco_temp=eco_temp,
            absent_temp=raw_absent,
            night_temp=raw_night,
        )
        return {
            "shadow_reason": result.reason,
            "presence_shadow_mode": result.mode,
            "presence_shadow_target": round(float(result.target), 1),
            "room_person_absent": bool(person_absent),
            "presence_person": person,
            "house_absent": house_absent,
            "haus_modus": haus_modus,
            "absent_temp": _effective(raw_absent),
            "night_temp": _effective(raw_night),
        }

    def _idle_control_data(self) -> dict[str, Any]:
        """Control/schedule fields for early-return payloads without a reading."""
        local_now = dt_util.now()
        now_min = local_now.hour * 60 + local_now.minute
        weekday = local_now.weekday()
        schedule = self.schedule_minutes()
        if weekday >= 5:
            window_start = schedule["weekend_start"]
            window_end = schedule["weekend_end"]
        else:
            window_start = schedule["weekday_start"]
            window_end = schedule["weekday_end"]
        comfort_window_active = in_window(now_min, window_start, window_end)
        enabled = self.control_enabled
        return {
            "control_enabled": enabled,
            "control_active": enabled,
            "shadow_mode": not enabled,
            "control_target": None,
            "comfort_window_active": comfort_window_active,
            "next_comfort_start_min": next_window_start_min(
                now_min,
                weekday,
                schedule["weekday_start"],
                schedule["weekday_end"],
                schedule["weekend_start"],
                schedule["weekend_end"],
            ),
            "preheat_active": False,
            "preheat_lead_min": None,
            "schedule": self.schedule_strings(),
            "control_blocked": "health_red" if enabled else None,
            "control_last_write": self._control_last_write,
            "control_last_target": self._control_last_target,
            "control_last_message": self._control_last_message,
            "heat_demand": bool(self._setpoints.get("heat_demand", False)),
            **self._shadow_fields(
                comfort_window_active=comfort_window_active,
                now_ts=dt_util.utcnow().timestamp(),
            ),
        }

    async def _async_update_data(self) -> dict[str, Any]:
        if self._backfill_lock.locked():
            if isinstance(self.data, dict):
                return dict(self.data)
            return {
                "available": False,
                "phase": "unknown",
                "temperature_source": None,
                "sensor_stale": False,
                "reference_age_min": None,
                "sensor_bias_mode": bool(self.config.get(CONF_SENSOR_BIAS)),
                "climate_count": 0,
                "heating_flag": False,
                "valve_position": None,
                "last_update": dt_util.utcnow().timestamp(),
                "heat_demand": bool(self._setpoints.get("heat_demand", False)),
                **self._idle_control_data(),
            }

        house = get_house_config(self.hass)
        try:
            house_margin = float(house.get(CONF_SAFETY_MARGIN, self.safety_margin_min))
            self.model.safety_margin_min = house_margin
        except (TypeError, ValueError):
            pass

        climate_ids = _as_entity_list(self.config.get(CONF_CLIMATE_ENTITY))
        climates: list[Any] = []
        current_temps: list[float] = []
        targets: list[float] = []
        heating_any = False
        heater_switch_id = str(self.config.get(CONF_HEATER_SWITCH) or "").strip() or None
        switch_state = self.hass.states.get(heater_switch_id) if heater_switch_id else None
        switch_available = switch_state is not None and switch_state.state not in (
            STATE_UNAVAILABLE,
            STATE_UNKNOWN,
        )
        switch_on = bool(switch_available and switch_state.state == "on")
        if switch_on:
            heating_any = True
        for cid in climate_ids:
            state = self.hass.states.get(cid)
            if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                continue
            climates.append(state)
            ct = _attr_float(state, "current_temperature")
            if ct is not None:
                current_temps.append(ct)
            tv = _attr_float(state, "temperature")
            if tv is not None:
                targets.append(tv)
            if state.attributes.get("hvac_action") == "heating":
                heating_any = True
        if not climates and not heater_switch_id:
            now_ts = dt_util.utcnow().timestamp()
            return {
                "available": False,
                "phase": "unknown",
                "temp": None,
                "target": None,
                "eco_target": None,
                "temperature_source": None,
                "sensor_stale": True,
                "reference_age_min": None,
                "sensor_bias_mode": bool(self.config.get(CONF_SENSOR_BIAS)),
                "climate_count": 0,
                "heating_flag": False,
                "valve_position": None,
                "last_update": now_ts,
                "comfort_temp": self._setpoints.get("comfort_temp"),
                "eco_temp": self._setpoints.get("eco_temp"),
                "effective_mode": "unknown",
                "shadow_target": None,
                "override_mode": self._setpoints.get("override_mode"),
                "override_until": self._setpoints.get("override_until"),
                "boost_active": False,
                "boost_until": self._setpoints.get("boost_until"),
                "boost_remaining_min": 0.0,
                "health": "red",
                "health_reasons": ["climate_unavailable"],
                **self._idle_control_data(),
            }

        temp: float | None = None
        source = "climate"
        stale = False
        ref_age_min: float | None = None
        max_age_min = int(self.config.get(CONF_SENSOR_MAX_AGE, DEFAULT_SENSOR_MAX_AGE_MIN) or DEFAULT_SENSOR_MAX_AGE_MIN)
        offset = float(self.config.get(CONF_TEMP_OFFSET, DEFAULT_TEMP_OFFSET) or 0.0)
        sensor_id = self.config.get(CONF_TEMP_SENSOR)
        sensor_state = self.hass.states.get(sensor_id) if sensor_id else None
        sensor_value = _state_float(self.hass, sensor_id) if sensor_id else None
        age = _state_age_seconds(sensor_state) if sensor_state is not None else None
        if age is not None:
            ref_age_min = round(age / 60.0, 1)

        bias_mode = bool(self.config.get(CONF_SENSOR_BIAS))
        if bias_mode and (current_temps or not heater_switch_id):
            # Slow reference sensor: use fast TRV signal and apply an EWMA bias.
            if not current_temps:
                raise UpdateFailed(f"Keine gueltige TRV-Temperatur fuer {self.room_name}")
            base = sum(current_temps) / len(current_temps) + offset
            if sensor_id and (
                sensor_state is None
                or sensor_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN)
                or sensor_value is None
            ):
                stale = True
            if sensor_id and sensor_value is not None and sensor_state is not None:
                updated = getattr(sensor_state, "last_updated", None)
                if updated is not None and updated.tzinfo is None:
                    updated = updated.replace(tzinfo=timezone.utc)
                ref_ts = updated.timestamp() if updated is not None else 0.0
                self.model.update_bias(ref_ts, sensor_value, base)
                if age is not None and age > max(6 * 3600, max_age_min * 60):
                    stale = True
            temp = base + self.model.bias_offset
            source = "climate+bias" if self.model.bias_n else "climate"
        else:
            if sensor_id:
                if sensor_state is None or sensor_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                    stale = True
                if sensor_value is not None and (age is None or age <= max_age_min * 60):
                    temp = sensor_value
                    source = "sensor"
                elif sensor_value is not None:
                    stale = True
            if temp is None and current_temps:
                temp = sum(current_temps) / len(current_temps)
                source = "climate"
            if temp is None and heater_switch_id and sensor_value is not None:
                # Ceiling-heating rooms have no TRV fallback: keep the stale sensor
                # value so health stays red and the switch fails safe.
                temp = sensor_value
                source = "sensor"
            if temp is None:
                if heater_switch_id:
                    state = switch_state
                    if state is not None and state.state == "on":
                        await self._async_apply_switch(
                            heater_switch_id, False, dt_util.utcnow().timestamp(), None, dt_util.now()
                        )
                    reason = (
                        "room_sensor_unavailable"
                        if sensor_value is None
                        else "room_sensor_stale"
                    )
                    return self._degraded_switch_payload(reason, ref_age_min, dt_util.now())
                raise UpdateFailed(f"Keine gueltige Temperatur fuer {self.room_name}")
            temp += offset

        outdoor = _state_float(self.hass, house.get(CONF_OUTDOOR_SENSOR))

        target = _state_float(self.hass, self.config.get(CONF_TARGET_ENTITY))
        if target is None and targets:
            target = round(sum(targets) / len(targets), 2)

        eco_target = _state_float(self.hass, self.config.get(CONF_ECO_ENTITY))
        if eco_target is None and target is not None:
            eco_target = max(7.0, target - 2.0)

        valve_ids = _as_entity_list(self.config.get(CONF_VALVE_ENTITY))
        valve_values = [
            value
            for vid in valve_ids
            if (value := _state_float(self.hass, vid)) is not None
        ]
        valve = max(valve_values) if valve_values else None
        heating = heating_any or (
            valve is not None
            and valve >= 5
            and target is not None
            and temp < target + 0.2
        )

        now_ts = dt_util.utcnow().timestamp()
        local_now = dt_util.now()
        now_min = local_now.hour * 60 + local_now.minute
        weekday = local_now.weekday()
        schedule = self.schedule_minutes()
        if weekday >= 5:
            window_start = schedule["weekend_start"]
            window_end = schedule["weekend_end"]
        else:
            window_start = schedule["weekday_start"]
            window_end = schedule["weekday_end"]
        comfort_window_active = in_window(now_min, window_start, window_end)
        next_start = next_window_start_min(
            now_min,
            weekday,
            schedule["weekday_start"],
            schedule["weekday_end"],
            schedule["weekend_start"],
            schedule["weekend_end"],
        )

        mode_state = self.hass.states.get("input_select.haus_modus")
        house_mode = mode_state.state if mode_state is not None and mode_state.state not in (STATE_UNKNOWN, STATE_UNAVAILABLE) else "zuhause"
        dirty = False
        if self._setpoints.get("last_house_mode") != house_mode:
            if self._setpoints.get("last_house_mode") is not None and self._setpoints.get("override_mode"):
                self._setpoints["override_mode"] = None
                self._setpoints["override_until"] = None
            self._setpoints["last_house_mode"] = house_mode
            dirty = True
        if self._setpoints.get("override_until") and now_ts >= float(self._setpoints["override_until"]):
            self._setpoints["override_mode"] = None
            self._setpoints["override_until"] = None
            dirty = True
        boost_until = self._setpoints.get("boost_until")
        boost_active = bool(boost_until and now_ts < float(boost_until))
        if boost_until and not boost_active:
            self._setpoints["boost_until"] = None
            boost_until = None
            dirty = True
        comfort_temp = float(self._setpoints.get("comfort_temp", DEFAULT_COMFORT_TEMP))
        eco_temp = float(self._setpoints.get("eco_temp", DEFAULT_ECO_TEMP))
        override_mode = self._setpoints.get("override_mode")
        calendar_control_enabled = self._calendar_control_enabled()
        presence_snapshot = self._house_presence_snapshot()
        presence_person = self._resolve_presence_person(presence_snapshot)
        active_target = compute_active_target(
            calendar_control_enabled=calendar_control_enabled,
            boost_active=bool(boost_active),
            override_mode=override_mode if isinstance(override_mode, str) else None,
            haus_modus=house_mode,
            house_absent=bool(presence_snapshot.get("house_absent", False)),
            room_person_absent=room_person_absent(presence_snapshot, presence_person),
            comfort_window_active=bool(comfort_window_active),
            comfort_temp=comfort_temp,
            eco_temp=eco_temp,
            absent_temp=self._setpoints.get("absent_temp"),
            night_temp=self._setpoints.get("night_temp"),
        )
        effective_mode = active_target.mode
        base_target = active_target.target

        eco_helper = _state_float(self.hass, self.config.get(CONF_ECO_ENTITY))
        model_eco_target = eco_helper if eco_helper is not None else max(7.0, float(base_target) - 2.0)

        # v0.6.0: preheat outside the comfort window when the learned lead time says so.
        # Use the previous cycle's learned rate/confidence so the model can receive the
        # preheat target below and keep learning heat rates during the warm-up phase.
        previous = self.data if isinstance(self.data, dict) else {}
        preheat_enabled = bool(self.config.get(CONF_PREHEAT_ENABLED, DEFAULT_PREHEAT_ENABLED))
        preheat_active = False
        desired_target = float(base_target)
        prev_lead = preheat_lead(
            comfort_temp - temp,
            previous.get("heat_rate"),
            self.model.safety_margin_min,
            self.max_lead_min,
        )
        if (
            not boost_active
            and override_mode not in ("comfort", "eco")
            and house_mode == "zuhause"
            and not comfort_window_active
            and (not calendar_control_enabled or active_target.reason == "eco")
            and preheat_enabled
            and temp < comfort_temp - 0.2
            and float(previous.get("confidence") or 0.0) >= DEFAULT_PREHEAT_MIN_CONFIDENCE
            and next_start is not None
            and prev_lead is not None
            and next_start <= prev_lead
        ):
            effective_mode = "comfort"
            desired_target = comfort_temp
            preheat_active = True

        analysis = self.model.update(
            now=now_ts,
            temp=temp,
            target=desired_target,
            eco_target=model_eco_target,
            heating=heating,
            valve_position=valve,
            outdoor=outdoor,
            cycle_key=_local_cycle_key(now_ts),
        )
        analysis.update(
            {
                "available": True,
                "temperature_source": source,
                "sensor_stale": stale,
                "reference_age_min": ref_age_min,
                "sensor_bias_mode": bool(self.config.get(CONF_SENSOR_BIAS)),
                "climate_count": len(climates),
                "heating_flag": heating,
                "valve_position": valve,
                "last_update": dt_util.utcnow().timestamp(),
            }
        )
        lead = preheat_lead(
            comfort_temp - temp,
            analysis.get("heat_rate"),
            self.model.safety_margin_min,
            self.max_lead_min,
        )
        shadow_target = float(desired_target)

        red = False
        yellow = False
        reasons: list[str] = []
        if sensor_id:
            sensor_missing = sensor_state is None or sensor_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN) or sensor_value is None
            sensor_old = age is not None and age > ((max(6 * 3600, max_age_min * 60)) if self.config.get(CONF_SENSOR_BIAS) else (max_age_min * 60))
            if sensor_missing:
                red = True
                reasons.append("room_sensor_unavailable")
            elif sensor_old:
                red = True
                reasons.append("room_sensor_stale")
        if stale and not red:
            yellow = True
            reasons.append("sensor_flag_stale")
        if len(climates) < len(climate_ids):
            yellow = True
            reasons.append("climate_unavailable")
        if heater_switch_id and not switch_available:
            yellow = True
            reasons.append("heater_switch_unavailable")
        for vid in valve_ids:
            vstate = self.hass.states.get(vid)
            if vstate is None or vstate.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                yellow = True
                reasons.append("valve_sensor_unavailable")
                break
        outdoor_id = house.get(CONF_OUTDOOR_SENSOR)
        if outdoor_id:
            ostate = self.hass.states.get(outdoor_id)
            if ostate is None or ostate.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                yellow = True
                reasons.append("outdoor_sensor_unavailable")
        health = "red" if red else ("yellow" if yellow else "green")
        control_enabled = self.control_enabled
        control_target = (
            round(max(MIN_CONTROL_TARGET, min(MAX_CONTROL_TARGET, shadow_target)), 1)
            if control_enabled
            else None
        )
        control_blocked: str | None = None
        if control_enabled:
            if health == "red":
                control_blocked = "health_red"
            elif heater_switch_id:
                if not switch_available:
                    control_blocked = "heater_switch_unavailable"
            else:
                raw_script = str(self.config.get(CONF_WRITE_SCRIPT) or DEFAULT_WRITE_SCRIPT).strip()
                script_name = raw_script.split(".", 1)[1] if raw_script.startswith("script.") else raw_script
                if not script_name or not self.hass.services.has_service("script", script_name):
                    control_blocked = "write_script_missing"
                    _LOGGER.warning(
                        "room_thermal %s: Schreibskript %s fehlt, Steuerung blockiert",
                        self.room_name, raw_script,
                    )
                else:
                    for entity_id in climate_ids:
                        state = self.hass.states.get(entity_id)
                        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                            continue
                        current_target = _attr_float(state, "temperature")
                        is_off = state.state == "off"
                        needs_write = (
                            is_off
                            or current_target is None
                            or control_target is None
                            or abs(current_target - control_target) > TARGET_TOLERANCE
                        )
                        if not needs_write:
                            continue
                        last = self._last_writes.get(entity_id)
                        if last and now_ts - float(last.get("ts", 0.0)) < MIN_WRITE_INTERVAL_SECONDS:
                            continue
                        try:
                            if is_off:
                                await self.hass.services.async_call(
                                    "climate",
                                    "set_hvac_mode",
                                    {"entity_id": entity_id, "hvac_mode": "heat"},
                                    blocking=True,
                                )
                            await self.hass.services.async_call(
                                "script",
                                script_name,
                                {"entity": entity_id, "target": control_target},
                                blocking=True,
                            )
                        except Exception as err:  # noqa: BLE001 - never fail the update on a write error
                            self._control_last_message = f"{entity_id}: {err}"
                            _LOGGER.warning(
                                "room_thermal %s: Sollwert schreiben an %s fehlgeschlagen: %s",
                                self.room_name, entity_id, err,
                            )
                            continue
                        self._last_writes[entity_id] = {"ts": now_ts, "target": control_target}
                        self._control_last_write = local_now.isoformat(timespec="seconds")
                        self._control_last_target = control_target
                        self._control_last_message = f"{entity_id} -> {control_target}"
                        _LOGGER.info(
                            "room_thermal %s: Sollwert %.1f an %s geschrieben (Modus %s%s)",
                            self.room_name, control_target, entity_id, effective_mode,
                            ", Preheat" if preheat_active else "",
                        )
        if heater_switch_id and switch_available:
            allow_switch = control_enabled and health != "red"
            last_change_ts: float | None = None
            if switch_state is not None:
                changed = getattr(switch_state, "last_changed", None) or getattr(
                    switch_state, "last_updated", None
                )
                if changed is not None:
                    if changed.tzinfo is None:
                        changed = changed.replace(tzinfo=timezone.utc)
                    last_change_ts = changed.timestamp()
            desired_on = switch_decision(
                current_on=switch_on,
                temp=temp,
                target=control_target,
                allow=allow_switch,
                now=now_ts,
                last_change=last_change_ts,
                min_on_seconds=SWITCH_MIN_ON_SECONDS,
                min_off_seconds=SWITCH_MIN_OFF_SECONDS,
                tolerance=TARGET_TOLERANCE,
                passive=not control_enabled,
            )
            if desired_on != switch_on:
                last = self._last_writes.get(heater_switch_id)
                recent = bool(
                    last
                    and now_ts - float(last.get("ts", 0.0)) < MIN_WRITE_INTERVAL_SECONDS
                )
                # Debounce normal writes; the fail-safe off always goes through.
                if not (allow_switch and recent):
                    await self._async_apply_switch(
                        heater_switch_id,
                        desired_on,
                        now_ts,
                        control_target,
                        local_now,
                        effective_mode,
                    )

        demand_target = float(shadow_target)
        demand_allow = (
            control_enabled
            and health != "red"
            and demand_target > MIN_CONTROL_TARGET
        )
        previous_demand = bool(self._setpoints.get("heat_demand", False))
        heat_demand = demand_decision(
            temp, demand_target, previous_demand, demand_allow
        )
        if heat_demand != previous_demand:
            self._setpoints["heat_demand"] = heat_demand
            dirty = True
        if heat_demand != previous_demand or (heat_demand and not self._demand_announced):
            self._demand_announced = bool(heat_demand)
            self._notify_demand_changed()

        if dirty:
            self._save_setpoints()
        analysis.update(
            {
                "comfort_temp": round(comfort_temp, 1),
                "eco_temp": round(eco_temp, 1),
                "effective_mode": effective_mode,
                "shadow_target": round(float(shadow_target), 1),
                "override_mode": override_mode,
                "override_until": self._setpoints.get("override_until"),
                "boost_active": boost_active,
                "boost_until": boost_until,
                "boost_remaining_min": round(max(0.0, (float(boost_until) - now_ts) / 60.0), 0) if boost_active else 0.0,
                "health": health,
                "health_reasons": reasons,
                "control_enabled": control_enabled,
                "control_active": control_enabled,
                "shadow_mode": not control_enabled,
                "control_target": control_target,
                "comfort_window_active": comfort_window_active,
                "next_comfort_start_min": next_start,
                "preheat_active": preheat_active,
                "preheat_lead_min": round(lead, 1) if lead is not None else None,
                "schedule": self.schedule_strings(),
                "control_blocked": control_blocked,
                "control_last_write": self._control_last_write,
                "control_last_target": self._control_last_target,
                "control_last_message": self._control_last_message,
                "heat_demand": heat_demand,
                **self._shadow_fields(
                    comfort_window_active=comfort_window_active,
                    boost_active=boost_active,
                    override_mode=override_mode,
                    now_ts=now_ts,
                ),
            }
        )
        self._store.async_delay_save(self.model.to_dict, 30)
        return analysis
