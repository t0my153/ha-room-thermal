"""Raum-Thermik: learns warm-up and cool-down behaviour per room (read-only shadow mode)."""
from __future__ import annotations

import logging
import math

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv

from .const import (
    CONF_KIND,
    CONF_KIND_HOUSE,
    CONF_KIND_ROOM,
    CONF_SAFETY_MARGIN,
    CONF_BACKFILL_DAYS,
    CONF_CLIMATE_ENTITY,
    CONF_SCHEDULE_WEEKDAY_START,
    CONF_SCHEDULE_WEEKDAY_END,
    CONF_SCHEDULE_WEEKEND_START,
    CONF_SCHEDULE_WEEKEND_END,
    CONF_PREHEAT_ENABLED,
    CONF_WRITE_SCRIPT,
    DEFAULT_SAFETY_MARGIN,
    DEFAULT_BACKFILL_DAYS,
    DOMAIN,
)
from .child_lock import ChildLockGuard, _as_entity_list
from .control import parse_hhmm
from .coordinator import RoomThermalCoordinator, get_house_config
from .frontend import async_register_frontend
from .plant_coordinator import HousePlantCoordinator, plant_data_key
from .savings_coordinator import HouseSavingsCoordinator, savings_data_key
from .presence_coordinator import HousePresenceCoordinator, presence_data_key

PLATFORMS = ["sensor", "climate", "number", "switch", "binary_sensor"]
_LOGGER = logging.getLogger(__name__)

SERVICE_RESET_LEARNING = "reset_learning"
SERVICE_BACKFILL_HISTORY = "backfill_history"
SERVICE_BOOST_START = "boost_start"
SERVICE_BOOST_ADJUST = "boost_adjust"
SERVICE_BOOST_CANCEL = "boost_cancel"
SERVICE_SET_SCHEDULE = "set_schedule"
RESET_SCHEMA = vol.Schema(
    {
        vol.Optional("entry_id"): cv.string,
        vol.Optional("room"): cv.string,
    }
)


def _validate_days(value: object) -> float:
    """Validate backfill days as a finite number within 0..180."""
    try:
        days = float(value)
    except (TypeError, ValueError) as err:
        raise vol.Invalid("days must be a number") from err
    if not math.isfinite(days) or days < 0 or days > 180:
        raise vol.Invalid("days must be between 0 and 180")
    return days


BACKFILL_SCHEMA = vol.Schema(
    {
        vol.Optional("entry_id"): cv.string,
        vol.Optional("room"): cv.string,
        vol.Optional("days"): _validate_days,
        vol.Optional("reset", default=False): cv.boolean,
    }
)
BOOST_SCHEMA = vol.Schema(
    {
        vol.Optional("entry_id"): cv.string,
        vol.Optional("room"): cv.string,
        vol.Optional("minutes", default=120): vol.All(vol.Coerce(float), vol.Range(min=-480, max=480)),
    }
)


def _schedule_start(value: object) -> str:
    try:
        minutes = parse_hhmm(str(value))
    except ValueError as err:
        raise vol.Invalid(f"invalid start time: {value!r}") from err
    if minutes >= 1440:
        raise vol.Invalid("start time must be before 24:00")
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _schedule_end(value: object) -> str:
    try:
        minutes = parse_hhmm(str(value))
    except ValueError as err:
        raise vol.Invalid(f"invalid end time: {value!r}") from err
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


SCHEDULE_SCHEMA = vol.Schema(
    {
        vol.Optional("entry_id"): cv.string,
        vol.Optional("room"): cv.string,
        vol.Optional("weekday_start"): _schedule_start,
        vol.Optional("weekday_end"): _schedule_end,
        vol.Optional("weekend_start"): _schedule_start,
        vol.Optional("weekend_end"): _schedule_end,
        vol.Optional("preheat_enabled"): cv.boolean,
        vol.Optional("write_script"): cv.string,
    }
)


def _matching_coordinators(hass: HomeAssistant, call: ServiceCall) -> list[RoomThermalCoordinator]:
    entry_id = call.data.get("entry_id")
    room = call.data.get("room")
    out: list[RoomThermalCoordinator] = []
    for eid, coordinator in hass.data.get(DOMAIN, {}).items():
        if not isinstance(coordinator, RoomThermalCoordinator):
            continue
        if entry_id and eid != entry_id:
            continue
        if room and coordinator.room_name.casefold() != str(room).casefold():
            continue
        out.append(coordinator)
    return out


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Register integration-wide services."""

    async def _async_reset_learning(call: ServiceCall) -> None:
        entry_id = call.data.get("entry_id")
        room = call.data.get("room")
        coordinators: dict[str, RoomThermalCoordinator] = hass.data.get(DOMAIN, {})
        for eid, coordinator in coordinators.items():
            if not isinstance(coordinator, RoomThermalCoordinator):
                continue
            if entry_id and eid != entry_id:
                continue
            if room and coordinator.room_name.casefold() != str(room).casefold():
                continue
            coordinator.model.reset_learning()
            await coordinator.async_request_refresh()
            _LOGGER.info("Lernwerte fuer Raum %s zurueckgesetzt", coordinator.room_name)

    async def _async_backfill_history(call: ServiceCall) -> None:
        entry_id = call.data.get("entry_id")
        room = call.data.get("room")
        days = call.data.get("days")
        reset = bool(call.data.get("reset", False))
        coordinators: dict[str, RoomThermalCoordinator] = hass.data.get(DOMAIN, {})
        for eid, coordinator in coordinators.items():
            if not isinstance(coordinator, RoomThermalCoordinator):
                continue
            if entry_id and eid != entry_id:
                continue
            if room and coordinator.room_name.casefold() != str(room).casefold():
                continue
            count = await coordinator.async_backfill_history(days=days, reset=reset)
            if count or reset:
                await coordinator.async_request_refresh()
            _LOGGER.info("Backfill fuer Raum %s: %d gueltige Zeitpunkte", coordinator.room_name, count)

    hass.services.async_register(
        DOMAIN, SERVICE_RESET_LEARNING, _async_reset_learning, schema=RESET_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_BACKFILL_HISTORY, _async_backfill_history, schema=BACKFILL_SCHEMA
    )

    async def _async_boost_start(call: ServiceCall) -> None:
        for coordinator in _matching_coordinators(hass, call):
            await coordinator.async_boost_start(float(call.data.get("minutes", 120)))

    async def _async_boost_adjust(call: ServiceCall) -> None:
        for coordinator in _matching_coordinators(hass, call):
            await coordinator.async_boost_adjust(float(call.data.get("minutes", 60)))

    async def _async_boost_cancel(call: ServiceCall) -> None:
        for coordinator in _matching_coordinators(hass, call):
            await coordinator.async_boost_cancel()

    hass.services.async_register(DOMAIN, SERVICE_BOOST_START, _async_boost_start, schema=BOOST_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_BOOST_ADJUST, _async_boost_adjust, schema=BOOST_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_BOOST_CANCEL, _async_boost_cancel, schema=BOOST_SCHEMA)

    async def _async_set_schedule(call: ServiceCall) -> None:
        updates: dict[str, object] = {}
        mapping = {
            "weekday_start": CONF_SCHEDULE_WEEKDAY_START,
            "weekday_end": CONF_SCHEDULE_WEEKDAY_END,
            "weekend_start": CONF_SCHEDULE_WEEKEND_START,
            "weekend_end": CONF_SCHEDULE_WEEKEND_END,
            "preheat_enabled": CONF_PREHEAT_ENABLED,
            "write_script": CONF_WRITE_SCRIPT,
        }
        for field, key in mapping.items():
            if field in call.data:
                value = call.data[field]
                if key == CONF_WRITE_SCRIPT:
                    value = str(value).strip() or None
                updates[key] = value
        if not updates:
            return
        matched = 0
        for coordinator in _matching_coordinators(hass, call):
            entry = coordinator.entry
            hass.config_entries.async_update_entry(
                entry, options={**entry.options, **updates}
            )
            matched += 1
        if not matched:
            _LOGGER.warning("room_thermal.set_schedule: kein passender Raum gefunden")

    hass.services.async_register(
        DOMAIN, SERVICE_SET_SCHEDULE, _async_set_schedule, schema=SCHEDULE_SCHEMA
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a house or room entry."""
    hass.data.setdefault(DOMAIN, {})
    await async_register_frontend(hass)
    kind = entry.data.get(CONF_KIND)
    if kind == CONF_KIND_HOUSE:
        presence_coordinator = HousePresenceCoordinator(hass, entry)
        await presence_coordinator.async_load()
        await presence_coordinator.async_start()
        await presence_coordinator.async_config_entry_first_refresh()
        hass.data[DOMAIN][presence_data_key(entry.entry_id)] = presence_coordinator
        entry.async_on_unload(presence_coordinator.async_setup_listeners())
        plant_coordinator = HousePlantCoordinator(hass, entry)
        await plant_coordinator.async_load()
        await plant_coordinator.async_start()
        await plant_coordinator.async_config_entry_first_refresh()
        hass.data[DOMAIN][plant_data_key(entry.entry_id)] = plant_coordinator
        entry.async_on_unload(plant_coordinator.async_setup_listeners())
        savings_coordinator = HouseSavingsCoordinator(hass, entry)
        await savings_coordinator.async_config_entry_first_refresh()
        hass.data[DOMAIN][savings_data_key(entry.entry_id)] = savings_coordinator
        entry.async_on_unload(entry.add_update_listener(_async_update_listener))
        await hass.config_entries.async_forward_entry_setups(
            entry, ["sensor", "binary_sensor", "switch"]
        )
        return True

    config = {**entry.data, **entry.options}
    house = get_house_config(hass)
    config.setdefault(
        CONF_SAFETY_MARGIN,
        house.get(CONF_SAFETY_MARGIN, DEFAULT_SAFETY_MARGIN),
    )
    coordinator = RoomThermalCoordinator(hass, entry, config)
    await coordinator.async_load()
    await coordinator.async_config_entry_first_refresh()
    hass.data[DOMAIN][entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    coordinator.async_setup_listeners()
    entry.async_on_unload(coordinator.async_unsub_listeners)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    child_lock = ChildLockGuard(
        hass, _as_entity_list(config.get(CONF_CLIMATE_ENTITY))
    )
    await child_lock.async_setup()
    entry.async_on_unload(child_lock.async_unload)

    stats = coordinator.model.stats
    observations = sum(getattr(stats, name, 0) for name in ("heat_n", "cool_n", "tau_n"))
    raw_backfill_days = config.get(CONF_BACKFILL_DAYS, DEFAULT_BACKFILL_DAYS)
    try:
        backfill_days = float(
            DEFAULT_BACKFILL_DAYS if raw_backfill_days is None else raw_backfill_days
        )
    except (TypeError, ValueError):
        backfill_days = float(DEFAULT_BACKFILL_DAYS)
    if observations == 0 and backfill_days > 0:
        async def _initial_backfill() -> None:
            count = await coordinator.async_backfill_history(days=backfill_days)
            if count:
                await coordinator.async_request_refresh()

        entry.async_create_background_task(
            hass, _initial_backfill(), name=f"room_thermal initial backfill {entry.entry_id}"
        )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    if entry.data.get(CONF_KIND) == CONF_KIND_ROOM:
        await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    elif entry.data.get(CONF_KIND) == CONF_KIND_HOUSE:
        presence_coordinator = hass.data.get(DOMAIN, {}).get(
            presence_data_key(entry.entry_id)
        )
        if isinstance(presence_coordinator, HousePresenceCoordinator):
            await presence_coordinator.async_shutdown()
        plant_coordinator = hass.data.get(DOMAIN, {}).get(
            plant_data_key(entry.entry_id)
        )
        if isinstance(plant_coordinator, HousePlantCoordinator):
            await plant_coordinator.async_shutdown()
        await hass.config_entries.async_unload_platforms(
            entry, ["sensor", "binary_sensor", "switch"]
        )
        hass.data.get(DOMAIN, {}).pop(presence_data_key(entry.entry_id), None)
        hass.data.get(DOMAIN, {}).pop(plant_data_key(entry.entry_id), None)
        hass.data.get(DOMAIN, {}).pop(savings_data_key(entry.entry_id), None)
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload room or all room entries when options changed."""
    if entry.data.get(CONF_KIND) == CONF_KIND_HOUSE:
        for other in hass.config_entries.async_entries(DOMAIN):
            if other.entry_id != entry.entry_id and other.data.get(CONF_KIND) == CONF_KIND_ROOM:
                hass.async_create_task(hass.config_entries.async_reload(other.entry_id))
        await hass.config_entries.async_reload(entry.entry_id)
    else:
        await hass.config_entries.async_reload(entry.entry_id)
