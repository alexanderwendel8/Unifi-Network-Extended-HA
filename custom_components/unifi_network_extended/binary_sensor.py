"""Binary sensors for UniFi Network Extended."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import UnifiNetworkExtendedConfigEntry
from .api import UnifiPort, UnifiWifiBroadcast
from .entity import (
    UnifiDeviceEntity,
    UnifiPortEntity,
    UnifiPortEntityDescription,
    UnifiWifiEntity,
    async_setup_port_entities,
    async_setup_wifi_entities,
)

PARALLEL_UPDATES = 0

FIRMWARE_UPDATE = BinarySensorEntityDescription(
    key="firmware_update",
    translation_key="firmware_update",
    device_class=BinarySensorDeviceClass.UPDATE,
    entity_category=EntityCategory.DIAGNOSTIC,
)


@dataclass(frozen=True, kw_only=True)
class UnifiPortBinarySensorDescription(
    UnifiPortEntityDescription, BinarySensorEntityDescription
):
    """Describes a binary sensor of a device port."""

    value_fn: Callable[[UnifiPort], bool | None]


PORT_BINARY_SENSORS: tuple[UnifiPortBinarySensorDescription, ...] = (
    UnifiPortBinarySensorDescription(
        key="link",
        translation_key="port_link",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        value_fn=lambda port: {"UP": True, "DOWN": False}.get(port.state),
    ),
    UnifiPortBinarySensorDescription(
        key="poe_enabled",
        translation_key="port_poe_enabled",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        exists_fn=lambda port: port.poe is not None,
        value_fn=lambda port: port.poe.enabled if port.poe else None,
    ),
)


@dataclass(frozen=True, kw_only=True)
class UnifiWifiBinarySensorDescription(BinarySensorEntityDescription):
    """Describes a binary sensor of a WLAN."""

    value_fn: Callable[[UnifiWifiBroadcast], bool]


WIFI_BINARY_SENSORS: tuple[UnifiWifiBinarySensorDescription, ...] = (
    UnifiWifiBinarySensorDescription(
        key="enabled",
        translation_key="wifi_enabled",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda broadcast: broadcast.enabled,
    ),
    UnifiWifiBinarySensorDescription(
        key="hidden",
        translation_key="wifi_hidden",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda broadcast: broadcast.hidden,
    ),
    UnifiWifiBinarySensorDescription(
        key="client_isolation",
        translation_key="wifi_client_isolation",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda broadcast: broadcast.client_isolation,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: UnifiNetworkExtendedConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up binary sensors."""
    coordinator = entry.runtime_data.site_coordinator
    known: set[str] = set()

    @callback
    def _async_add_new_devices() -> None:
        # Forget removed devices, so they get new entities if they come back.
        known.intersection_update(coordinator.data.devices)
        new_ids = set(coordinator.data.devices) - known
        if not new_ids:
            return
        known.update(new_ids)
        async_add_entities(
            UnifiFirmwareUpdateSensor(coordinator, FIRMWARE_UPDATE, device_id)
            for device_id in new_ids
        )

    _async_add_new_devices()
    entry.async_on_unload(coordinator.async_add_listener(_async_add_new_devices))

    wifi_coordinator = entry.runtime_data.wifi_coordinator
    async_setup_wifi_entities(
        entry,
        wifi_coordinator,
        lambda broadcast_id: (
            UnifiWifiBinarySensor(wifi_coordinator, description, broadcast_id)
            for description in WIFI_BINARY_SENSORS
        ),
        async_add_entities,
    )

    async_setup_port_entities(
        entry,
        entry.runtime_data.details_coordinator,
        PORT_BINARY_SENSORS,
        UnifiPortBinarySensor,
        async_add_entities,
    )


class UnifiFirmwareUpdateSensor(UnifiDeviceEntity, BinarySensorEntity):
    """Indicates that a firmware update is available (``firmwareUpdatable``)."""

    @property
    def is_on(self) -> bool | None:
        """Return True if a firmware update is available."""
        if (device := self.device) is None:
            return None
        return device.firmware_updatable


class UnifiPortBinarySensor(UnifiPortEntity, BinarySensorEntity):
    """Binary sensor of a device port."""

    entity_description: UnifiPortBinarySensorDescription

    @property
    def is_on(self) -> bool | None:
        """Return the state."""
        if (port := self.port) is None:
            return None
        return self.entity_description.value_fn(port)


class UnifiWifiBinarySensor(UnifiWifiEntity, BinarySensorEntity):
    """Binary sensor of a WLAN (enabled, hidden, client isolation)."""

    entity_description: UnifiWifiBinarySensorDescription

    @property
    def is_on(self) -> bool | None:
        """Return the state."""
        if (broadcast := self.broadcast) is None:
            return None
        return self.entity_description.value_fn(broadcast)
