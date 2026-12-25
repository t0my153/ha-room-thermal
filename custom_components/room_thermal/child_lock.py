"""Keep TRV child locks engaged without polling.

The guard runs once during config-entry setup and then reacts only to
state-change events where a discovered child-lock switch turns off.
No timer, no polling loop.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
_STATE_OFF = "off"


def _as_entity_list(value: Any) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, str):
        return [value]
    try:
        return [str(item) for item in value if item not in (None, "")]
    except TypeError:
        return [str(value)]


def _is_child_lock(entry: Any) -> bool:
    """Return True for registry entries that look like a child-lock switch."""
    parts = (
        getattr(entry, "entity_id", ""),
        getattr(entry, "unique_id", ""),
        getattr(entry, "original_name", ""),
        getattr(entry, "name", ""),
    )
    haystack = " ".join(str(part or "") for part in parts).casefold()
    return (
        "child_lock" in haystack
        or "child lock" in haystack
        or "kindersicherung" in haystack
    )


def discover_child_lock_entities(hass: HomeAssistant, climate_ids: list[str]) -> list[str]:
    """Find the child-lock switch of each configured climate entity's device."""
    from homeassistant.helpers import entity_registry as er

    ent_reg = er.async_get(hass)
    discovered: list[str] = []
    seen: set[str] = set()
    for climate_id in climate_ids:
        climate = ent_reg.async_get(climate_id)
        if climate is None or not getattr(climate, "device_id", None):
            continue
        for candidate in er.async_entries_for_device(
            ent_reg, climate.device_id, include_disabled_entities=False
        ):
            if candidate.domain != "switch" or not _is_child_lock(candidate):
                continue
            if candidate.entity_id in seen:
                continue
            seen.add(candidate.entity_id)
            discovered.append(candidate.entity_id)
    return discovered


class ChildLockGuard:
    """Ensure child-lock switches stay on (setup once + event-driven)."""

    def __init__(self, hass: HomeAssistant, climate_ids: list[str]) -> None:
        self.hass = hass
        self.climate_ids = climate_ids
        self.entities: list[str] = []
        self._unsub: Any = None

    async def async_setup(self) -> None:
        from homeassistant.helpers.event import async_track_state_change_event

        try:
            self.entities = discover_child_lock_entities(self.hass, self.climate_ids)
        except Exception:  # noqa: BLE001 - registry issues must not block setup
            _LOGGER.exception("room_thermal: Kindersicherungs-Entitaeten nicht ermittelbar")
            return
        if not self.entities:
            return
        self._unsub = async_track_state_change_event(
            self.hass, self.entities, self._async_state_changed
        )
        await self._async_enforce_all()

    async def _async_enforce_all(self) -> None:
        for entity_id in self.entities:
            await self._async_enforce(entity_id)

    async def _async_enforce(self, entity_id: str | None) -> None:
        if not entity_id:
            return
        state = self.hass.states.get(entity_id)
        if state is None or state.state != _STATE_OFF:
            return
        try:
            await self.hass.services.async_call(
                "switch", "turn_on", {"entity_id": entity_id}, blocking=False
            )
            _LOGGER.info("room_thermal: Kindersicherung %s aktiviert", entity_id)
        except Exception as err:  # noqa: BLE001 - never fail the update on a write error
            _LOGGER.warning(
                "room_thermal: Kindersicherung %s konnte nicht aktiviert werden: %s",
                entity_id,
                err,
            )

    async def _async_state_changed(self, event: Any) -> None:
        new_state = event.data.get("new_state")
        if new_state is not None and new_state.state == _STATE_OFF:
            await self._async_enforce(event.data.get("entity_id"))

    def async_unload(self) -> None:
        if self._unsub is not None:
            try:
                self._unsub()
            except Exception:  # noqa: BLE001 - unsub must never block unload
                pass
            self._unsub = None
