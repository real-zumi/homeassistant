"""Constants for the Zabbix Sender integration."""

from __future__ import annotations

DOMAIN = "zabbix_sender"

# Connection
CONF_ZABBIX_HOST = "zabbix_host"  # Hostname as defined in Zabbix (Configuration > Hosts)
CONF_INTERVAL = "interval"
CONF_KEY_PREFIX = "key_prefix"

# Selection
CONF_DOMAINS = "domains"
CONF_INCLUDE_ENTITIES = "include_entities"
CONF_EXCLUDE_ENTITIES = "exclude_entities"
CONF_LABELS = "labels"
CONF_SKIP_CATEGORIZED = "skip_categorized"  # diagnostic / config entities
CONF_SKIP_HIDDEN = "skip_hidden"
CONF_ONLY_STATE_CLASS = "only_state_class"
CONF_ONLY_CHANGED = "only_changed"

# Value handling
CONF_CONVERT_BOOLEAN = "convert_boolean"
CONF_SEND_DISCOVERY = "send_discovery"

DEFAULT_PORT = 10051
DEFAULT_INTERVAL = 60
MIN_INTERVAL = 5
DEFAULT_KEY_PREFIX = "homeassistant"
DEFAULT_DOMAINS: list[str] = ["sensor", "binary_sensor"]
DEFAULT_CONVERT_BOOLEAN = True
DEFAULT_SEND_DISCOVERY = True
DEFAULT_SKIP_CATEGORIZED = True
DEFAULT_SKIP_HIDDEN = True
DEFAULT_ONLY_STATE_CLASS = False
DEFAULT_ONLY_CHANGED = False
# With "only changed", unchanged values are still re-sent after this time.
CHANGED_HEARTBEAT = 3600

# Domains offered in the multi-select (any other domain can still be sent by
# picking single entities under "include_entities").
SELECTABLE_DOMAINS: list[str] = [
    "sensor",
    "binary_sensor",
    "switch",
    "light",
    "climate",
    "cover",
    "fan",
    "lock",
    "input_boolean",
    "input_number",
    "input_select",
    "input_text",
    "number",
    "select",
    "device_tracker",
    "person",
    "media_player",
    "weather",
    "water_heater",
    "humidifier",
    "vacuum",
    "alarm_control_panel",
    "update",
    "sun",
]

# States that are never sent
IGNORED_STATES = {"unavailable", "unknown", "", "none"}

# Mapping for CONF_CONVERT_BOOLEAN (Zabbix can graph 1/0, but not on/off)
BOOLEAN_MAP: dict[str, int] = {
    "on": 1,
    "off": 0,
    "true": 1,
    "false": 0,
    "open": 1,
    "closed": 0,
    "home": 1,
    "not_home": 0,
    "locked": 1,
    "unlocked": 0,
    "detected": 1,
    "clear": 0,
}

SERVICE_SEND_NOW = "send_now"

# Zabbix trapper protocol: max. values per request (server limit is much
# higher, smaller batches keep single failures cheap).
BATCH_SIZE = 250

