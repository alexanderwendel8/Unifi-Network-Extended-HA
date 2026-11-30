"""Consistency checks for icons, translations and brand images."""

import json
from pathlib import Path

from PIL import Image

from custom_components.unifi_network_extended.binary_sensor import (
    FIRMWARE_UPDATE,
    PORT_BINARY_SENSORS,
    VPN_SERVER_ENABLED,
    WIFI_BINARY_SENSORS,
)
from custom_components.unifi_network_extended.button import POE_POWER_CYCLE
from custom_components.unifi_network_extended.sensor import (
    DETAILS_SENSORS,
    DEVICE_CLIENTS_SENSOR,
    DEVICE_SENSORS,
    DEVICE_STATES,
    NETWORK_VERSION_SENSOR,
    PORT_POE_STATES,
    PORT_SENSORS,
    RADIO_SENSORS,
    RADIO_TX_RETRIES_SENSOR,
    SITE_NETWORKS_SENSOR,
    SITE_SENSORS,
    STATISTICS_SENSORS,
    UPTIME_SENSOR,
    WIFI_PMF_MODES,
    WIFI_SECURITY_TYPES,
    WIFI_SENSORS,
    WIFI_TYPES,
)

COMPONENT = Path(__file__).parents[1] / "custom_components" / "unifi_network_extended"


def test_every_sensor_has_an_icon_and_a_name() -> None:
    """Each sensor translation key has an icon and a translated name."""
    icons = json.loads((COMPONENT / "icons.json").read_text())["entity"]["sensor"]
    strings = json.loads((COMPONENT / "strings.json").read_text())["entity"]["sensor"]
    keys = {
        description.translation_key
        for description in (
            *SITE_SENSORS,
            *DEVICE_SENSORS,
            *STATISTICS_SENSORS,
            *PORT_SENSORS,
            *DETAILS_SENSORS,
            *RADIO_SENSORS,
            *WIFI_SENSORS,
            RADIO_TX_RETRIES_SENSOR,
            DEVICE_CLIENTS_SENSOR,
            SITE_NETWORKS_SENSOR,
            UPTIME_SENSOR,
            NETWORK_VERSION_SENSOR,
        )
    }
    assert keys == set(icons) == set(strings)
    for key in keys:
        assert icons[key]["default"].startswith("mdi:")


def test_device_state_icons_cover_all_states() -> None:
    """Every device state has its own icon."""
    icons = json.loads((COMPONENT / "icons.json").read_text())
    assert set(icons["entity"]["sensor"]["device_state"]["state"]) == set(DEVICE_STATES)


def test_brand_images() -> None:
    """Brand icons follow the Home Assistant brand image requirements."""
    for name, size in (("icon.png", 256), ("icon@2x.png", 512)):
        with Image.open(COMPONENT / "brand" / name) as image:
            assert image.format == "PNG"
            assert image.size == (size, size)
            assert image.mode == "RGBA"
            # Trimmed: the visible content reaches all edges.
            assert image.getbbox() == (0, 0, size, size)


def test_port_entities_have_icons_and_names() -> None:
    """Port binary sensors and buttons have icons and names with the port number."""
    icons = json.loads((COMPONENT / "icons.json").read_text())["entity"]
    strings = json.loads((COMPONENT / "strings.json").read_text())["entity"]
    for platform, descriptions in (
        ("binary_sensor", PORT_BINARY_SENSORS),
        ("button", (POE_POWER_CYCLE,)),
    ):
        for description in descriptions:
            key = description.translation_key
            assert icons[platform][key]["default"].startswith("mdi:")
            assert "{port}" in strings[platform][key]["name"]
    for description in PORT_SENSORS:
        assert "{port}" in strings["sensor"][description.translation_key]["name"]
    # Binary sensors without port also need a name.
    assert FIRMWARE_UPDATE.translation_key in strings["binary_sensor"]


def test_poe_state_icons_cover_all_states() -> None:
    """Every PoE state has its own icon."""
    icons = json.loads((COMPONENT / "icons.json").read_text())
    assert set(icons["entity"]["sensor"]["port_poe_state"]["state"]) == set(
        PORT_POE_STATES
    )


def test_radio_sensor_names_contain_band() -> None:
    """Radio sensor names include the band, e.g. "5 GHz channel"."""
    for language in ("strings.json", "translations/de.json"):
        strings = json.loads((COMPONENT / language).read_text())["entity"]["sensor"]
        for description in (*RADIO_SENSORS, RADIO_TX_RETRIES_SENSOR):
            assert "{band}" in strings[description.translation_key]["name"]


def test_wifi_entities_have_icons_and_names() -> None:
    """WLAN binary sensors have icons and names; security states are translated."""
    icons = json.loads((COMPONENT / "icons.json").read_text())["entity"]
    for language in ("strings.json", "translations/de.json", "translations/en.json"):
        strings = json.loads((COMPONENT / language).read_text())["entity"]
        for description in WIFI_BINARY_SENSORS:
            key = description.translation_key
            assert icons["binary_sensor"][key]["default"].startswith("mdi:")
            assert strings["binary_sensor"][key]["name"]
        for key, options in (
            ("wifi_security", WIFI_SECURITY_TYPES),
            ("wifi_type", WIFI_TYPES),
            ("wifi_pmf_mode", WIFI_PMF_MODES),
        ):
            assert set(strings["sensor"][key]["state"]) == set(options)
        vpn_key = VPN_SERVER_ENABLED.translation_key
        assert icons["binary_sensor"][vpn_key]["default"].startswith("mdi:")
        assert "{name}" in strings["binary_sensor"][vpn_key]["name"]


def test_runtime_requirements_are_installed_for_tests() -> None:
    """requirements_test.txt pins every requirement of the manifest identically."""
    manifest = json.loads((COMPONENT / "manifest.json").read_text())
    test_requirements = (
        (COMPONENT.parents[1] / "requirements_test.txt").read_text().splitlines()
    )
    assert manifest["requirements"]
    for requirement in manifest["requirements"]:
        assert requirement in test_requirements


def test_image_entities_have_icons_and_names() -> None:
    """The QR code image has an icon and a name in every language."""
    icons = json.loads((COMPONENT / "icons.json").read_text())["entity"]["image"]
    assert icons["wifi_qr_code"]["default"].startswith("mdi:")
    for language in ("strings.json", "translations/de.json", "translations/en.json"):
        strings = json.loads((COMPONENT / language).read_text())["entity"]["image"]
        assert strings["wifi_qr_code"]["name"]


def test_switch_entities_have_icons_and_names() -> None:
    """The firewall policy switch has an icon and a name with the policy name."""
    icons = json.loads((COMPONENT / "icons.json").read_text())["entity"]["switch"]
    assert icons["firewall_policy"]["default"].startswith("mdi:")
    for language in ("strings.json", "translations/de.json", "translations/en.json"):
        strings = json.loads((COMPONENT / language).read_text())
        name = strings["entity"]["switch"]["firewall_policy"]["name"]
        assert name.startswith("Firewall ") and "{name}" in name
        assert "{policy}" in strings["exceptions"]["firewall_policy_failed"]["message"]
