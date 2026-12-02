"""Collect Home Assistant states and push them to Zabbix periodically."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
import logging
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_FRIENDLY_NAME, ATTR_UNIT_OF_MEASUREMENT, CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from .const import (
    BATCH_SIZE,
    BOOLEAN_MAP,
    CHANGED_HEARTBEAT,
    CONF_CONVERT_BOOLEAN,
    CONF_DOMAINS,
    CONF_EXCLUDE_ENTITIES,
    CONF_INCLUDE_ENTITIES,
    CONF_INTERVAL,
    CONF_KEY_PREFIX,
    CONF_LABELS,
    CONF_ONLY_CHANGED,
    CONF_ONLY_STATE_CLASS,
    CONF_SEND_DISCOVERY,
    CONF_SKIP_CATEGORIZED,
    CONF_SKIP_HIDDEN,
    CONF_ZABBIX_HOST,
    DEFAULT_CONVERT_BOOLEAN,
    DEFAULT_DOMAINS,
    DEFAULT_INTERVAL,
    DEFAULT_KEY_PREFIX,
    DEFAULT_PORT,
    DEFAULT_ONLY_CHANGED,
    DEFAULT_ONLY_STATE_CLASS,
    DEFAULT_SEND_DISCOVERY,
    DEFAULT_SKIP_CATEGORIZED,
    DEFAULT_SKIP_HIDDEN,
    DOMAIN,
    IGNORED_STATES,
)
from .zabbix import ZabbixItem, ZabbixSender, ZabbixSenderError

_LOGGER = logging.getLogger(__name__)

# Re-send the discovery list at least this often, even if nothing changed.
DISCOVERY_REFRESH = 3600


def signal_update(entry_id: str) -> str:
    """Dispatcher signal fired after every send attempt."""
    return f"{DOMAIN}_update_{entry_id}"


def build_config(entry: ConfigEntry) -> dict[str, Any]:
    """Merge entry data and options (options win)."""
    return {**entry.data, **entry.options}


def convert_value(raw: str, convert_boolean: bool) -> str | int | None:
    """Turn a HA state into the value sent to Zabbix (None = skip)."""
    if raw is None or raw.lower() in IGNORED_STATES:
        return None
    if convert_boolean and raw.lower() in BOOLEAN_MAP:
        return BOOLEAN_MAP[raw.lower()]
    return raw


def is_numeric(value: Any) -> bool:
    """Return True if Zabbix can store the value as a number."""
    if isinstance(value, (int, float)):
        return True
    try:
        float(value)
    except (TypeError, ValueError):
        return False
    return True


class ZabbixSenderManager:
    """Holds config, timer and last result for one config entry."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        conf = build_config(entry)
        self.zabbix_host: str = conf[CONF_ZABBIX_HOST]
        self.interval: int = int(conf.get(CONF_INTERVAL, DEFAULT_INTERVAL))
        self.key_prefix: str = conf.get(CONF_KEY_PREFIX) or DEFAULT_KEY_PREFIX
        self.domains: set[str] = set(conf.get(CONF_DOMAINS, DEFAULT_DOMAINS))
        self.include: set[str] = set(conf.get(CONF_INCLUDE_ENTITIES, []))
        self.exclude: set[str] = set(conf.get(CONF_EXCLUDE_ENTITIES, []))
        self.convert_boolean: bool = conf.get(CONF_CONVERT_BOOLEAN, DEFAULT_CONVERT_BOOLEAN)
        self.send_discovery: bool = conf.get(CONF_SEND_DISCOVERY, DEFAULT_SEND_DISCOVERY)
        self.labels: set[str] = set(conf.get(CONF_LABELS, []))
        self.skip_categorized: bool = conf.get(CONF_SKIP_CATEGORIZED, DEFAULT_SKIP_CATEGORIZED)
        self.skip_hidden: bool = conf.get(CONF_SKIP_HIDDEN, DEFAULT_SKIP_HIDDEN)
        self.only_state_class: bool = conf.get(CONF_ONLY_STATE_CLASS, DEFAULT_ONLY_STATE_CLASS)
        self.only_changed: bool = conf.get(CONF_ONLY_CHANGED, DEFAULT_ONLY_CHANGED)
        # entity_id -> (last sent value, monotonic time) for "only changed"
        self._sent_cache: dict[str, tuple[Any, float]] = {}
        self.selected_count: int = 0
        self.sender = ZabbixSender(conf[CONF_HOST], int(conf.get(CONF_PORT, DEFAULT_PORT)))

        self._unsub: Callable[[], None] | None = None
        self._last_discovery: tuple[frozenset[str], float] | None = None

        # Status (shown by the status sensor)
        self.last_send: datetime | None = None
        self.last_success: datetime | None = None
        self.last_error: str | None = None
        self.processed: int = 0
        self.failed: int = 0
        self.total: int = 0
        self.info: str | None = None
        self.discovery_accepted: bool | None = None

    # ------------------------------------------------------------------ timer
    @callback
    def async_start(self) -> None:
        """Start the periodic send."""
        self._unsub = async_track_time_interval(
            self.hass,
            self._async_tick,
            timedelta(seconds=self.interval),
            name=f"{DOMAIN} {self.entry.title}",
            cancel_on_shutdown=True,
        )

    @callback
    def async_stop(self) -> None:
        """Stop the periodic send."""
        if self._unsub:
            self._unsub()
            self._unsub = None

    async def _async_tick(self, _now: datetime) -> None:
        await self.async_send_now()

    # -------------------------------------------------------------- selection
    def entity_selected(
        self,
        state: State,
        own: set[str] | frozenset[str] = frozenset(),
        ent_reg: er.EntityRegistry | None = None,
        dev_reg: dr.DeviceRegistry | None = None,
    ) -> bool:
        """Return True if an entity should be sent.

        Explicitly included entities are always sent (unless excluded). All
        other entities must match a selected domain and pass the filters.
        The status sensors of this integration are skipped unless included.
        """
        entity_id = state.entity_id
        if entity_id in self.exclude:
            return False
        if entity_id in self.include:
            return True
        if entity_id in own or state.domain not in self.domains:
            return False
        if self.only_state_class and state.domain == "sensor" and not state.attributes.get("state_class"):
            return False

        entry = ent_reg.async_get(entity_id) if ent_reg else None
        if entry is None:
            # Entities without unique_id cannot carry labels/categories.
            return not self.labels
        if self.skip_categorized and entry.entity_category is not None:
            return False
        if self.skip_hidden and (entry.hidden_by is not None or entry.disabled_by is not None):
            return False
        if self.labels:
            labels = set(entry.labels)
            if entry.device_id and dev_reg and (device := dev_reg.async_get(entry.device_id)):
                labels |= set(device.labels)
            if not labels & self.labels:
                return False
        return True

    def item_key(self, entity_id: str) -> str:
        """Zabbix item key for an entity, e.g. homeassistant[sensor.temp]."""
        return f"{self.key_prefix}[{entity_id}]"

    def discovery_key(self) -> str:
        """Zabbix key of the low-level discovery rule."""
        return f"{self.key_prefix}.discovery"

    def collect(self) -> tuple[list[ZabbixItem], list[dict[str, str]]]:
        """Build items (values) and LLD rows from the current states."""
        clock = int(time.time())
        items: list[ZabbixItem] = []
        lld: list[dict[str, str]] = []
        own = {
            e.entity_id
            for e in er.async_entries_for_config_entry(
                er.async_get(self.hass), self.entry.entry_id
            )
        }
        ent_reg = er.async_get(self.hass)
        dev_reg = dr.async_get(self.hass)
        now = time.monotonic()
        states: list[State] = self.hass.states.async_all()
        for state in states:
            if not self.entity_selected(state, own, ent_reg, dev_reg):
                continue
            value = convert_value(state.state, self.convert_boolean)
            if value is None:
                continue
            cached = self._sent_cache.get(state.entity_id)
            if (
                not self.only_changed
                or cached is None
                or cached[0] != value
                or now - cached[1] >= CHANGED_HEARTBEAT
            ):
                items.append(
                    ZabbixItem(self.zabbix_host, self.item_key(state.entity_id), value, clock)
                )
                if self.only_changed:
                    self._sent_cache[state.entity_id] = (value, now)
            lld.append(
                {
                    "{#ENTITY_ID}": state.entity_id,
                    "{#DOMAIN}": state.domain,
                    "{#NAME}": str(state.attributes.get(ATTR_FRIENDLY_NAME, state.entity_id)),
                    "{#UNIT}": str(state.attributes.get(ATTR_UNIT_OF_MEASUREMENT, "")),
                    "{#TYPE}": "numeric" if is_numeric(value) else "text",
                }
            )
        self.selected_count = len(lld)
        return items, lld

    def _discovery_due(self, lld: list[dict[str, str]]) -> bool:
        ids = frozenset(f"{r['{#ENTITY_ID}']}|{r['{#TYPE}']}" for r in lld)
        if (
            self._last_discovery is not None
            and self._last_discovery[0] == ids
            and time.monotonic() - self._last_discovery[1] < DISCOVERY_REFRESH
        ):
            return False
        self._last_discovery = (ids, time.monotonic())
        return True

    # ------------------------------------------------------------------- send
    async def async_send_now(self) -> None:
        """Collect all selected states and send them to Zabbix."""
        items, lld = self.collect()
        self.last_send = dt_util.utcnow()
        try:
            if self.send_discovery and lld and self._discovery_due(lld):
                # Sent on its own first, so we can tell whether Zabbix accepted
                # it. If not (no discovery rule yet, allowed hosts, proxy not
                # synced ...), it is retried on the next interval.
                disco = await self.sender.async_send(
                    [ZabbixItem(self.zabbix_host, self.discovery_key(), lld, int(time.time()))]
                )
                self.discovery_accepted = disco.processed > 0
                if not self.discovery_accepted:
                    self._last_discovery = None
                    _LOGGER.debug(
                        "Zabbix rejected discovery key '%s' on host '%s', retrying next time",
                        self.discovery_key(),
                        self.zabbix_host,
                    )
            result = await self.sender.async_send(items, BATCH_SIZE)
        except ZabbixSenderError as err:
            if self.last_error != str(err):
                _LOGGER.warning("Sending to Zabbix failed: %s", err)
            self.last_error = str(err)
            self._last_discovery = None  # retry discovery next time
            self._sent_cache.clear()  # re-send everything next time
        else:
            self.last_error = None
            self.last_success = self.last_send
            self.processed = result.processed
            self.failed = result.failed
            self.total = result.total
            self.info = result.info
            _LOGGER.debug("Zabbix answered: %s", result.info)
            if result.failed:
                _LOGGER.debug(
                    "%s of %s values were rejected by Zabbix. Missing trapper "
                    "items on host '%s'?",
                    result.failed,
                    result.total,
                    self.zabbix_host,
                )
        async_dispatcher_send(self.hass, signal_update(self.entry.entry_id))
