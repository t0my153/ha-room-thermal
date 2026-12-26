"""Read-only shadow coordinator for calendar-based house presence."""
from __future__ import annotations

import logging
from datetime import timedelta, timezone
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .calendar_adapter import fetch_calendar_events
from .const import CONF_PRESENCE_CALENDAR, CONF_PRESENCE_PERSONS, DOMAIN
from .hessen_holidays import is_school_holiday
from .presence import (
    DEFAULT_HAUS_MODUS,
    HOUSE_MODE_ENTITY,
    evaluate_presence,
    house_mode_fields,
    normalize_haus_modus,
    parse_persons,
)

_LOGGER = logging.getLogger(__name__)

PRESENCE_UPDATE_INTERVAL = timedelta(minutes=5)


def presence_data_key(entry_id: str) -> str:
    """Key under hass.data[DOMAIN] holding the house presence coordinator."""
    return f"{entry_id}_presence"


def _empty_snapshot(
    calendar_entity: str | None,
    configured_persons: tuple[str, ...],
    haus_modus: str = DEFAULT_HAUS_MODUS,
) -> dict[str, Any]:
    snapshot = {
        "persons": {},
        "house_absent": False,
        "school_holiday": False,
        "calendar_entity": calendar_entity,
        "configured_persons": list(configured_persons),
    }
    snapshot.update(house_mode_fields(False, haus_modus))
    return snapshot


def _current_haus_modus(hass: HomeAssistant) -> str:
    state = hass.states.get(HOUSE_MODE_ENTITY)
    return normalize_haus_modus(state.state if state is not None else None)


class HousePresenceCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Polls the configured calendar and evaluates tagged absence events."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        config = {**entry.data, **entry.options}
        raw_calendar = config.get(CONF_PRESENCE_CALENDAR)
        calendar = str(raw_calendar).strip() if raw_calendar not in (None, "") else ""
        self.calendar_entity: str | None = calendar or None
        self.persons: tuple[str, ...] = parse_persons(
            config.get(CONF_PRESENCE_PERSONS)
        )
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN} presence",
            update_interval=PRESENCE_UPDATE_INTERVAL,
        )
        self.data = _empty_snapshot(
            self.calendar_entity, self.persons, _current_haus_modus(hass)
        )

    async def _async_update_data(self) -> dict[str, Any]:
        haus_modus = _current_haus_modus(self.hass)
        if not self.calendar_entity:
            return _empty_snapshot(self.calendar_entity, self.persons, haus_modus)
        try:
            now = dt_util.now()
            tzinfo = now.tzinfo or timezone.utc
            events = await fetch_calendar_events(
                self.hass,
                self.calendar_entity,
                now - timedelta(days=1),
                now + timedelta(days=8),
                tzinfo,
            )
            holiday = bool(is_school_holiday(now.date()))
            presences = evaluate_presence(
                now,
                events,
                lambda _day: holiday,
                persons=self.persons,
            )
            persons_map = {
                presence.person: {
                    "absent": bool(presence.absent),
                    "tags": list(presence.tags),
                }
                for presence in presences.values()
            }
            by_key = {
                presence.person.casefold(): presence
                for presence in presences.values()
            }
            configured = [by_key.get(name.casefold()) for name in self.persons]
            house_absent = bool(configured) and all(
                presence is not None and presence.absent for presence in configured
            )
            snapshot = {
                "persons": persons_map,
                "house_absent": bool(house_absent),
                "school_holiday": holiday,
                "calendar_entity": self.calendar_entity,
                "configured_persons": list(self.persons),
            }
            snapshot.update(house_mode_fields(house_absent, haus_modus))
            return snapshot
        except Exception as err:  # noqa: BLE001 - keep shadow sensor alive
            _LOGGER.debug(
                "Presence update failed for %s: %s", self.calendar_entity, err
            )
            return _empty_snapshot(self.calendar_entity, self.persons, haus_modus)
