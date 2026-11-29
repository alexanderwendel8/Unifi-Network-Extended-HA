"""Constants for the UniFi Network Extended integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "unifi_network_extended"

CONF_SITE_ID: Final = "site_id"

DEFAULT_PORT: Final = 443
DEFAULT_VERIFY_SSL: Final = True

CONF_STATISTICS_INTERVAL: Final = "statistics_interval"
CONF_TRACK_CLIENTS: Final = "track_clients"

# Polling intervals in seconds. The official API offers no push mechanism.
DEFAULT_SCAN_INTERVAL: Final = 30
DEFAULT_STATISTICS_INTERVAL: Final = 60
DEFAULT_TRACK_CLIENTS: Final = True
# The Network application version rarely changes; check it once per hour.
APPLICATION_INFO_INTERVAL: Final = 3600

# WLAN configuration rarely changes and needs one request per WLAN.
WIFI_INTERVAL: Final = 300
# Identifier prefix of WLAN devices, to tell them apart from UniFi devices.
WIFI_DEVICE_PREFIX: Final = "wifi_"

# Limit parallel statistics requests (one request per device).
STATISTICS_PARALLEL_REQUESTS: Final = 4

# Trackers of clients not connected for this long are removed. The API only
# lists connected clients, the integration remembers the last connection.
CLIENT_TRACKER_RETENTION: Final = timedelta(days=180)
CLIENT_TRACKER_CLEANUP_INTERVAL: Final = timedelta(days=1)
