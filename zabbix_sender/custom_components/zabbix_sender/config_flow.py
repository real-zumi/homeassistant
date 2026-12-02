"""Config flow for Zabbix Sender."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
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
    MIN_INTERVAL,
    SELECTABLE_DOMAINS,
)
from .zabbix import ZabbixSender, ZabbixSenderError


def _connection_schema(defaults: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, "")): selector.TextSelector(),
            vol.Required(
                CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=65535, step=1, mode=selector.NumberSelectorMode.BOX
                )
            ),
            vol.Required(
                CONF_ZABBIX_HOST, default=defaults.get(CONF_ZABBIX_HOST, "")
            ): selector.TextSelector(),
            vol.Required(
                CONF_INTERVAL, default=defaults.get(CONF_INTERVAL, DEFAULT_INTERVAL)
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=MIN_INTERVAL,
                    max=86400,
                    step=1,
                    unit_of_measurement="s",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
        }
    )


def _selection_schema(defaults: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Optional(
                CONF_DOMAINS, default=defaults.get(CONF_DOMAINS, DEFAULT_DOMAINS)
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=SELECTABLE_DOMAINS,
                    multiple=True,
                    custom_value=True,
                    sort=True,
                    mode=selector.SelectSelectorMode.LIST,
                )
            ),
            vol.Optional(
                CONF_LABELS, default=defaults.get(CONF_LABELS, [])
            ): selector.LabelSelector(selector.LabelSelectorConfig(multiple=True)),
            vol.Optional(
                CONF_SKIP_CATEGORIZED,
                default=defaults.get(CONF_SKIP_CATEGORIZED, DEFAULT_SKIP_CATEGORIZED),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_SKIP_HIDDEN,
                default=defaults.get(CONF_SKIP_HIDDEN, DEFAULT_SKIP_HIDDEN),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_ONLY_STATE_CLASS,
                default=defaults.get(CONF_ONLY_STATE_CLASS, DEFAULT_ONLY_STATE_CLASS),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_ONLY_CHANGED,
                default=defaults.get(CONF_ONLY_CHANGED, DEFAULT_ONLY_CHANGED),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_INCLUDE_ENTITIES, default=defaults.get(CONF_INCLUDE_ENTITIES, [])
            ): selector.EntitySelector(selector.EntitySelectorConfig(multiple=True)),
            vol.Optional(
                CONF_EXCLUDE_ENTITIES, default=defaults.get(CONF_EXCLUDE_ENTITIES, [])
            ): selector.EntitySelector(selector.EntitySelectorConfig(multiple=True)),
            vol.Optional(
                CONF_KEY_PREFIX, default=defaults.get(CONF_KEY_PREFIX, DEFAULT_KEY_PREFIX)
            ): selector.TextSelector(),
            vol.Optional(
                CONF_CONVERT_BOOLEAN,
                default=defaults.get(CONF_CONVERT_BOOLEAN, DEFAULT_CONVERT_BOOLEAN),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_SEND_DISCOVERY,
                default=defaults.get(CONF_SEND_DISCOVERY, DEFAULT_SEND_DISCOVERY),
            ): selector.BooleanSelector(),
        }
    )


def _normalize(user_input: dict[str, Any]) -> dict[str, Any]:
    data = dict(user_input)
    if CONF_HOST in data:
        data[CONF_HOST] = data[CONF_HOST].strip()
    if CONF_ZABBIX_HOST in data:
        data[CONF_ZABBIX_HOST] = data[CONF_ZABBIX_HOST].strip()
    if CONF_PORT in data:
        data[CONF_PORT] = int(data[CONF_PORT])
    if CONF_INTERVAL in data:
        data[CONF_INTERVAL] = int(data[CONF_INTERVAL])
    if CONF_KEY_PREFIX in data:
        data[CONF_KEY_PREFIX] = data[CONF_KEY_PREFIX].strip() or DEFAULT_KEY_PREFIX
    return data


async def _validate_connection(data: dict[str, Any]) -> dict[str, str]:
    errors: dict[str, str] = {}
    if not data[CONF_ZABBIX_HOST]:
        errors[CONF_ZABBIX_HOST] = "zabbix_host_required"
    try:
        await ZabbixSender(data[CONF_HOST], data[CONF_PORT], timeout=5).async_test_connection()
    except ZabbixSenderError:
        errors["base"] = "cannot_connect"
    return errors


class ZabbixSenderConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the initial setup."""

    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 1: Zabbix server, port, host name and interval."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data = _normalize(user_input)
            await self.async_set_unique_id(
                f"{data[CONF_HOST]}:{data[CONF_PORT]}:{data[CONF_ZABBIX_HOST]}"
            )
            self._abort_if_unique_id_configured()
            errors = await _validate_connection(data)
            if not errors:
                self._data = data
                return await self.async_step_entities()
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                _connection_schema({}), user_input or {}
            ),
            errors=errors,
        )

    async def async_step_entities(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 2: which domains / entities are sent."""
        if user_input is not None:
            return self.async_create_entry(
                title=f"Zabbix {self._data[CONF_ZABBIX_HOST]}",
                data=self._data,
                options=_normalize(user_input),
            )
        return self.async_show_form(step_id="entities", data_schema=_selection_schema({}))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return ZabbixSenderOptionsFlow()


class ZabbixSenderOptionsFlow(OptionsFlow):
    """Change everything after setup (Configure button)."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Connection settings."""
        current = {**self.config_entry.data, **self.config_entry.options}
        errors: dict[str, str] = {}
        if user_input is not None:
            data = _normalize(user_input)
            errors = await _validate_connection(data)
            if not errors:
                self._connection = data
                return await self.async_step_entities()
        return self.async_show_form(
            step_id="init",
            data_schema=_connection_schema(current),
            errors=errors,
        )

    async def async_step_entities(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Selection of domains / entities."""
        current = {**self.config_entry.data, **self.config_entry.options}
        if user_input is not None:
            return self.async_create_entry(
                data={**self._connection, **_normalize(user_input)}
            )
        return self.async_show_form(
            step_id="entities", data_schema=_selection_schema(current)
        )
