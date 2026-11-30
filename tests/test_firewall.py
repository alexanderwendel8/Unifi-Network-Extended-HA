"""Tests for the firewall policy switches."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from unittest.mock import AsyncMock

from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import (
    ATTR_ENTITY_ID,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    EntityCategory,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.unifi_network_extended.api import (
    UnifiApiClient,
    UnifiApiError,
    UnifiFirewallPolicy,
    UnifiInvalidAuth,
    UnifiResponseError,
)
from custom_components.unifi_network_extended.const import DOMAIN, WIFI_INTERVAL

from .conftest import ALLOW_RETURN, BLOCK_IOT, HOME_WIFI, SITE
from .test_entities import _get_device, _setup

BASE = "https://192.168.1.1:443/proxy/network/integration/v1/sites/s1"
SWITCH = "switch.default_firewall_block_iot"

# A policy as the API returns it, with nested objects the integration does not
# interpret; they must be sent back unchanged.
POLICY = {
    "id": "f1",
    "index": 10000,
    "metadata": {"origin": "USER_DEFINED"},
    "name": "Block IoT",
    "description": "No internet for IoT",
    "enabled": True,
    "action": {"type": "BLOCK"},
    "source": {"zoneId": "z1", "trafficFilter": {"type": "NETWORK", "ids": ["n1"]}},
    "destination": {"zoneId": "z2"},
    "ipProtocolScope": {"ipVersion": "IPV4_AND_IPV6"},
    "connectionStateFilter": ["NEW"],
    "loggingEnabled": False,
    "reportFlowEnabled": True,
    "schedule": {"mode": "ALWAYS"},
}


def _client(hass: HomeAssistant) -> UnifiApiClient:
    return UnifiApiClient(async_get_clientsession(hass), "192.168.1.1", 443, "key")


async def _refresh(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.tick(timedelta(seconds=WIFI_INTERVAL))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


async def _call(hass: HomeAssistant, service: str) -> None:
    await hass.services.async_call(
        "switch", service, {ATTR_ENTITY_ID: SWITCH}, blocking=True
    )


async def test_api_lists_firewall_policies(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Policies are read from the list endpoint."""
    page = {"offset": 0, "limit": 200, "count": 1, "totalCount": 1, "data": [POLICY]}
    aioclient_mock.get(f"{BASE}/firewall/policies?offset=0&limit=200", json=page)

    assert await _client(hass).async_get_firewall_policies("s1") == [
        UnifiFirewallPolicy(
            id="f1",
            name="Block IoT",
            enabled=True,
            action="BLOCK",
            origin="USER_DEFINED",
        )
    ]


async def test_api_changes_only_enabled(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """The policy is sent back unchanged except for enabled and read-only fields."""
    aioclient_mock.get(f"{BASE}/firewall/policies/f1", json=POLICY)
    aioclient_mock.put(
        f"{BASE}/firewall/policies/f1", json={**POLICY, "enabled": False}
    )

    policy = await _client(hass).async_set_firewall_policy_enabled("s1", "f1", False)

    assert policy.enabled is False
    method, _url, body, _headers = aioclient_mock.mock_calls[-1]
    assert method == "PUT"
    expected = {
        key: value
        for key, value in POLICY.items()
        if key not in ("id", "index", "metadata")
    }
    assert body == {**expected, "enabled": False}


async def test_api_does_not_write_an_unreadable_policy(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """If the current policy cannot be read, nothing is written."""
    aioclient_mock.get(f"{BASE}/firewall/policies/f1", json={"id": "f1"})
    aioclient_mock.put(f"{BASE}/firewall/policies/f1", json=POLICY)

    with pytest.raises(UnifiResponseError):
        await _client(hass).async_set_firewall_policy_enabled("s1", "f1", False)
    assert [call[0] for call in aioclient_mock.mock_calls] == ["GET"]


async def test_firewall_switches(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_api: dict[str, AsyncMock],
    freezer: FrozenDateTimeFactory,
) -> None:
    """User-defined policies get a switch on the site device."""
    await _setup(hass, config_entry)
    registry = er.async_get(hass)

    state = hass.states.get(SWITCH)
    assert state.state == STATE_ON
    assert state.attributes["action"] == "block"
    entry = registry.async_get(SWITCH)
    assert entry.unique_id == f"{SITE.id}_firewall_{BLOCK_IOT.id}"
    assert entry.entity_category is EntityCategory.CONFIG
    assert entry.device_id == _get_device(hass, config_entry, SITE.id).id
    # System-defined policies cannot be changed and get no switch.
    assert not registry.async_get_entity_id(
        "switch", DOMAIN, f"{SITE.id}_firewall_{ALLOW_RETURN.id}"
    )

    await _call(hass, "turn_off")
    mock_api["set_firewall_policy"].assert_awaited_once_with(
        SITE.id, BLOCK_IOT.id, False
    )
    assert hass.states.get(SWITCH).state == STATE_OFF
    # Other entities of the same coordinator are not affected.
    assert hass.states.get("sensor.home_security").state == "wpa2_wpa3_personal"

    await _call(hass, "turn_on")
    assert hass.states.get(SWITCH).state == STATE_ON

    # Changed in UniFi: shown after the next update. A new policy is added.
    guest = replace(BLOCK_IOT, id="fw-guest", name="Block guests", action="REJECT")
    mock_api["firewall_policies"].return_value = [
        replace(BLOCK_IOT, enabled=False),
        guest,
    ]
    await _refresh(hass, freezer)
    assert hass.states.get(SWITCH).state == STATE_OFF
    assert hass.states.get("switch.default_firewall_block_guests").state == STATE_ON

    # Deleted in UniFi: the switch is removed.
    mock_api["firewall_policies"].return_value = [guest]
    await _refresh(hass, freezer)
    assert registry.async_get(SWITCH) is None
    assert registry.async_get("switch.default_firewall_block_guests")


async def test_firewall_switch_errors(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_api: dict[str, AsyncMock],
) -> None:
    """A failed change raises an error and keeps the state."""
    await _setup(hass, config_entry)

    mock_api["set_firewall_policy"].side_effect = UnifiApiError("HTTP 400")
    with pytest.raises(HomeAssistantError) as err:
        await _call(hass, "turn_off")
    assert err.value.translation_key == "firewall_policy_failed"
    assert err.value.translation_placeholders == {
        "policy": "Block IoT",
        "error": "HTTP 400",
    }
    assert hass.states.get(SWITCH).state == STATE_ON

    mock_api["set_firewall_policy"].side_effect = UnifiInvalidAuth("HTTP 401")
    with pytest.raises(HomeAssistantError) as err:
        await _call(hass, "turn_off")
    assert err.value.translation_key == "invalid_auth"
    assert config_entry.async_get_active_flows(hass, {"reauth"})


async def test_firewall_not_available(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_api: dict[str, AsyncMock],
    freezer: FrozenDateTimeFactory,
) -> None:
    """Without firewall policies the other configuration entities keep working."""
    await _setup(hass, config_entry)
    assert hass.states.get(SWITCH).state == STATE_ON

    # E.g. zone-based firewall switched off: the switch stays, unavailable.
    mock_api["firewall_policies"].side_effect = UnifiApiError("HTTP 400")
    await _refresh(hass, freezer)
    assert hass.states.get(SWITCH).state == STATE_UNAVAILABLE
    assert er.async_get(hass).async_get(SWITCH)
    assert config_entry.runtime_data.wifi_coordinator.last_update_success
    assert _get_device(hass, config_entry, f"wifi_{HOME_WIFI.id}")
    assert hass.states.get("sensor.home_security").state == "wpa2_wpa3_personal"

    # An invalid API key is not swallowed.
    mock_api["firewall_policies"].side_effect = UnifiInvalidAuth("HTTP 401")
    await _refresh(hass, freezer)
    assert config_entry.async_get_active_flows(hass, {"reauth"})
