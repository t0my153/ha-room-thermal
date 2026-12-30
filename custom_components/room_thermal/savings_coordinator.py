"""House gas tracker coordinator (v1.2.0, read-only, gas only).

Queries InfluxDB daily aggregates for the two "heute" gas counters and the
outdoor temperature, then applies the pure formulas from savings.py. No writes
to any heating entity, no automations, no switches.
"""
from __future__ import annotations

import logging
from datetime import datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    CONF_GAS_HEATING_ENTITY,
    CONF_GAS_KWH_PER_M3,
    CONF_GAS_PRICE_EUR_PER_KWH,
    CONF_GAS_WW_ENTITY,
    CONF_INFLUX_DB,
    CONF_INFLUX_PASSWORD,
    CONF_INFLUX_URL,
    CONF_INFLUX_USER,
    CONF_OUTDOOR_SENSOR,
    DEFAULT_GAS_HEATING_ENTITY,
    DEFAULT_GAS_KWH_PER_M3,
    DEFAULT_GAS_PRICE_EUR_PER_KWH,
    DEFAULT_GAS_WW_ENTITY,
    DOMAIN,
)
from .simulator import build_simulator, unavailable_simulator
from .savings import (
    GAS_BASELINE_START,
    GATE_START,
    TZ_NAME,
    build_daily_records,
    build_summary,
    daily_buckets_from_rows,
    parse_influx_values,
)

_LOGGER = logging.getLogger(__name__)

SAVINGS_UPDATE_INTERVAL = timedelta(minutes=15)
GAS_MEASUREMENT = "m³"
TEMP_MEASUREMENT = "°C"


def savings_data_key(entry_id: str) -> str:
    """Key under hass.data[DOMAIN] holding the house gas tracker coordinator."""
    return f"{entry_id}_savings"


def _tag_for(entity_id: str) -> str:
    tag = entity_id.split(".", 1)[1] if "." in entity_id else entity_id
    return tag.replace("'", "\\'")


def _agg_query(measurement: str, entity_id: str, agg: str, start_s: str, end_s: str) -> str:
    tag = _tag_for(entity_id)
    return (
        f'SELECT {agg}("value") AS "v", count("value") AS "n" '
        f'FROM "{measurement}" '
        f"WHERE \"entity_id\"='{tag}' AND time >= '{start_s}' AND time < '{end_s}' "
        f"GROUP BY time(1d) tz('{TZ_NAME}')"
    )


def _float_or(value: Any, default: float) -> float:
    try:
        return float(value) if value not in (None, "") else default
    except (TypeError, ValueError):
        return default


class HouseSavingsCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Read-only gas tracker for the house entry."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN} gas_tracker",
            update_interval=SAVINGS_UPDATE_INTERVAL,
        )
        self.data = build_summary(issues=("not_loaded",))
        self.data["simulator"] = unavailable_simulator("not_loaded")

    def _config(self) -> dict[str, Any]:
        return {**self.entry.data, **self.entry.options}

    async def _query(
        self, session: Any, url: str, auth: Any, db: str, query: str
    ) -> list[dict[str, Any]]:
        import aiohttp

        async with session.get(
            url,
            params={"db": db, "q": query},
            auth=auth,
            timeout=aiohttp.ClientTimeout(total=60),
        ) as resp:
            resp.raise_for_status()
            payload = await resp.json(content_type=None)
        return parse_influx_values(payload)

    async def _fetch(
        self, config: dict[str, Any], now: datetime, issues: list[str]
    ) -> tuple[dict, dict, dict]:
        import aiohttp
        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        url = str(config.get(CONF_INFLUX_URL) or "").rstrip("/") + "/query"
        db = str(config.get(CONF_INFLUX_DB) or "")
        user = config.get(CONF_INFLUX_USER) or ""
        password = config.get(CONF_INFLUX_PASSWORD) or ""
        session = async_get_clientsession(self.hass)
        auth = aiohttp.BasicAuth(str(user), str(password)) if user or password else None

        tz = ZoneInfo(TZ_NAME)
        start_day = min(GAS_BASELINE_START, GATE_START, now.astimezone(tz).date()) - timedelta(days=2)
        start_local = datetime.combine(start_day, time.min, tzinfo=tz)
        start_s = start_local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        end_s = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        heating_entity = config.get(CONF_GAS_HEATING_ENTITY) or DEFAULT_GAS_HEATING_ENTITY
        ww_entity = config.get(CONF_GAS_WW_ENTITY) or DEFAULT_GAS_WW_ENTITY
        outdoor_entity = config.get(CONF_OUTDOOR_SENSOR)

        heating_daily: dict = {}
        ww_daily: dict = {}
        weather_daily: dict = {}

        for label, entity, measurement, mode, target in (
            ("heating", heating_entity, GAS_MEASUREMENT, "max", "heating"),
            ("ww", ww_entity, GAS_MEASUREMENT, "max", "ww"),
        ):
            try:
                rows = await self._query(
                    session,
                    url,
                    auth,
                    db,
                    _agg_query(measurement, str(entity), "max", start_s, end_s),
                )
                buckets = daily_buckets_from_rows(rows, mode=mode, tz_name=TZ_NAME)
            except Exception as err:  # noqa: BLE001 - keep partial data alive
                _LOGGER.warning("room_thermal Gas-Tracker %s-Abfrage fehlgeschlagen: %s", label, err)
                issues.append(f"influx_error_{label}")
                buckets = {}
            if target == "heating":
                heating_daily = buckets
            else:
                ww_daily = buckets

        if not outdoor_entity:
            issues.append("outdoor_sensor_not_configured")
        else:
            try:
                rows = await self._query(
                    session,
                    url,
                    auth,
                    db,
                    _agg_query(TEMP_MEASUREMENT, str(outdoor_entity), "mean", start_s, end_s),
                )
                weather_daily = daily_buckets_from_rows(rows, mode="mean", tz_name=TZ_NAME)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("room_thermal Gas-Tracker Wetter-Abfrage fehlgeschlagen: %s", err)
                issues.append("influx_error_weather")
                weather_daily = {}

        return heating_daily, ww_daily, weather_daily

    async def _async_update_data(self) -> dict[str, Any]:
        config = self._config()
        now = dt_util.utcnow()
        issues: list[str] = []
        heating_daily: dict = {}
        ww_daily: dict = {}
        weather_daily: dict = {}
        if not (config.get(CONF_INFLUX_URL) and config.get(CONF_INFLUX_DB)):
            issues.append("influx_not_configured")
        else:
            try:
                heating_daily, ww_daily, weather_daily = await self._fetch(config, now, issues)
            except Exception as err:  # noqa: BLE001 - never crash the sensor
                _LOGGER.warning("room_thermal Gas-Tracker Abfrage fehlgeschlagen: %s", err)
                issues.append("influx_query_failed")
        kwh_per_m3 = _float_or(config.get(CONF_GAS_KWH_PER_M3), DEFAULT_GAS_KWH_PER_M3)
        price = _float_or(config.get(CONF_GAS_PRICE_EUR_PER_KWH), DEFAULT_GAS_PRICE_EUR_PER_KWH)
        summary = build_summary(
            heating_daily=heating_daily,
            ww_daily=ww_daily,
            weather_daily=weather_daily,
            now=now,
            tz_name=TZ_NAME,
            kwh_per_m3=kwh_per_m3,
            price_eur_per_kwh=price,
            issues=issues,
        )
        summary["simulator"] = self._build_simulator(
            heating_daily,
            ww_daily,
            weather_daily,
            now,
            data_basis_ok=bool(summary.get("data_basis_ok")),
            kwh_per_m3=kwh_per_m3,
            price_eur_per_kwh=price,
        )
        return summary

    def _build_simulator(
        self,
        heating_daily: dict,
        ww_daily: dict,
        weather_daily: dict,
        now: datetime,
        *,
        data_basis_ok: bool,
        kwh_per_m3: float,
        price_eur_per_kwh: float,
    ) -> dict[str, Any]:
        """Read-only what-if simulator; isolated so the gas tracker never breaks."""
        try:
            records = build_daily_records(
                heating_daily, ww_daily, weather_daily, now, tz_name=TZ_NAME
            )
            return build_simulator(
                records,
                now=now,
                tz_name=TZ_NAME,
                kwh_per_m3=kwh_per_m3,
                price_eur_per_kwh=price_eur_per_kwh,
                data_basis_ok=data_basis_ok,
            )
        except Exception as err:  # noqa: BLE001 - keep gas tracker alive
            _LOGGER.warning("room_thermal Spar-Simulator fehlgeschlagen: %s", err)
            try:
                return unavailable_simulator(
                    "simulator_error", data_basis_ok=data_basis_ok
                )
            except Exception:  # noqa: BLE001 - absolute last resort
                return {
                    "source": "unavailable",
                    "available": False,
                    "data_days": 0,
                    "data_basis_ok": data_basis_ok,
                    "model": {"available": False, "source": "unavailable"},
                    "backtest": {"available": False},
                    "scenarios": [],
                    "disclaimers": [],
                    "message": "Spar-Simulator nicht verfuegbar; keine Schaetzung.",
                }
