"""Config and options flow for Raum-Thermik."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.util import slugify

from .const import (
    CONF_CLIMATE_ENTITY,
    CONF_ECO_ENTITY,
    CONF_KIND,
    CONF_KIND_HOUSE,
    CONF_KIND_ROOM,
    CONF_OUTDOOR_SENSOR,
    CONF_ROOM_NAME,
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
    DEFAULT_SAFETY_MARGIN,
    DEFAULT_MAX_LEAD_MIN,
    DEFAULT_SENSOR_MAX_AGE_MIN,
    DEFAULT_BACKFILL_DAYS,
    DEFAULT_TEMP_OFFSET,
    DOMAIN,
)


def _entity_selector(domains: list[str], multiple: bool = False) -> selector.EntitySelector:
    return selector.EntitySelector(selector.EntitySelectorConfig(domain=domains, multiple=multiple))


def _default_number(value: Any, default: float) -> float:
    """Keep explicit 0 values; only fall back when no value is stored."""
    return float(default) if value is None else float(value)


def _default_int(value: Any, default: int) -> int:
    """Keep explicit 0 values; only fall back when no value is stored."""
    return int(default) if value is None else int(value)


def _parse_backfill_days(value: Any) -> int | None:
    """Validate backfill_days in the supported 0..180 range."""
    try:
        days = int(value)
    except (TypeError, ValueError):
        return None
    if days < 0 or days > 180:
        return None
    return days


def _parse_max_lead_min(value: Any) -> int | None:
    """Validate max_lead_min in the supported 30..1440 range."""
    try:
        minutes = int(value)
    except (TypeError, ValueError):
        return None
    if minutes < 30 or minutes > 1440:
        return None
    return minutes


def _house_schema(defaults: dict[str, Any]) -> vol.Schema:
    outdoor = defaults.get(CONF_OUTDOOR_SENSOR)
    fields: dict[Any, Any] = {}
    if outdoor:
        fields[vol.Required(CONF_OUTDOOR_SENSOR, default=outdoor)] = _entity_selector(["sensor"])
    else:
        fields[vol.Required(CONF_OUTDOOR_SENSOR)] = _entity_selector(["sensor"])
    fields[
        vol.Optional(
            CONF_SAFETY_MARGIN,
            default=_default_number(defaults.get(CONF_SAFETY_MARGIN), DEFAULT_SAFETY_MARGIN),
        )
    ] = selector.NumberSelector(
        selector.NumberSelectorConfig(min=0, max=120, step=1, mode="box", unit_of_measurement="min")
    )
    for key, kind in (
        (CONF_INFLUX_URL, "url"),
        (CONF_INFLUX_DB, "text"),
        (CONF_INFLUX_USER, "text"),
        (CONF_INFLUX_PASSWORD, "password"),
    ):
        value = defaults.get(key)
        kwargs: dict[str, Any] = {}
        if value:
            kwargs["description"] = {"suggested_value": value}
        if kind == "url":
            fields[vol.Optional(key, **kwargs)] = selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.URL))
        elif kind == "password":
            fields[vol.Optional(key, **kwargs)] = selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD))
        else:
            fields[vol.Optional(key, **kwargs)] = selector.TextSelector()
    return vol.Schema(fields)


def _room_schema(defaults: dict[str, Any], include_name: bool = True) -> vol.Schema:
    fields: dict[Any, Any] = {}
    if include_name:
        name = defaults.get(CONF_ROOM_NAME, "")
        if name:
            fields[vol.Required(CONF_ROOM_NAME, default=name)] = selector.TextSelector()
        else:
            fields[vol.Required(CONF_ROOM_NAME)] = selector.TextSelector()
    climates = _clean_entity_list(defaults.get(CONF_CLIMATE_ENTITY))
    if climates:
        fields[vol.Required(CONF_CLIMATE_ENTITY, default=climates)] = _entity_selector(["climate"], multiple=True)
    else:
        fields[vol.Required(CONF_CLIMATE_ENTITY)] = _entity_selector(["climate"], multiple=True)
    for key, domains, multiple in (
        (CONF_TEMP_SENSOR, ["sensor"], False),
        (CONF_TARGET_ENTITY, ["number", "input_number"], False),
        (CONF_ECO_ENTITY, ["number", "input_number"], False),
        (CONF_VALVE_ENTITY, ["sensor"], True),
    ):
        value = defaults.get(key)
        if multiple:
            value = _clean_entity_list(value)
        kwargs: dict[str, Any] = {}
        if value:
            kwargs["description"] = {"suggested_value": value}
        fields[vol.Optional(key, **kwargs)] = _entity_selector(domains, multiple=multiple)
    fields[
        vol.Optional(
            CONF_SENSOR_BIAS,
            default=bool(defaults.get(CONF_SENSOR_BIAS, False)),
        )
    ] = selector.BooleanSelector()
    fields[
        vol.Optional(
            CONF_SENSOR_MAX_AGE,
            default=_default_int(defaults.get(CONF_SENSOR_MAX_AGE), DEFAULT_SENSOR_MAX_AGE_MIN),
        )
    ] = selector.NumberSelector(
        selector.NumberSelectorConfig(min=1, max=1440, step=1, mode="box", unit_of_measurement="min")
    )
    backfill_default = max(
        0,
        min(180, _default_int(defaults.get(CONF_BACKFILL_DAYS), DEFAULT_BACKFILL_DAYS)),
    )
    fields[
        vol.Optional(CONF_BACKFILL_DAYS, default=backfill_default)
    ] = selector.NumberSelector(
        selector.NumberSelectorConfig(min=0, max=180, step=1, mode="box", unit_of_measurement="d")
    )
    fields[
        vol.Optional(
            CONF_TEMP_OFFSET,
            default=_default_number(defaults.get(CONF_TEMP_OFFSET), DEFAULT_TEMP_OFFSET),
        )
    ] = selector.NumberSelector(
        selector.NumberSelectorConfig(min=-10, max=10, step=0.1, mode="box", unit_of_measurement="K")
    )
    max_lead_default = max(
        30,
        min(1440, _default_int(defaults.get(CONF_MAX_LEAD_MIN), DEFAULT_MAX_LEAD_MIN)),
    )
    fields[
        vol.Optional(CONF_MAX_LEAD_MIN, default=max_lead_default)
    ] = selector.NumberSelector(
        selector.NumberSelectorConfig(min=30, max=1440, step=1, mode="box", unit_of_measurement="min")
    )
    return vol.Schema(fields)


def _clean_optional(value: Any) -> str | None:
    if value in (None, ""):
        return None
    return str(value)


def _clean_entity_list(value: Any) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, str):
        return [value]
    try:
        return [str(item) for item in value if item not in (None, "")]
    except TypeError:
        return [str(value)]


class RoomThermalConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Set up the house settings once and add rooms through the UI."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> dict[str, Any]:
        return self.async_show_menu(step_id="user", menu_options=["house", "room"])

    async def async_step_house(self, user_input: dict[str, Any] | None = None) -> dict[str, Any]:
        if user_input is not None:
            await self.async_set_unique_id("house")
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title="Raum-Thermik (Haus)",
                data={
                    CONF_KIND: CONF_KIND_HOUSE,
                    CONF_OUTDOOR_SENSOR: user_input[CONF_OUTDOOR_SENSOR],
                    CONF_SAFETY_MARGIN: float(user_input.get(CONF_SAFETY_MARGIN, DEFAULT_SAFETY_MARGIN)),
                    CONF_INFLUX_URL: _clean_optional(user_input.get(CONF_INFLUX_URL)),
                    CONF_INFLUX_DB: _clean_optional(user_input.get(CONF_INFLUX_DB)),
                    CONF_INFLUX_USER: _clean_optional(user_input.get(CONF_INFLUX_USER)),
                    CONF_INFLUX_PASSWORD: _clean_optional(user_input.get(CONF_INFLUX_PASSWORD)),
                },
            )
        return self.async_show_form(step_id="house", data_schema=_house_schema({}))

    async def async_step_room(self, user_input: dict[str, Any] | None = None) -> dict[str, Any]:
        errors: dict[str, str] = {}
        if user_input is not None:
            name = str(user_input.get(CONF_ROOM_NAME, "")).strip()
            backfill_days = _parse_backfill_days(
                user_input.get(CONF_BACKFILL_DAYS, DEFAULT_BACKFILL_DAYS)
            )
            if not name:
                errors[CONF_ROOM_NAME] = "name_required"
            if backfill_days is None:
                errors[CONF_BACKFILL_DAYS] = "backfill_days_range"
            max_lead_min = _parse_max_lead_min(
                user_input.get(CONF_MAX_LEAD_MIN, DEFAULT_MAX_LEAD_MIN)
            )
            if max_lead_min is None:
                errors[CONF_MAX_LEAD_MIN] = "max_lead_min_range"
            if not errors:
                await self.async_set_unique_id(f"room_{slugify(name)}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=name,
                    data={
                        CONF_KIND: CONF_KIND_ROOM,
                        CONF_ROOM_NAME: name,
                        CONF_CLIMATE_ENTITY: _clean_entity_list(user_input.get(CONF_CLIMATE_ENTITY)),
                        CONF_TEMP_SENSOR: _clean_optional(user_input.get(CONF_TEMP_SENSOR)),
                        CONF_TARGET_ENTITY: _clean_optional(user_input.get(CONF_TARGET_ENTITY)),
                        CONF_ECO_ENTITY: _clean_optional(user_input.get(CONF_ECO_ENTITY)),
                        CONF_VALVE_ENTITY: _clean_entity_list(user_input.get(CONF_VALVE_ENTITY)),
                        CONF_SENSOR_BIAS: bool(user_input.get(CONF_SENSOR_BIAS, False)),
                        CONF_SENSOR_MAX_AGE: int(user_input.get(CONF_SENSOR_MAX_AGE, DEFAULT_SENSOR_MAX_AGE_MIN)),
                        CONF_BACKFILL_DAYS: backfill_days,
                        CONF_TEMP_OFFSET: float(user_input.get(CONF_TEMP_OFFSET, DEFAULT_TEMP_OFFSET)),
                        CONF_MAX_LEAD_MIN: max_lead_min,
                    },
                )
        return self.async_show_form(
            step_id="room",
            data_schema=_room_schema(user_input or {}),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: config_entries.ConfigEntry) -> config_entries.OptionsFlow:
        return RoomThermalOptionsFlow()


class RoomThermalOptionsFlow(config_entries.OptionsFlow):
    """Edit an existing house/room entry."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> dict[str, Any]:
        cfg = {**self.config_entry.data, **self.config_entry.options}
        is_house = cfg.get(CONF_KIND) == CONF_KIND_HOUSE
        errors: dict[str, str] = {}
        if user_input is not None:
            if is_house:
                return self.async_create_entry(
                    data={
                        CONF_OUTDOOR_SENSOR: user_input[CONF_OUTDOOR_SENSOR],
                        CONF_SAFETY_MARGIN: float(user_input.get(CONF_SAFETY_MARGIN, DEFAULT_SAFETY_MARGIN)),
                        CONF_INFLUX_URL: _clean_optional(user_input.get(CONF_INFLUX_URL)),
                        CONF_INFLUX_DB: _clean_optional(user_input.get(CONF_INFLUX_DB)),
                        CONF_INFLUX_USER: _clean_optional(user_input.get(CONF_INFLUX_USER)),
                        CONF_INFLUX_PASSWORD: _clean_optional(user_input.get(CONF_INFLUX_PASSWORD)) or cfg.get(CONF_INFLUX_PASSWORD),
                    }
                )
            backfill_days = _parse_backfill_days(
                user_input.get(CONF_BACKFILL_DAYS, DEFAULT_BACKFILL_DAYS)
            )
            if backfill_days is None:
                errors[CONF_BACKFILL_DAYS] = "backfill_days_range"
            max_lead_min = _parse_max_lead_min(
                user_input.get(CONF_MAX_LEAD_MIN, DEFAULT_MAX_LEAD_MIN)
            )
            if max_lead_min is None:
                errors[CONF_MAX_LEAD_MIN] = "max_lead_min_range"
            if not errors:
                return self.async_create_entry(
                    data={
                        CONF_CLIMATE_ENTITY: _clean_entity_list(user_input.get(CONF_CLIMATE_ENTITY)),
                        CONF_TEMP_SENSOR: _clean_optional(user_input.get(CONF_TEMP_SENSOR)),
                        CONF_TARGET_ENTITY: _clean_optional(user_input.get(CONF_TARGET_ENTITY)),
                        CONF_ECO_ENTITY: _clean_optional(user_input.get(CONF_ECO_ENTITY)),
                        CONF_VALVE_ENTITY: _clean_entity_list(user_input.get(CONF_VALVE_ENTITY)),
                        CONF_SENSOR_BIAS: bool(user_input.get(CONF_SENSOR_BIAS, False)),
                        CONF_SENSOR_MAX_AGE: int(user_input.get(CONF_SENSOR_MAX_AGE, DEFAULT_SENSOR_MAX_AGE_MIN)),
                        CONF_BACKFILL_DAYS: backfill_days,
                        CONF_TEMP_OFFSET: float(user_input.get(CONF_TEMP_OFFSET, DEFAULT_TEMP_OFFSET)),
                        CONF_MAX_LEAD_MIN: max_lead_min,
                    }
                )
        schema = _house_schema(cfg) if is_house else _room_schema(cfg, include_name=False)
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
