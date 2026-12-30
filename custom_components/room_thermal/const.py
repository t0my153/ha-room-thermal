"""Constants for the Raum-Thermik integration."""
from __future__ import annotations

DOMAIN = "room_thermal"
NAME = "Raum-Thermik"
VERSION = "1.3.1"

CONF_KIND = "kind"
CONF_KIND_HOUSE = "house"
CONF_KIND_ROOM = "room"

CONF_ROOM_NAME = "room_name"
CONF_CLIMATE_ENTITY = "climate_entity"
CONF_HEATER_SWITCH = "heater_switch"
CONF_TEMP_SENSOR = "temp_sensor"
CONF_TARGET_ENTITY = "target_entity"
CONF_ECO_ENTITY = "eco_entity"
CONF_VALVE_ENTITY = "valve_entity"
CONF_TEMP_OFFSET = "temp_offset"
CONF_SENSOR_BIAS = "sensor_bias_mode"
CONF_SENSOR_MAX_AGE = "sensor_max_age_min"
CONF_BACKFILL_DAYS = "backfill_days"
CONF_INFLUX_URL = "influx_url"
CONF_INFLUX_DB = "influx_db"
CONF_INFLUX_USER = "influx_user"
CONF_INFLUX_PASSWORD = "influx_password"

CONF_OUTDOOR_SENSOR = "outdoor_sensor"
CONF_SAFETY_MARGIN = "safety_margin_min"
CONF_MAX_LEAD_MIN = "max_lead_min"

CONF_SCHEDULE_WEEKDAY_START = "schedule_weekday_start"
CONF_SCHEDULE_WEEKDAY_END = "schedule_weekday_end"
CONF_SCHEDULE_WEEKEND_START = "schedule_weekend_start"
CONF_SCHEDULE_WEEKEND_END = "schedule_weekend_end"
CONF_PREHEAT_ENABLED = "preheat_enabled"
CONF_WRITE_SCRIPT = "write_script"

CONF_PRESENCE_CALENDAR = "presence_calendar"
CONF_PRESENCE_PERSONS = "presence_persons"
CONF_PRESENCE_ADULTS = "presence_adults"
CONF_PRESENCE_PERSON = "presence_person"

CONF_PLANT_BOILER_CLIMATE = "plant_boiler_climate"
CONF_PLANT_FLOW_SENSOR = "plant_flow_sensor"
CONF_PLANT_WW_SENSOR = "plant_ww_sensor"
CONF_PLANT_PUMP_SWITCH = "plant_pump_switch"
CONF_PLANT_HYDRAULIC_SENSOR = "plant_hydraulic_sensor"
CONF_PLANT_BOILER_DEMAND_TARGET = "plant_boiler_demand_target"
CONF_PLANT_BOILER_IDLE_TARGET = "plant_boiler_idle_target"
CONF_PLANT_WW_THRESHOLD = "plant_ww_threshold"
CONF_PLANT_PUMP_ON_ABOVE = "plant_pump_on_above"
CONF_PLANT_PUMP_OFF_BELOW = "plant_pump_off_below"

DEFAULT_SCHEDULE_WEEKDAY_START = "00:00"
DEFAULT_SCHEDULE_WEEKDAY_END = "24:00"
DEFAULT_SCHEDULE_WEEKEND_START = "00:00"
DEFAULT_SCHEDULE_WEEKEND_END = "24:00"
DEFAULT_PREHEAT_ENABLED = True
DEFAULT_WRITE_SCRIPT = "script.heizung_sollwert_setzen"

DEFAULT_SAFETY_MARGIN = 10.0
DEFAULT_MAX_LEAD_MIN = 720
DEFAULT_TEMP_OFFSET = 0.0
DEFAULT_SENSOR_MAX_AGE_MIN = 15
DEFAULT_BACKFILL_DAYS = 30
UPDATE_INTERVAL_SECONDS = 300
SENSOR_STALE_SECONDS = 900

STORAGE_VERSION = 1

# v0.5.0 shadow-control/UI defaults (no actuator writes in this version)
DEFAULT_COMFORT_TEMP = 20.0
DEFAULT_ECO_TEMP = 17.0
BOOST_TARGET = 21.0
BOOST_DEFAULT_MIN = 120
# Local schedule boundaries (minutes after midnight): 05:30, 07:30, 15:30, 22:30
SCHEDULE_BOUNDARIES = (330, 450, 930, 1350)
CONTROL_SHADOW_ONLY = False

# v0.6.0 control defaults
DEFAULT_PREHEAT_MIN_CONFIDENCE = 0.5
TARGET_TOLERANCE = 0.3
MIN_WRITE_INTERVAL_SECONDS = 60
MIN_CONTROL_TARGET = 7.0
MAX_CONTROL_TARGET = 25.0

# v0.7.0 switch actuator (ceiling heating) defaults
SWITCH_MIN_ON_SECONDS = 900
SWITCH_MIN_OFF_SECONDS = 900

# v0.10.0 read-only plant model defaults (match existing HA entities/hysteresis)
DEFAULT_PLANT_BOILER_CLIMATE = "climate.e3_vitodens_200_04202_heizung"
DEFAULT_PLANT_FLOW_SENSOR = "sensor.e3_vitodens_200_04202_vorlauftemperatur"
DEFAULT_PLANT_WW_SENSOR = "sensor.e3_vitodens_200_04202_ww_speichertemperatur"
DEFAULT_PLANT_PUMP_SWITCH = "switch.heizkreisverteiler_umwalzpumpe"
DEFAULT_PLANT_HYDRAULIC_SENSOR = "binary_sensor.deckenheizung_hydraulisch_offen"
DEFAULT_PLANT_BOILER_DEMAND_TARGET = 21.0
DEFAULT_PLANT_BOILER_IDLE_TARGET = 15.0
DEFAULT_PLANT_WW_THRESHOLD = 48.0
DEFAULT_PLANT_PUMP_ON_ABOVE = 29.9
DEFAULT_PLANT_PUMP_OFF_BELOW = 29.0

# v1.2.0 read-only gas tracker (gas only, no pump electricity)
CONF_GAS_HEATING_ENTITY = "gas_heating_entity"
CONF_GAS_WW_ENTITY = "gas_ww_entity"
CONF_GAS_PRICE_EUR_PER_KWH = "gas_price_eur_per_kwh"
CONF_GAS_KWH_PER_M3 = "gas_kwh_per_m3"
DEFAULT_GAS_HEATING_ENTITY = "sensor.e3_vitodens_200_04202_heizung_gasverbrauch_heute"
DEFAULT_GAS_WW_ENTITY = "sensor.e3_vitodens_200_04202_ww_gasverbrauch_heute"
DEFAULT_GAS_PRICE_EUR_PER_KWH = 0.0
DEFAULT_GAS_KWH_PER_M3 = 10.0

# v0.11.0 active plant control (opt-in, default off)
LEGACY_PLANT_AUTOMATIONS = (
    "automation.heizung_kessel_anforderung_aus_og",
    "automation.heizung_umwalzpumpe_deckenheizung_temperaturgefuhrt_schalten",
)
DEFAULT_PLANT_FROST_THRESHOLD = 0.0
PLANT_WRITE_MIN_INTERVAL_SECONDS = 300
PLANT_PUMP_MIN_ON_SECONDS = 900
PLANT_PUMP_MIN_OFF_SECONDS = 300
