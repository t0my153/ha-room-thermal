"""Diagnostics support for Raum-Thermik."""
from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if coordinator is None:
        return {"entry": {**entry.data, **entry.options}}
    return {
        "entry": {**entry.data, **entry.options},
        "analysis": coordinator.data,
        "model": coordinator.model.to_dict(),
    }
