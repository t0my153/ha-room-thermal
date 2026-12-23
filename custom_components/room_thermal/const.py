"""Constants for the Raum-Thermik integration."""
from __future__ import annotations

DOMAIN = "room_thermal"
NAME = "Raum-Thermik"
VERSION = "0.5.1"

CONF_KIND = "kind"
CONF_KIND_HOUSE = "house"
CONF_KIND_ROOM = "room"

CONF_ROOM_NAME = "room_name"
CONF_CLIMATE_ENTITY = "climate_entity"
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
CONTROL_SHADOW_ONLY = True
