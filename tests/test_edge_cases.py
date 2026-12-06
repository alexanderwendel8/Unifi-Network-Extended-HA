"""Tests for rarely taken paths: missing data, invalid stored data, races."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from typing import Any
from unittest.mock import AsyncMock

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.unifi_network_extended import coordinator as coordinator_module
from custom_components.unifi_network_extended.api import (
    UnifiCannotConnect,
    UnifiDeviceDetails,
    _describe_parse_error,
)
from custom_components.unifi_network_extended.client_history import ClientHistory
from custom_components.unifi_network_extended.const import (
    CLIENT_TRACKER_RETENTION,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    WIFI_INTERVAL,
)
from custom_components.unifi_network_extended.coordinator import (
    UnifiSiteData,
    UnifiWifiData,
)
from custom_components.unifi_network_extended.device_tracker import (
    _async_release_device,
)

from .conftest import ACCESS_POINT, ACCESS_POINT_DETAILS, GATEWAY, NAS, SITE
from .test_entities import _get_device, _setup

# Entities whose value depends on data that can disappear between two updates.
GUARDED_ENTITIES = {
    "UnifiDeviceSensor",
    "UnifiStatisticsSensor",
    "UnifiPortSensor",
    "UnifiDetailsSensor",
    "UnifiRadioSensor",
    "UnifiRadioTxRetriesSensor",
    "UnifiWifiSensor",
    "UnifiFirmwareUpdateSensor",
    "UnifiPortBinarySensor",
    "UnifiWifiBinarySensor",
}


async def _tick(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float
) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_values_without_data_are_none(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_api: dict[str, AsyncMock]
) -> None:
    """An entity asked for its value after its data is gone returns None.

    Home Assistant can read a value between a data update and the removal of
    the entity; that must not raise.
    """
    # Online, so the access point has statistics, details and radios.
    mock_api["devices"].return_value = [GATEWAY, replace(ACCESS_POINT, state="ONLINE")]
    await _setup(hass, config_entry)
    entities = [
        entity
        for domain in ("sensor", "binary_sensor")
        for entity in hass.data[domain].entities
        if entity.platform.platform_name == DOMAIN
    ]
    assert GUARDED_ENTITIES <= {type(entity).__name__ for entity in entities}

    runtime = config_entry.runtime_data
    # Changed without notifying the entities, as during an update.
    runtime.site_coordinator.data = UnifiSiteData({}, {}, {})
    runtime.statistics_coordinator.data = {}
    runtime.details_coordinator.data = {}
    runtime.wifi_coordinator.data = UnifiWifiData({}, {})

    for entity in entities:
        if type(entity).__name__ not in GUARDED_ENTITIES:
            continue
        value = (
            entity.is_on
            if isinstance(entity, BinarySensorEntity)
            else entity.native_value
        )
        assert value is None, entity.entity_id


def test_parse_errors_without_callback(caplog: pytest.LogCaptureFixture) -> None:
    """Invalid entries are logged at debug level if nobody collects them."""
    caplog.set_level("DEBUG")
    details = UnifiDeviceDetails.from_api({"interfaces": {"ports": [{"idx": "1"}]}})
    assert details.ports == {}
    assert "port skipped: field 'idx' has an unexpected type" in caplog.text
    assert _describe_parse_error(KeyError("id")) == "a required field is missing"


async def test_client_history_ignores_invalid_times(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    """A time that cannot be read is dropped, an unknown client can be forgotten."""
    now = dt_util.utcnow()
    hass_storage[f"{DOMAIN}.entry.client_last_seen"] = {
        "version": 1,
        "data": {"last_seen": {"aa:aa": "not a time", "bb:bb": now.isoformat()}},
    }
    history = ClientHistory(hass, "entry")
    await history.async_load()

    assert history.async_stale(now) == ["bb:bb"]
    history.async_forget("aa:aa")
    assert history.async_stale(now) == ["bb:bb"]


async def test_stale_client_without_tracker_is_forgotten(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_api: dict[str, AsyncMock],
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
) -> None:
    """A stored client whose tracker was already deleted is only forgotten."""
    old = dt_util.utcnow() - CLIENT_TRACKER_RETENTION
    key = f"{DOMAIN}.{config_entry.entry_id}.client_last_seen"
    hass_storage[key] = {
        "version": 1,
        "data": {"last_seen": {"de:ad:be:ef:00:01": old.isoformat()}},
    }
    await _setup(hass, config_entry)
    # The change is written to the store (delayed).
    await _tick(hass, freezer, 600)

    assert "de:ad:be:ef:00:01" not in hass_storage[key]["data"]["last_seen"]
    assert NAS.mac_address.lower() in hass_storage[key]["data"]["last_seen"]


async def test_firewall_connection_error_fails_the_update(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_api: dict[str, AsyncMock],
    freezer: FrozenDateTimeFactory,
) -> None:
    """An unreachable controller is an error, not "no firewall policies"."""
    await _setup(hass, config_entry)
    mock_api["firewall_policies"].side_effect = UnifiCannotConnect("timeout")
    await _tick(hass, freezer, WIFI_INTERVAL)

    assert not config_entry.runtime_data.wifi_coordinator.last_update_success
    assert hass.states.get("sensor.home_security").state == STATE_UNAVAILABLE
    # Nothing is removed while the state is unknown.
    assert er.async_get(hass).async_get("switch.default_firewall_block_iot")


async def test_data_of_removed_device_creates_no_entities(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_api: dict[str, AsyncMock],
    freezer: FrozenDateTimeFactory,
) -> None:
    """Details and statistics arriving for a removed device are ignored."""
    await _setup(hass, config_entry)
    mock_api["devices"].return_value = [GATEWAY]
    await _tick(hass, freezer, DEFAULT_SCAN_INTERVAL)
    assert _get_device(hass, config_entry, ACCESS_POINT.id) is None

    runtime = config_entry.runtime_data
    # A response that was still on its way when the device was removed.
    runtime.details_coordinator.async_set_updated_data(
        {**runtime.details_coordinator.data, ACCESS_POINT.id: ACCESS_POINT_DETAILS}
    )
    runtime.statistics_coordinator.async_set_updated_data(
        {
            **runtime.statistics_coordinator.data,
            ACCESS_POINT.id: runtime.statistics_coordinator.data[GATEWAY.id],
        }
    )
    await hass.async_block_till_done()

    assert _get_device(hass, config_entry, ACCESS_POINT.id) is None
    assert _get_device(hass, config_entry, SITE.id)


async def test_removed_device_single_config_entry(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_api: dict[str, AsyncMock],
    freezer: FrozenDateTimeFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Devices are deleted directly where a device belongs to one config entry."""
    monkeypatch.setattr(coordinator_module, "SINGLE_CONFIG_ENTRY_DEVICES", True)
    await _setup(hass, config_entry)
    mock_api["devices"].return_value = [GATEWAY]
    await _tick(hass, freezer, DEFAULT_SCAN_INTERVAL)

    assert _get_device(hass, config_entry, ACCESS_POINT.id) is None
    assert _get_device(hass, config_entry, GATEWAY.id)


async def test_release_of_missing_device_is_ignored(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_api: dict[str, AsyncMock]
) -> None:
    """Releasing a device that no longer exists does nothing."""
    await _setup(hass, config_entry)
    devices = len(
        dr.async_entries_for_config_entry(dr.async_get(hass), config_entry.entry_id)
    )

    _async_release_device(hass, config_entry, "does-not-exist")

    assert devices == len(
        dr.async_entries_for_config_entry(dr.async_get(hass), config_entry.entry_id)
    )
