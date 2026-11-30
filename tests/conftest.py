"""Fixtures for UniFi Network Extended tests."""

from collections.abc import Generator
from dataclasses import replace
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

from homeassistant.const import CONF_API_KEY, CONF_HOST, CONF_PORT, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.unifi_network_extended.api import (
    UnifiClient,
    UnifiDevice,
    UnifiDeviceDetails,
    UnifiDeviceStatistics,
    UnifiFirewallPolicy,
    UnifiNetwork,
    UnifiPort,
    UnifiPortPoe,
    UnifiRadio,
    UnifiSite,
    UnifiVpnServer,
    UnifiWifiBroadcast,
)
from custom_components.unifi_network_extended.const import CONF_SITE_ID, DOMAIN

APPLICATION_VERSION = "10.3.58"

SITE = UnifiSite("site-default", "Default", "default")

GATEWAY = UnifiDevice(
    id="dev-gw",
    name="Gateway",
    model="UCG Ultra",
    mac_address="AA:BB:CC:00:00:01",
    ip_address="192.168.1.1",
    state="ONLINE",
    firmware_version="4.1.13",
    firmware_updatable=True,
    features=frozenset({"gateway", "switching"}),
    interfaces=frozenset({"ports"}),
)

# Gateway ports: 1 = PoE camera (up), 2 = PoE disabled, 3 = SFP+ without PoE.
GATEWAY_PORTS = {
    1: UnifiPort(
        idx=1,
        state="UP",
        connector="RJ45",
        max_speed_mbps=2500,
        speed_mbps=1000,
        poe=UnifiPortPoe(enabled=True, state="UP", standard="802.3at", type=2),
    ),
    2: UnifiPort(
        idx=2,
        state="DOWN",
        connector="RJ45",
        max_speed_mbps=2500,
        speed_mbps=None,
        poe=UnifiPortPoe(enabled=False, state="DOWN", standard="802.3at", type=2),
    ),
    3: UnifiPort(
        idx=3,
        state="UP",
        connector="SFPPLUS",
        max_speed_mbps=10000,
        speed_mbps=10000,
        poe=None,
    ),
}
ACCESS_POINT = UnifiDevice(
    id="dev-ap",
    name="Access Point",
    model="U7 Pro",
    mac_address="AA:BB:CC:00:00:02",
    ip_address="192.168.1.2",
    state="OFFLINE",
    firmware_version="8.0.0",
    firmware_updatable=False,
    features=frozenset({"accessPoint"}),
)

PHONE = UnifiClient(
    id="client-phone",
    name="Phone",
    type="WIRELESS",
    mac_address="11:22:33:44:55:66",
    ip_address="192.168.1.50",
    connected_at=datetime(2026, 11, 18, 8, 0, tzinfo=UTC),
    uplink_device_id="dev-ap",
    access_type="DEFAULT",
)
NAS = UnifiClient(
    id="client-nas",
    name="NAS",
    type="WIRED",
    mac_address="11:22:33:44:55:77",
    ip_address="192.168.1.10",
    connected_at=None,
    uplink_device_id="dev-gw",
    access_type="DEFAULT",
)
VPN_USER = UnifiClient(
    id="client-vpn",
    name="VPN user",
    type="VPN",
    mac_address=None,
    ip_address="10.0.0.2",
    connected_at=None,
    uplink_device_id=None,
    access_type="DEFAULT",
)

GATEWAY_STATS = UnifiDeviceStatistics(
    uptime_sec=3600,
    cpu_utilization_pct=12.5,
    memory_utilization_pct=40.0,
    load_average_1min=0.5,
    load_average_5min=0.4,
    load_average_15min=0.3,
    uplink_rx_rate_bps=50_000_000,
    uplink_tx_rate_bps=10_000_000,
)

# The gateway is connected to nothing (uplink None), the access point to it.
GATEWAY_DETAILS = UnifiDeviceDetails(
    ports=GATEWAY_PORTS,
    uplink_device_id=None,
    provisioned_at=datetime(2026, 11, 1, 12, 0, tzinfo=UTC),
    adopted_at=datetime(2026, 1, 1, 12, 0, tzinfo=UTC),
)
ACCESS_POINT_DETAILS = UnifiDeviceDetails(
    ports={},
    uplink_device_id=GATEWAY.id,
    provisioned_at=None,
    adopted_at=None,
    radios={
        "2.4": UnifiRadio(
            frequency_ghz=2.4, wlan_standard="802.11ax", channel_width_mhz=20, channel=6
        ),
        "5": UnifiRadio(
            frequency_ghz=5,
            wlan_standard="802.11be",
            channel_width_mhz=160,
            channel=36,
            tx_power_mode="HIGH",
        ),
    },
)
ACCESS_POINT_STATS = UnifiDeviceStatistics(
    uptime_sec=7200,
    cpu_utilization_pct=5.0,
    memory_utilization_pct=30.0,
    load_average_1min=None,
    load_average_5min=None,
    load_average_15min=None,
    uplink_rx_rate_bps=1_000,
    uplink_tx_rate_bps=2_000,
    radio_tx_retries_pct={"2.4": 12.5, "5": 3.2},
)


async def _device_statistics(site_id: str, device_id: str) -> UnifiDeviceStatistics:
    return GATEWAY_STATS if device_id == GATEWAY.id else ACCESS_POINT_STATS


async def _device_details(site_id: str, device_id: str) -> UnifiDeviceDetails:
    return GATEWAY_DETAILS if device_id == GATEWAY.id else ACCESS_POINT_DETAILS


API = "custom_components.unifi_network_extended.api.UnifiApiClient"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable loading custom integrations in all tests."""
    yield


@pytest.fixture
def config_entry(hass: HomeAssistant) -> MockConfigEntry:
    """Return a config entry added to hass."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Default",
        unique_id=SITE.id,
        data={
            CONF_HOST: "192.168.1.1",
            CONF_PORT: 443,
            CONF_API_KEY: "secret-key",
            CONF_VERIFY_SSL: True,
            CONF_SITE_ID: SITE.id,
        },
    )
    entry.add_to_hass(hass)
    return entry


IOT_NETWORK = UnifiNetwork(id="net-iot", name="IoT", vlan_id=20)
BLOCK_IOT = UnifiFirewallPolicy(
    id="fw-block-iot",
    name="Block IoT",
    enabled=True,
    action="BLOCK",
    origin="USER_DEFINED",
)
ALLOW_RETURN = UnifiFirewallPolicy(
    id="fw-system",
    name="Allow Return Traffic",
    enabled=True,
    action="ALLOW",
    origin="SYSTEM_DEFINED",
)
WIREGUARD = UnifiVpnServer(id="vpn-wg", name="Home", type="WIREGUARD", enabled=True)

HOME_WIFI = UnifiWifiBroadcast(
    id="wifi-home",
    name="Home",
    enabled=True,
    type="STANDARD",
    security="WPA2_WPA3_PERSONAL",
    hidden=False,
    client_isolation=False,
    frequencies_ghz=(2.4, 5, 6),
    network_id=None,
    passphrase="home-wifi-passphrase",
    band_steering=True,
    mlo=False,
    fast_roaming=True,
    pmf_mode="OPTIONAL",
)
IOT_WIFI = UnifiWifiBroadcast(
    id="wifi-iot",
    name="IoT",
    enabled=False,
    type="IOT_OPTIMIZED",
    security="WPA2_PERSONAL",
    hidden=True,
    client_isolation=True,
    frequencies_ghz=None,
    network_id=IOT_NETWORK.id,
)
WIFI_BROADCASTS = {wifi.id: wifi for wifi in (HOME_WIFI, IOT_WIFI)}


async def _wifi_broadcast(site_id: str, broadcast_id: str) -> UnifiWifiBroadcast:
    return WIFI_BROADCASTS[broadcast_id]


@pytest.fixture
def mock_api() -> Generator[dict[str, AsyncMock]]:
    """Patch all API client methods with sample data."""
    with (
        patch(
            f"{API}.async_get_application_version", return_value=APPLICATION_VERSION
        ) as application_version,
        patch(f"{API}.async_get_sites", return_value=[SITE]) as sites,
        patch(
            f"{API}.async_get_devices", return_value=[GATEWAY, ACCESS_POINT]
        ) as devices,
        patch(
            f"{API}.async_get_clients", return_value=[PHONE, NAS, VPN_USER]
        ) as clients,
        patch(
            f"{API}.async_get_device_statistics", side_effect=_device_statistics
        ) as statistics,
        patch(f"{API}.async_restart_device", return_value=None) as restart,
        patch(
            f"{API}.async_get_device_details", side_effect=_device_details
        ) as details,
        patch(f"{API}.async_power_cycle_port", return_value=None) as power_cycle,
        patch(
            f"{API}.async_get_wifi_broadcast_ids", return_value=list(WIFI_BROADCASTS)
        ) as wifi_ids,
        patch(f"{API}.async_get_wifi_broadcast", side_effect=_wifi_broadcast) as wifi,
        patch(f"{API}.async_get_networks", return_value=[IOT_NETWORK]) as networks,
        patch(f"{API}.async_get_vpn_servers", return_value=[WIREGUARD]) as vpn_servers,
        patch(
            f"{API}.async_get_firewall_policies",
            return_value=[BLOCK_IOT, ALLOW_RETURN],
        ) as firewall_policies,
        patch(
            f"{API}.async_set_firewall_policy_enabled",
            side_effect=lambda site_id, policy_id, enabled: replace(
                BLOCK_IOT, enabled=enabled
            ),
        ) as set_firewall_policy,
    ):
        yield {
            "application_version": application_version,
            "sites": sites,
            "devices": devices,
            "clients": clients,
            "statistics": statistics,
            "restart": restart,
            "details": details,
            "power_cycle": power_cycle,
            "wifi_ids": wifi_ids,
            "wifi": wifi,
            "networks": networks,
            "vpn_servers": vpn_servers,
            "firewall_policies": firewall_policies,
            "set_firewall_policy": set_firewall_policy,
        }
