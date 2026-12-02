"""Status sensors for Zabbix Sender."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ZabbixSenderConfigEntry
from .const import DOMAIN
from .sender import ZabbixSenderManager, signal_update


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ZabbixSenderConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the status sensors."""
    manager = entry.runtime_data
    async_add_entities(
        [
            ZabbixProcessedSensor(manager),
            ZabbixFailedSensor(manager),
            ZabbixLastSuccessSensor(manager),
        ]
    )


class _ZabbixSenderSensor(SensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, manager: ZabbixSenderManager, key: str) -> None:
        self.manager = manager
        entry = manager.entry
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Zabbix Sender",
            model=f"{manager.sender.server}:{manager.sender.port}",
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, signal_update(self.manager.entry.entry_id), self._update
            )
        )

    @callback
    def _update(self) -> None:
        self.async_write_ha_state()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        m = self.manager
        return {
            "zabbix_host": m.zabbix_host,
            "selected_entities": m.selected_count,
            "values_sent": m.total,
            "interval": m.interval,
            "last_send": m.last_send.isoformat() if m.last_send else None,
            "last_error": m.last_error,
            "zabbix_info": m.info,
            "discovery_accepted": m.discovery_accepted,
        }


class ZabbixProcessedSensor(_ZabbixSenderSensor):
    """Values accepted by Zabbix in the last send."""

    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, manager: ZabbixSenderManager) -> None:
        super().__init__(manager, "processed")

    @property
    def native_value(self) -> int | None:
        return self.manager.processed if self.manager.last_success else None


class ZabbixFailedSensor(_ZabbixSenderSensor):
    """Values rejected by Zabbix in the last send (e.g. missing trapper item)."""

    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, manager: ZabbixSenderManager) -> None:
        super().__init__(manager, "failed")

    @property
    def native_value(self) -> int | None:
        return self.manager.failed if self.manager.last_success else None


class ZabbixLastSuccessSensor(_ZabbixSenderSensor):
    """Time of the last successful send."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, manager: ZabbixSenderManager) -> None:
        super().__init__(manager, "last_success")

    @property
    def native_value(self) -> datetime | None:
        return self.manager.last_success
