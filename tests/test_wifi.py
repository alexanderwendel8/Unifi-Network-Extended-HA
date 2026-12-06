"""Tests for the WLAN (Wi-Fi broadcast) entities."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from unittest.mock import AsyncMock

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import RELOAD_AFTER_UPDATE_DELAY
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.unifi_network_extended import async_remove_config_entry_device
from custom_components.unifi_network_extended.api import (
    UnifiApiClient,
    UnifiApiError,
    UnifiInvalidAuth,
    UnifiNetwork,
    UnifiNotFound,
    UnifiResponseError,
    UnifiVpnServer,
    UnifiWifiBroadcast,
)
from custom_components.unifi_network_extended.const import (
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    WIFI_INTERVAL,
)
from custom_components.unifi_network_extended.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.unifi_network_extended.image import wifi_qr_code_content

from .conftest import HOME_WIFI, IOT_NETWORK, IOT_WIFI, SITE, WIREGUARD
from .test_entities import _get_device, _setup

BASE = "https://192.168.1.1:443/proxy/network/integration/v1/sites/s1"
PAGE = {"offset": 0, "limit": 200}
SECRET_PASSPHRASE = "correct horse battery staple"

WIFI_DETAILS = {
    "id": "w1",
    "name": "Home",
    "type": "STANDARD",
    "enabled": True,
    "hideName": False,
    "clientIsolationEnabled": True,
    "network": {"type": "SPECIFIC", "networkId": "n1"},
    "broadcastingFrequenciesGHz": [5, 2.4],
    "bandSteeringEnabled": True,
    "mloEnabled": False,
    "securityConfiguration": {
        "type": "WPA2_PERSONAL",
        "fastRoamingEnabled": False,
        "pmfMode": "REQUIRED",
        "passphrase": SECRET_PASSPHRASE,
        "presharedKeys": [{"network": {"type": "NATIVE"}, "passphrase": "other"}],
    },
}


def _client(hass: HomeAssistant) -> UnifiApiClient:
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    return UnifiApiClient(async_get_clientsession(hass), "192.168.1.1", 443, "key")


def _page(entries: list) -> dict:
    return {**PAGE, "data": entries, "count": len(entries), "totalCount": len(entries)}


def _state(hass: HomeAssistant, wifi_id: str, key: str, domain: str = "sensor") -> str:
    entity_id = er.async_get(hass).async_get_entity_id(
        domain, DOMAIN, f"wifi_{wifi_id}_{key}"
    )
    assert entity_id, (wifi_id, key)
    return hass.states.get(entity_id).state


async def _refresh(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.tick(timedelta(seconds=WIFI_INTERVAL))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_api_reads_wifi(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """WLAN details are read; the passphrase is not part of the repr."""
    aioclient_mock.get(
        f"{BASE}/wifi/broadcasts?offset=0&limit=200",
        json=_page([{"id": "w1", "name": "Home"}, {"name": "no id"}]),
    )
    aioclient_mock.get(f"{BASE}/wifi/broadcasts/w1", json=WIFI_DETAILS)
    aioclient_mock.get(
        f"{BASE}/networks?offset=0&limit=200",
        json=_page([{"id": "n1", "name": "IoT", "vlanId": 20}, {"id": "n2"}]),
    )
    client = _client(hass)

    assert await client.async_get_wifi_broadcast_ids("s1") == ["w1"]
    broadcast = await client.async_get_wifi_broadcast("s1", "w1")
    assert broadcast == UnifiWifiBroadcast(
        id="w1",
        name="Home",
        enabled=True,
        type="STANDARD",
        security="WPA2_PERSONAL",
        hidden=False,
        client_isolation=True,
        frequencies_ghz=(2.4, 5),
        network_id="n1",
        passphrase=SECRET_PASSPHRASE,
        band_steering=True,
        mlo=False,
        fast_roaming=False,
        pmf_mode="REQUIRED",
    )
    # Never shown when the object is logged; additional keys are not read.
    assert SECRET_PASSPHRASE not in repr(broadcast)
    assert "other" not in repr(broadcast)
    assert await client.async_get_networks("s1") == [
        UnifiNetwork(id="n1", name="IoT", vlan_id=20)
    ]
    aioclient_mock.get(
        f"{BASE}/vpn/servers?offset=0&limit=200",
        json=_page(
            [
                {"id": "v1", "name": "Home", "type": "WIREGUARD", "enabled": True},
                {"id": "v2", "name": "No type", "enabled": True},
            ]
        ),
    )
    assert await client.async_get_vpn_servers("s1") == [
        UnifiVpnServer(id="v1", name="Home", type="WIREGUARD", enabled=True)
    ]


async def test_api_wifi_errors(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A missing endpoint and an invalid WLAN have their own errors."""
    aioclient_mock.get(f"{BASE}/wifi/broadcasts?offset=0&limit=200", status=404)
    aioclient_mock.get(
        f"{BASE}/wifi/broadcasts/w1",
        json={**WIFI_DETAILS, "broadcastingFrequenciesGHz": ["5"]},
    )
    client = _client(hass)

    with pytest.raises(UnifiNotFound):
        await client.async_get_wifi_broadcast_ids("s1")
    with pytest.raises(UnifiResponseError):
        await client.async_get_wifi_broadcast("s1", "w1")


async def test_wifi_entities(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_api: dict[str, AsyncMock],
    freezer: FrozenDateTimeFactory,
) -> None:
    """Every WLAN is a device below the site with diagnostic entities."""
    await _setup(hass, config_entry)

    assert _state(hass, HOME_WIFI.id, "security") == "wpa2_wpa3_personal"
    assert _state(hass, HOME_WIFI.id, "bands") == "2.4 / 5 / 6 GHz"
    assert _state(hass, HOME_WIFI.id, "network") == "Native"
    assert _state(hass, HOME_WIFI.id, "enabled", "binary_sensor") == STATE_ON
    assert _state(hass, HOME_WIFI.id, "hidden", "binary_sensor") == STATE_OFF
    assert _state(hass, HOME_WIFI.id, "client_isolation", "binary_sensor") == STATE_OFF

    assert _state(hass, HOME_WIFI.id, "type") == "standard"
    assert _state(hass, HOME_WIFI.id, "pmf_mode") == "optional"
    assert _state(hass, HOME_WIFI.id, "band_steering", "binary_sensor") == STATE_ON
    assert _state(hass, HOME_WIFI.id, "mlo", "binary_sensor") == STATE_OFF
    assert _state(hass, HOME_WIFI.id, "fast_roaming", "binary_sensor") == STATE_ON

    assert _state(hass, IOT_WIFI.id, "type") == "iot_optimized"
    # WPA2 without a PMF mode: disabled.
    assert _state(hass, IOT_WIFI.id, "pmf_mode") == "disabled"
    assert _state(hass, IOT_WIFI.id, "security") == "wpa2_personal"
    assert _state(hass, IOT_WIFI.id, "network") == "IoT"
    assert _state(hass, IOT_WIFI.id, "enabled", "binary_sensor") == STATE_OFF
    assert _state(hass, IOT_WIFI.id, "hidden", "binary_sensor") == STATE_ON
    assert _state(hass, IOT_WIFI.id, "client_isolation", "binary_sensor") == STATE_ON
    assert hass.states.get("sensor.home_security").state == "wpa2_wpa3_personal"
    # IoT-optimized WLANs do not report their bands.
    registry = er.async_get(hass)
    assert not registry.async_get_entity_id("sensor", DOMAIN, "wifi_wifi-iot_bands")
    # Settings the WLAN does not report get no entity.
    for key in ("band_steering", "mlo", "fast_roaming"):
        assert not registry.async_get_entity_id(
            "binary_sensor", DOMAIN, f"wifi_wifi-iot_{key}"
        )

    device = _get_device(hass, config_entry, f"wifi_{HOME_WIFI.id}")
    site = _get_device(hass, config_entry, SITE.id)
    assert device.name == "Home"
    assert device.model == "Wi-Fi network"
    assert device.entry_type is dr.DeviceEntryType.SERVICE
    assert device.via_device_id == site.id
    entities = er.async_entries_for_device(
        registry, device.id, include_disabled_entities=True
    )
    assert len(entities) == 13
    assert {entity.entity_category for entity in entities} == {
        EntityCategory.DIAGNOSTIC
    }

    # The clean-up of UniFi devices does not touch WLAN devices, and a WLAN
    # that UniFi still reports cannot be deleted by hand.
    freezer.tick(timedelta(seconds=DEFAULT_SCAN_INTERVAL))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _get_device(hass, config_entry, f"wifi_{HOME_WIFI.id}")
    assert not await async_remove_config_entry_device(hass, config_entry, device)


async def test_wifi_changes(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_api: dict[str, AsyncMock],
    freezer: FrozenDateTimeFactory,
) -> None:
    """Renamed, deleted, new and unreadable WLANs are handled on the next update."""
    await _setup(hass, config_entry)
    guest = replace(HOME_WIFI, id="wifi-guest", name="Guest", security="OPEN")
    broadcasts = {
        HOME_WIFI.id: replace(HOME_WIFI, name="Home 2", enabled=False),
        guest.id: guest,
        "wifi-broken": None,
    }

    async def details(site_id: str, broadcast_id: str) -> UnifiWifiBroadcast:
        if (broadcast := broadcasts[broadcast_id]) is None:
            raise UnifiResponseError("unreadable")
        return broadcast

    mock_api["wifi_ids"].return_value = list(broadcasts)
    mock_api["wifi"].side_effect = details
    await _refresh(hass, freezer)

    assert _get_device(hass, config_entry, f"wifi_{HOME_WIFI.id}").name == "Home 2"
    assert _state(hass, HOME_WIFI.id, "enabled", "binary_sensor") == STATE_OFF
    assert _state(hass, guest.id, "security") == "open"
    # Deleted in UniFi: the device and its entities are removed.
    assert _get_device(hass, config_entry, f"wifi_{IOT_WIFI.id}") is None
    assert not er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"wifi_{IOT_WIFI.id}_security"
    )
    # The unreadable WLAN gets no entities, the others are not affected.
    assert _get_device(hass, config_entry, "wifi_wifi-broken") is None


async def test_wifi_not_supported(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_api: dict[str, AsyncMock],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Controllers without the WLAN endpoints get no WLAN entities and no error."""
    mock_api["wifi_ids"].side_effect = UnifiNotFound("HTTP 404")
    await _setup(hass, config_entry)

    assert config_entry.runtime_data.wifi_coordinator.last_update_success
    assert _get_device(hass, config_entry, f"wifi_{HOME_WIFI.id}") is None
    registry = er.async_get(hass)
    assert not registry.async_get_entity_id("sensor", DOMAIN, f"{SITE.id}_networks")
    assert not [
        record
        for record in caplog.records
        if record.levelname in ("WARNING", "ERROR") and DOMAIN in record.name
    ]


async def test_wifi_update_fails(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_api: dict[str, AsyncMock],
    freezer: FrozenDateTimeFactory,
) -> None:
    """A failed update makes the WLAN entities unavailable and keeps the devices."""
    await _setup(hass, config_entry)
    mock_api["networks"].side_effect = UnifiApiError("HTTP 500")
    await _refresh(hass, freezer)

    assert _state(hass, HOME_WIFI.id, "security") == STATE_UNAVAILABLE
    assert _get_device(hass, config_entry, f"wifi_{HOME_WIFI.id}")

    # An invalid API key starts the reauth flow.
    mock_api["networks"].side_effect = UnifiInvalidAuth("HTTP 401")
    await _refresh(hass, freezer)
    assert config_entry.async_get_active_flows(hass, {"reauth"})


async def test_wifi_password_sensor(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_api: dict[str, AsyncMock],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The password sensor is disabled by default and only exists with a passphrase."""
    caplog.set_level("DEBUG")
    await _setup(hass, config_entry)
    registry = er.async_get(hass)

    entity_id = registry.async_get_entity_id(
        "sensor", DOMAIN, f"wifi_{HOME_WIFI.id}_password"
    )
    entry = registry.async_get(entity_id)
    assert entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert entry.entity_category is EntityCategory.DIAGNOSTIC
    assert hass.states.get(entity_id) is None
    # The IoT WLAN of the fixture has no passphrase (e.g. open or enterprise).
    assert not registry.async_get_entity_id(
        "sensor", DOMAIN, f"wifi_{IOT_WIFI.id}_password"
    )

    registry.async_update_entity(entity_id, disabled_by=None)
    await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(entity_id).state == HOME_WIFI.passphrase

    # Neither the log nor the diagnostics contain the passphrase.
    assert HOME_WIFI.passphrase not in caplog.text
    diagnostics = await async_get_config_entry_diagnostics(hass, config_entry)
    assert HOME_WIFI.passphrase not in str(diagnostics)


async def test_site_configuration_entities(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_api: dict[str, AsyncMock],
    freezer: FrozenDateTimeFactory,
) -> None:
    """The site device shows the number of networks and its VPN servers."""
    await _setup(hass, config_entry)
    registry = er.async_get(hass)
    site = _get_device(hass, config_entry, SITE.id)

    networks = registry.async_get_entity_id("sensor", DOMAIN, f"{SITE.id}_networks")
    assert hass.states.get(networks).state == "1"
    assert registry.async_get(networks).device_id == site.id
    assert registry.async_get(networks).entity_category is EntityCategory.DIAGNOSTIC

    vpn = hass.states.get("binary_sensor.default_vpn_server_home")
    assert vpn.state == STATE_ON
    assert vpn.attributes["vpn_type"] == "wireguard"
    vpn_entry = registry.async_get("binary_sensor.default_vpn_server_home")
    assert vpn_entry.unique_id == f"{SITE.id}_vpn_{WIREGUARD.id}"
    assert vpn_entry.device_id == site.id

    # Disabled, a second server added.
    openvpn = UnifiVpnServer(id="vpn-ovpn", name="Office", type="OPENVPN", enabled=True)
    mock_api["vpn_servers"].return_value = [replace(WIREGUARD, enabled=False), openvpn]
    mock_api["networks"].return_value = [
        IOT_NETWORK,
        UnifiNetwork(id="net-guest", name="Guest", vlan_id=30),
    ]
    await _refresh(hass, freezer)
    assert hass.states.get("binary_sensor.default_vpn_server_home").state == STATE_OFF
    assert hass.states.get("binary_sensor.default_vpn_server_office").state == STATE_ON
    assert hass.states.get(networks).state == "2"

    # A failed update removes nothing.
    mock_api["vpn_servers"].side_effect = UnifiApiError("HTTP 500")
    await _refresh(hass, freezer)
    assert (
        hass.states.get("binary_sensor.default_vpn_server_home").state
        == STATE_UNAVAILABLE
    )

    # Deleted in UniFi: the entity is removed.
    mock_api["vpn_servers"].side_effect = None
    mock_api["vpn_servers"].return_value = [openvpn]
    await _refresh(hass, freezer)
    assert registry.async_get("binary_sensor.default_vpn_server_home") is None
    assert hass.states.get("binary_sensor.default_vpn_server_office").state == STATE_ON


def test_wifi_qr_code_content() -> None:
    """The QR code uses the common Wi-Fi format and escapes special characters."""
    assert (
        wifi_qr_code_content(HOME_WIFI) == "WIFI:T:WPA;S:Home;P:home-wifi-passphrase;;"
    )
    special = replace(HOME_WIFI, name="My;Net", passphrase='p:a"ss', hidden=True)
    assert wifi_qr_code_content(special) == 'WIFI:T:WPA;S:My\\;Net;P:p\\:a\\"ss;H:true;'
    # Open WLANs have a QR code without password.
    guest = replace(HOME_WIFI, name="Guest", security="OPEN", passphrase=None)
    assert wifi_qr_code_content(guest) == "WIFI:S:Guest;;"
    # Enterprise WLANs (no passphrase) cannot be joined with a QR code.
    assert wifi_qr_code_content(replace(guest, security="WPA3_ENTERPRISE")) is None


async def test_wifi_qr_code_image(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_api: dict[str, AsyncMock],
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The QR code image is disabled by default and follows the WLAN settings."""
    caplog.set_level("DEBUG")
    await _setup(hass, config_entry)
    registry = er.async_get(hass)

    entity_id = registry.async_get_entity_id(
        "image", DOMAIN, f"wifi_{HOME_WIFI.id}_qr_code"
    )
    entry = registry.async_get(entity_id)
    assert entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert entry.entity_category is EntityCategory.DIAGNOSTIC
    assert entry.device_id == _get_device(hass, config_entry, f"wifi_{HOME_WIFI.id}").id
    # The IoT WLAN of the fixture has no passphrase and is not open.
    assert not registry.async_get_entity_id(
        "image", DOMAIN, f"wifi_{IOT_WIFI.id}_qr_code"
    )

    # Home Assistant reloads the entry shortly after an entity was enabled.
    registry.async_update_entity(entity_id, disabled_by=None)
    freezer.tick(timedelta(seconds=RELOAD_AFTER_UPDATE_DELAY + 1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    first_state = hass.states.get(entity_id).state
    # The entity is asked directly: the helper async_get_image is not available
    # in the minimum supported Home Assistant version.
    entity = hass.data["image"].get_entity(entity_id)
    assert entity.content_type == "image/png"
    first = await entity.async_image()
    assert first.startswith(b"\x89PNG")
    # Created once and kept until the content changes.
    assert await entity.async_image() is first

    # Another WLAN changes: this QR code stays the same.
    async def other_changed(site_id: str, broadcast_id: str) -> UnifiWifiBroadcast:
        if broadcast_id == IOT_WIFI.id:
            return replace(IOT_WIFI, enabled=True)
        return HOME_WIFI

    mock_api["wifi"].side_effect = other_changed
    await _refresh(hass, freezer)
    assert hass.states.get(entity_id).state == first_state
    assert await entity.async_image() is first

    # An unchanged WLAN keeps the image, a new password creates a new one.
    await _refresh(hass, freezer)
    assert hass.states.get(entity_id).state == first_state
    mock_api["wifi"].side_effect = None
    mock_api["wifi"].return_value = replace(HOME_WIFI, passphrase="new-passphrase")
    mock_api["wifi_ids"].return_value = [HOME_WIFI.id]
    await _refresh(hass, freezer)
    assert hass.states.get(entity_id).state != first_state
    second = await entity.async_image()
    assert second.startswith(b"\x89PNG")
    assert second != first

    # Changed to enterprise: no QR code anymore.
    mock_api["wifi"].return_value = replace(
        HOME_WIFI, security="WPA3_ENTERPRISE", passphrase=None
    )
    await _refresh(hass, freezer)
    assert hass.states.get(entity_id).state == STATE_UNAVAILABLE

    for secret in (HOME_WIFI.passphrase, "new-passphrase"):
        assert secret not in caplog.text
