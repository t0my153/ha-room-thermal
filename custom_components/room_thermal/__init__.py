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
    DEFAULT_SAFETY_MARGIN,
    DEFAULT_BACKFILL_DAYS,
    DOMAIN,
)
from .coordinator import RoomThermalCoordinator, get_house_config

PLATFORMS = ["sensor", "climate", "number", "switch"]
_LOGGER = logging.getLogger(__name__)

SERVICE_RESET_LEARNING = "reset_learning"
SERVICE_BACKFILL_HISTORY = "backfill_history"
SERVICE_BOOST_START = "boost_start"
SERVICE_BOOST_ADJUST = "boost_adjust"
SERVICE_BOOST_CANCEL = "boost_cancel"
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


def _matching_coordinators(hass: HomeAssistant, call: ServiceCall) -> list[RoomThermalCoordinator]:
    entry_id = call.data.get("entry_id")
    room = call.data.get("room")
    out: list[RoomThermalCoordinator] = []
    for eid, coordinator in hass.data.get(DOMAIN, {}).items():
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
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a house or room entry."""
    hass.data.setdefault(DOMAIN, {})
    kind = entry.data.get(CONF_KIND)
    if kind == CONF_KIND_HOUSE:
        entry.async_on_unload(entry.add_update_listener(_async_update_listener))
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
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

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
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload room or all room entries when options changed."""
    if entry.data.get(CONF_KIND) == CONF_KIND_HOUSE:
        for other in hass.config_entries.async_entries(DOMAIN):
            if other.entry_id != entry.entry_id and other.data.get(CONF_KIND) == CONF_KIND_ROOM:
                hass.async_create_task(hass.config_entries.async_reload(other.entry_id))
    else:
        await hass.config_entries.async_reload(entry.entry_id)
