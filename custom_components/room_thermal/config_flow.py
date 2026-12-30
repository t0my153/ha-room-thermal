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
    CONF_HEATER_SWITCH,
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
    CONF_SCHEDULE_WEEKDAY_START,
    CONF_SCHEDULE_WEEKDAY_END,
    CONF_SCHEDULE_WEEKEND_START,
    CONF_SCHEDULE_WEEKEND_END,
    CONF_PREHEAT_ENABLED,
    CONF_WRITE_SCRIPT,
    CONF_PRESENCE_CALENDAR,
    CONF_PRESENCE_PERSONS,
    CONF_PRESENCE_ADULTS,
    CONF_PRESENCE_PERSON,
    CONF_PLANT_BOILER_CLIMATE,
    CONF_PLANT_FLOW_SENSOR,
    CONF_PLANT_WW_SENSOR,
    CONF_PLANT_PUMP_SWITCH,
    CONF_PLANT_HYDRAULIC_SENSOR,
    CONF_PLANT_BOILER_DEMAND_TARGET,
    CONF_PLANT_BOILER_IDLE_TARGET,
    CONF_PLANT_WW_THRESHOLD,
    CONF_PLANT_PUMP_ON_ABOVE,
    CONF_PLANT_PUMP_OFF_BELOW,
    CONF_GAS_HEATING_ENTITY,
    CONF_GAS_WW_ENTITY,
    CONF_GAS_PRICE_EUR_PER_KWH,
    CONF_GAS_KWH_PER_M3,
    DEFAULT_GAS_HEATING_ENTITY,
    DEFAULT_GAS_WW_ENTITY,
    DEFAULT_GAS_PRICE_EUR_PER_KWH,
    DEFAULT_GAS_KWH_PER_M3,
    DEFAULT_PLANT_BOILER_CLIMATE,
    DEFAULT_PLANT_FLOW_SENSOR,
    DEFAULT_PLANT_WW_SENSOR,
    DEFAULT_PLANT_PUMP_SWITCH,
    DEFAULT_PLANT_HYDRAULIC_SENSOR,
    DEFAULT_PLANT_BOILER_DEMAND_TARGET,
    DEFAULT_PLANT_BOILER_IDLE_TARGET,
    DEFAULT_PLANT_WW_THRESHOLD,
    DEFAULT_PLANT_PUMP_ON_ABOVE,
    DEFAULT_PLANT_PUMP_OFF_BELOW,
    DEFAULT_SAFETY_MARGIN,
    DEFAULT_MAX_LEAD_MIN,
    DEFAULT_SENSOR_MAX_AGE_MIN,
    DEFAULT_BACKFILL_DAYS,
    DEFAULT_TEMP_OFFSET,
    DEFAULT_SCHEDULE_WEEKDAY_START,
    DEFAULT_SCHEDULE_WEEKDAY_END,
    DEFAULT_SCHEDULE_WEEKEND_START,
    DEFAULT_SCHEDULE_WEEKEND_END,
    DEFAULT_PREHEAT_ENABLED,
    DEFAULT_WRITE_SCRIPT,
    DOMAIN,
)
from .control import parse_hhmm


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


SCHEDULE_FIELDS = (
    (CONF_SCHEDULE_WEEKDAY_START, False, DEFAULT_SCHEDULE_WEEKDAY_START),
    (CONF_SCHEDULE_WEEKDAY_END, True, DEFAULT_SCHEDULE_WEEKDAY_END),
    (CONF_SCHEDULE_WEEKEND_START, False, DEFAULT_SCHEDULE_WEEKEND_START),
    (CONF_SCHEDULE_WEEKEND_END, True, DEFAULT_SCHEDULE_WEEKEND_END),
)


def _validate_schedule(user_input: dict[str, Any], errors: dict[str, str]) -> dict[str, str]:
    """Validate the four schedule strings; return normalised HH:MM values."""
    values: dict[str, str] = {}
    for key, is_end, default in SCHEDULE_FIELDS:
        raw = user_input.get(key, default)
        try:
            minutes = parse_hhmm(str(raw))
        except ValueError:
            errors[key] = "schedule_time_invalid"
            continue
        if not is_end and minutes >= 1440:
            errors[key] = "schedule_time_invalid"
            continue
        values[key] = f"{minutes // 60:02d}:{minutes % 60:02d}"
    return values


PLANT_ENTITIES = (
    (CONF_PLANT_BOILER_CLIMATE, ["climate"], DEFAULT_PLANT_BOILER_CLIMATE),
    (CONF_PLANT_FLOW_SENSOR, ["sensor"], DEFAULT_PLANT_FLOW_SENSOR),
    (CONF_PLANT_WW_SENSOR, ["sensor"], DEFAULT_PLANT_WW_SENSOR),
    (CONF_PLANT_PUMP_SWITCH, ["switch"], DEFAULT_PLANT_PUMP_SWITCH),
    (
        CONF_PLANT_HYDRAULIC_SENSOR,
        ["binary_sensor"],
        DEFAULT_PLANT_HYDRAULIC_SENSOR,
    ),
)

PLANT_NUMBERS = (
    (CONF_PLANT_BOILER_DEMAND_TARGET, DEFAULT_PLANT_BOILER_DEMAND_TARGET, 5, 30, 0.5),
    (CONF_PLANT_BOILER_IDLE_TARGET, DEFAULT_PLANT_BOILER_IDLE_TARGET, 5, 30, 0.5),
    (CONF_PLANT_WW_THRESHOLD, DEFAULT_PLANT_WW_THRESHOLD, 30, 70, 1),
    (CONF_PLANT_PUMP_ON_ABOVE, DEFAULT_PLANT_PUMP_ON_ABOVE, 10, 70, 0.1),
    (CONF_PLANT_PUMP_OFF_BELOW, DEFAULT_PLANT_PUMP_OFF_BELOW, 10, 70, 0.1),
)


def _plant_house_values(user_input: dict[str, Any]) -> dict[str, Any]:
    """Plant-model options for house entries; defaults match the live HA setup."""
    values: dict[str, Any] = {}
    for key, _domains, default in PLANT_ENTITIES:
        values[key] = _clean_optional(user_input.get(key)) or default
    for key, default, _min, _max, _step in PLANT_NUMBERS:
        raw = user_input.get(key, default)
        try:
            values[key] = float(raw) if raw not in (None, "") else float(default)
        except (TypeError, ValueError):
            values[key] = float(default)
    return values


GAS_ENTITIES = (
    (CONF_GAS_HEATING_ENTITY, DEFAULT_GAS_HEATING_ENTITY),
    (CONF_GAS_WW_ENTITY, DEFAULT_GAS_WW_ENTITY),
)


def _gas_house_values(user_input: dict[str, Any]) -> dict[str, Any]:
    """Read-only gas tracker options; defaults match the live HA gas counters."""
    values: dict[str, Any] = {}
    for key, default in GAS_ENTITIES:
        values[key] = _clean_optional(user_input.get(key)) or default
    try:
        price = float(user_input.get(CONF_GAS_PRICE_EUR_PER_KWH, DEFAULT_GAS_PRICE_EUR_PER_KWH))
    except (TypeError, ValueError):
        price = DEFAULT_GAS_PRICE_EUR_PER_KWH
    if price < 0:
        price = DEFAULT_GAS_PRICE_EUR_PER_KWH
    values[CONF_GAS_PRICE_EUR_PER_KWH] = price
    try:
        factor = float(user_input.get(CONF_GAS_KWH_PER_M3, DEFAULT_GAS_KWH_PER_M3))
    except (TypeError, ValueError):
        factor = DEFAULT_GAS_KWH_PER_M3
    if factor <= 0:
        factor = DEFAULT_GAS_KWH_PER_M3
    values[CONF_GAS_KWH_PER_M3] = factor
    return values


def _house_schema(defaults: dict[str, Any]) -> vol.Schema:
    outdoor = defaults.get(CONF_OUTDOOR_SENSOR)
    fields: dict[Any, Any] = {}
    if outdoor:
        fields[vol.Required(CONF_OUTDOOR_SENSOR, default=outdoor)] = _entity_selector(["sensor"])
    else:
        fields[vol.Required(CONF_OUTDOOR_SENSOR)] = _entity_selector(["sensor"])
    presence_calendar = _clean_optional(defaults.get(CONF_PRESENCE_CALENDAR))
    if presence_calendar:
        fields[vol.Optional(CONF_PRESENCE_CALENDAR, description={"suggested_value": presence_calendar})] = _entity_selector(["calendar"])
    else:
        fields[vol.Optional(CONF_PRESENCE_CALENDAR)] = _entity_selector(["calendar"])
    presence_persons = _clean_optional(defaults.get(CONF_PRESENCE_PERSONS))
    persons_kwargs: dict[str, Any] = {}
    if presence_persons:
        persons_kwargs["description"] = {"suggested_value": presence_persons}
    fields[vol.Optional(CONF_PRESENCE_PERSONS, **persons_kwargs)] = selector.TextSelector()
    presence_adults = _clean_optional(defaults.get(CONF_PRESENCE_ADULTS))
    adults_kwargs: dict[str, Any] = {}
    if presence_adults:
        adults_kwargs["description"] = {"suggested_value": presence_adults}
    fields[vol.Optional(CONF_PRESENCE_ADULTS, **adults_kwargs)] = selector.TextSelector()
    fields[
        vol.Optional(
            CONF_SAFETY_MARGIN,
            default=_default_number(defaults.get(CONF_SAFETY_MARGIN), DEFAULT_SAFETY_MARGIN),
        )
    ] = selector.NumberSelector(
        selector.NumberSelectorConfig(min=0, max=120, step=1, mode="box", unit_of_measurement="min")
    )
    for key, domains, default in PLANT_ENTITIES:
        value = _clean_optional(defaults.get(key)) or default
        fields[
            vol.Optional(key, description={"suggested_value": value})
        ] = _entity_selector(domains)
    for key, default, min_value, max_value, step in PLANT_NUMBERS:
        fields[
            vol.Optional(
                key, default=_default_number(defaults.get(key), default)
            )
        ] = selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=min_value, max=max_value, step=step, mode="box"
            )
        )
    for key, default in GAS_ENTITIES:
        value = _clean_optional(defaults.get(key)) or default
        fields[
            vol.Optional(key, description={"suggested_value": value})
        ] = _entity_selector(["sensor"])
    fields[
        vol.Optional(
            CONF_GAS_PRICE_EUR_PER_KWH,
            default=_default_number(
                defaults.get(CONF_GAS_PRICE_EUR_PER_KWH), DEFAULT_GAS_PRICE_EUR_PER_KWH
            ),
        )
    ] = selector.NumberSelector(
        selector.NumberSelectorConfig(min=0, max=2, step=0.001, mode="box", unit_of_measurement="EUR/kWh")
    )
    fields[
        vol.Optional(
            CONF_GAS_KWH_PER_M3,
            default=_default_number(defaults.get(CONF_GAS_KWH_PER_M3), DEFAULT_GAS_KWH_PER_M3),
        )
    ] = selector.NumberSelector(
        selector.NumberSelectorConfig(min=1, max=15, step=0.1, mode="box", unit_of_measurement="kWh/m³")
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
        fields[vol.Optional(CONF_CLIMATE_ENTITY, default=climates)] = _entity_selector(["climate"], multiple=True)
    else:
        fields[vol.Optional(CONF_CLIMATE_ENTITY)] = _entity_selector(["climate"], multiple=True)
    heater_switch = _clean_optional(defaults.get(CONF_HEATER_SWITCH))
    heater_kwargs: dict[str, Any] = {}
    if heater_switch:
        heater_kwargs["description"] = {"suggested_value": heater_switch}
    fields[vol.Optional(CONF_HEATER_SWITCH, **heater_kwargs)] = _entity_selector(["switch"])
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
    for key, _is_end, default in SCHEDULE_FIELDS:
        fields[vol.Optional(key, default=str(defaults.get(key) or default))] = selector.TextSelector()
    fields[
        vol.Optional(
            CONF_PREHEAT_ENABLED,
            default=bool(defaults.get(CONF_PREHEAT_ENABLED, DEFAULT_PREHEAT_ENABLED)),
        )
    ] = selector.BooleanSelector()
    fields[
        vol.Optional(
            CONF_WRITE_SCRIPT,
            default=str(defaults.get(CONF_WRITE_SCRIPT) or DEFAULT_WRITE_SCRIPT),
        )
    ] = selector.TextSelector()
    presence_person = _clean_optional(defaults.get(CONF_PRESENCE_PERSON))
    person_kwargs: dict[str, Any] = {}
    if presence_person:
        person_kwargs["description"] = {"suggested_value": presence_person}
    fields[vol.Optional(CONF_PRESENCE_PERSON, **person_kwargs)] = selector.TextSelector()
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


def _validate_room_actuator(user_input: dict[str, Any], errors: dict[str, str]) -> None:
    """Require either TRV climate entities or a heater switch (and its sensor)."""
    climates = _clean_entity_list(user_input.get(CONF_CLIMATE_ENTITY))
    heater_switch = _clean_optional(user_input.get(CONF_HEATER_SWITCH))
    temp_sensor = _clean_optional(user_input.get(CONF_TEMP_SENSOR))
    if not climates and not heater_switch:
        errors[CONF_CLIMATE_ENTITY] = "climate_or_heater_required"
    if heater_switch and not temp_sensor:
        errors[CONF_TEMP_SENSOR] = "temp_sensor_required_for_switch"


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
                    CONF_PRESENCE_CALENDAR: _clean_optional(user_input.get(CONF_PRESENCE_CALENDAR)),
                    CONF_PRESENCE_PERSONS: _clean_optional(user_input.get(CONF_PRESENCE_PERSONS)),
                    CONF_PRESENCE_ADULTS: _clean_optional(user_input.get(CONF_PRESENCE_ADULTS)),
                    **_plant_house_values(user_input),
                    **_gas_house_values(user_input),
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
            schedule_values = _validate_schedule(user_input, errors)
            _validate_room_actuator(user_input, errors)
            if not errors:
                await self.async_set_unique_id(f"room_{slugify(name)}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=name,
                    data={
                        CONF_KIND: CONF_KIND_ROOM,
                        CONF_ROOM_NAME: name,
                        CONF_CLIMATE_ENTITY: _clean_entity_list(user_input.get(CONF_CLIMATE_ENTITY)),
                        CONF_HEATER_SWITCH: _clean_optional(user_input.get(CONF_HEATER_SWITCH)),
                        CONF_TEMP_SENSOR: _clean_optional(user_input.get(CONF_TEMP_SENSOR)),
                        CONF_TARGET_ENTITY: _clean_optional(user_input.get(CONF_TARGET_ENTITY)),
                        CONF_ECO_ENTITY: _clean_optional(user_input.get(CONF_ECO_ENTITY)),
                        CONF_VALVE_ENTITY: _clean_entity_list(user_input.get(CONF_VALVE_ENTITY)),
                        CONF_SENSOR_BIAS: bool(user_input.get(CONF_SENSOR_BIAS, False)),
                        CONF_SENSOR_MAX_AGE: int(user_input.get(CONF_SENSOR_MAX_AGE, DEFAULT_SENSOR_MAX_AGE_MIN)),
                        CONF_BACKFILL_DAYS: backfill_days,
                        CONF_TEMP_OFFSET: float(user_input.get(CONF_TEMP_OFFSET, DEFAULT_TEMP_OFFSET)),
                        CONF_MAX_LEAD_MIN: max_lead_min,
                        **schedule_values,
                        CONF_PREHEAT_ENABLED: bool(
                            user_input.get(CONF_PREHEAT_ENABLED, DEFAULT_PREHEAT_ENABLED)
                        ),
                        CONF_WRITE_SCRIPT: _clean_optional(user_input.get(CONF_WRITE_SCRIPT))
                        or DEFAULT_WRITE_SCRIPT,
                        CONF_PRESENCE_PERSON: _clean_optional(
                            user_input.get(CONF_PRESENCE_PERSON)
                        ),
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
                values = {
                    CONF_OUTDOOR_SENSOR: user_input[CONF_OUTDOOR_SENSOR],
                    CONF_SAFETY_MARGIN: float(user_input.get(CONF_SAFETY_MARGIN, DEFAULT_SAFETY_MARGIN)),
                    CONF_INFLUX_URL: _clean_optional(user_input.get(CONF_INFLUX_URL)),
                    CONF_INFLUX_DB: _clean_optional(user_input.get(CONF_INFLUX_DB)),
                    CONF_INFLUX_USER: _clean_optional(user_input.get(CONF_INFLUX_USER)),
                    CONF_INFLUX_PASSWORD: _clean_optional(user_input.get(CONF_INFLUX_PASSWORD)) or cfg.get(CONF_INFLUX_PASSWORD),
                    CONF_PRESENCE_CALENDAR: _clean_optional(user_input.get(CONF_PRESENCE_CALENDAR)),
                    CONF_PRESENCE_PERSONS: _clean_optional(user_input.get(CONF_PRESENCE_PERSONS)),
                    CONF_PRESENCE_ADULTS: _clean_optional(user_input.get(CONF_PRESENCE_ADULTS)),
                    **_plant_house_values(user_input),
                    **_gas_house_values(user_input),
                }
                return self.async_create_entry(
                    data={**self.config_entry.options, **values}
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
            schedule_values = _validate_schedule(user_input, errors)
            _validate_room_actuator(user_input, errors)
            if not errors:
                return self.async_create_entry(
                    data={
                        CONF_CLIMATE_ENTITY: _clean_entity_list(user_input.get(CONF_CLIMATE_ENTITY)),
                        CONF_HEATER_SWITCH: _clean_optional(user_input.get(CONF_HEATER_SWITCH)),
                        CONF_TEMP_SENSOR: _clean_optional(user_input.get(CONF_TEMP_SENSOR)),
                        CONF_TARGET_ENTITY: _clean_optional(user_input.get(CONF_TARGET_ENTITY)),
                        CONF_ECO_ENTITY: _clean_optional(user_input.get(CONF_ECO_ENTITY)),
                        CONF_VALVE_ENTITY: _clean_entity_list(user_input.get(CONF_VALVE_ENTITY)),
                        CONF_SENSOR_BIAS: bool(user_input.get(CONF_SENSOR_BIAS, False)),
                        CONF_SENSOR_MAX_AGE: int(user_input.get(CONF_SENSOR_MAX_AGE, DEFAULT_SENSOR_MAX_AGE_MIN)),
                        CONF_BACKFILL_DAYS: backfill_days,
                        CONF_TEMP_OFFSET: float(user_input.get(CONF_TEMP_OFFSET, DEFAULT_TEMP_OFFSET)),
                        CONF_MAX_LEAD_MIN: max_lead_min,
                        **schedule_values,
                        CONF_PREHEAT_ENABLED: bool(
                            user_input.get(CONF_PREHEAT_ENABLED, DEFAULT_PREHEAT_ENABLED)
                        ),
                        CONF_WRITE_SCRIPT: _clean_optional(user_input.get(CONF_WRITE_SCRIPT))
                        or DEFAULT_WRITE_SCRIPT,
                        CONF_PRESENCE_PERSON: _clean_optional(
                            user_input.get(CONF_PRESENCE_PERSON)
                        ),
                    }
                )
        schema = _house_schema(cfg) if is_house else _room_schema(cfg, include_name=False)
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
