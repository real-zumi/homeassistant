"""Zabbix Sender: push Home Assistant states to Zabbix trapper items."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, SERVICE_SEND_NOW
from .sender import ZabbixSenderManager

PLATFORMS: list[Platform] = [Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type ZabbixSenderConfigEntry = ConfigEntry[ZabbixSenderManager]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the send_now service."""

    async def _send_now(call: ServiceCall) -> None:
        for entry in hass.config_entries.async_entries(DOMAIN):
            if entry.state is ConfigEntryState.LOADED:
                await entry.runtime_data.async_send_now()

    hass.services.async_register(DOMAIN, SERVICE_SEND_NOW, _send_now)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ZabbixSenderConfigEntry) -> bool:
    """Set up Zabbix Sender from a config entry."""
    manager = ZabbixSenderManager(hass, entry)
    entry.runtime_data = manager
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    manager.async_start()
    entry.async_on_unload(manager.async_stop)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload when options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ZabbixSenderConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
