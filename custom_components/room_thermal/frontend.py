"""Static frontend asset for the Raum-Thermik Lovelace card."""
from __future__ import annotations

import logging
from pathlib import Path

from homeassistant.core import HomeAssistant

from .const import DOMAIN, VERSION

_LOGGER = logging.getLogger(__name__)

CARD_FILENAME = "room_thermal_card.js"
CARD_URL = f"/{DOMAIN}/{CARD_FILENAME}"
_REGISTERED_KEY = f"{DOMAIN}_frontend_registered"


def card_path() -> Path:
    """Absolute path to the bundled card JavaScript file."""
    return Path(__file__).parent / "frontend" / CARD_FILENAME


async def async_register_frontend(hass: HomeAssistant) -> None:
    """Register the card once per Home Assistant run; never raise."""
    if hass.data.get(_REGISTERED_KEY):
        return
    try:
        path = card_path()
        if not path.is_file():
            _LOGGER.warning("Raum-Thermik: card file not found at %s", path)
            return

        from homeassistant.components.frontend import add_extra_js_url
        from homeassistant.components.http import StaticPathConfig

        await hass.http.async_register_static_paths(
            [StaticPathConfig(CARD_URL, str(path), False)]
        )
        add_extra_js_url(hass, f"{CARD_URL}?v={VERSION}")
        hass.data[_REGISTERED_KEY] = True
    except Exception:  # noqa: BLE001 - setup must not break on UI errors
        _LOGGER.exception("Raum-Thermik: failed to register frontend card")
