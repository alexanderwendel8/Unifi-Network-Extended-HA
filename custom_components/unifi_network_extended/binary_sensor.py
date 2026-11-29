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
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import UnifiNetworkExtendedConfigEntry
from .api import UnifiPort, UnifiVpnServer, UnifiWifiBroadcast
from .coordinator import UnifiWifiCoordinator
from .entity import (
    UnifiDeviceEntity,
    UnifiPortEntity,
    UnifiPortEntityDescription,
    UnifiSiteConfigEntity,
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

    value_fn: Callable[[UnifiWifiBroadcast], bool | None]
    # Whether the WLAN provides the value at all.
    exists_fn: Callable[[UnifiWifiBroadcast], bool] = lambda broadcast: True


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
    UnifiWifiBinarySensorDescription(
        key="band_steering",
        translation_key="wifi_band_steering",
        entity_category=EntityCategory.DIAGNOSTIC,
        exists_fn=lambda broadcast: broadcast.band_steering is not None,
        value_fn=lambda broadcast: broadcast.band_steering,
    ),
    UnifiWifiBinarySensorDescription(
        key="mlo",
        translation_key="wifi_mlo",
        entity_category=EntityCategory.DIAGNOSTIC,
        exists_fn=lambda broadcast: broadcast.mlo is not None,
        value_fn=lambda broadcast: broadcast.mlo,
    ),
    UnifiWifiBinarySensorDescription(
        key="fast_roaming",
        translation_key="wifi_fast_roaming",
        entity_category=EntityCategory.DIAGNOSTIC,
        exists_fn=lambda broadcast: broadcast.fast_roaming is not None,
        value_fn=lambda broadcast: broadcast.fast_roaming,
    ),
)

VPN_SERVER_ENABLED = BinarySensorEntityDescription(
    key="vpn_server_enabled",
    translation_key="vpn_server_enabled",
    entity_category=EntityCategory.DIAGNOSTIC,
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
            if description.exists_fn(wifi_coordinator.data.broadcasts[broadcast_id])
        ),
        async_add_entities,
    )

    site_id = wifi_coordinator.site.id
    vpn_prefix = f"{site_id}_vpn_"
    known_vpn: set[str] = set()

    @callback
    def _async_update_vpn_servers() -> None:
        """Add sensors of new VPN servers, remove those of deleted ones."""
        if not wifi_coordinator.last_update_success:
            return
        servers = wifi_coordinator.data.vpn_servers
        # Compared with the registry, so servers deleted while Home Assistant was
        # not running are found as well.
        registry = er.async_get(hass)
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
            if (
                entity.domain == "binary_sensor"
                and entity.unique_id.startswith(vpn_prefix)
                and entity.unique_id.removeprefix(vpn_prefix) not in servers
            ):
                registry.async_remove(entity.entity_id)
        known_vpn.intersection_update(servers)
        new_ids = set(servers) - known_vpn
        known_vpn.update(new_ids)
        if new_ids:
            async_add_entities(
                UnifiVpnServerSensor(wifi_coordinator, VPN_SERVER_ENABLED, server_id)
                for server_id in new_ids
            )

    entry.async_on_unload(
        wifi_coordinator.async_add_listener(_async_update_vpn_servers)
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


class UnifiVpnServerSensor(UnifiSiteConfigEntity, BinarySensorEntity):
    """Indicates that a VPN server of the site is enabled."""

    def __init__(
        self,
        coordinator: UnifiWifiCoordinator,
        description: BinarySensorEntityDescription,
        server_id: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(
            coordinator, description, f"{coordinator.site.id}_vpn_{server_id}"
        )
        self.server_id = server_id
        self._attr_translation_placeholders = {
            "name": coordinator.data.vpn_servers[server_id].name
        }

    @property
    def server(self) -> UnifiVpnServer | None:
        """Return the current server data, None if it was deleted."""
        return self.coordinator.data.vpn_servers.get(self.server_id)

    @property
    def available(self) -> bool:
        """Unavailable if the server was deleted or the update failed."""
        return super().available and self.server is not None

    @property
    def is_on(self) -> bool | None:
        """Return True if the VPN server is enabled."""
        return server.enabled if (server := self.server) else None

    @property
    def extra_state_attributes(self) -> dict[str, str]:
        """Return the VPN type (WireGuard, OpenVPN, ...)."""
        return {"vpn_type": server.type.lower()} if (server := self.server) else {}
