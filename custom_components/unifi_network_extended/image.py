"""Images for UniFi Network Extended: QR codes to join a WLAN."""

from __future__ import annotations

import io

from homeassistant.components.image import ImageEntity, ImageEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util
import segno
from segno import helpers

from . import UnifiNetworkExtendedConfigEntry
from .api import UnifiWifiBroadcast
from .coordinator import UnifiWifiCoordinator
from .entity import UnifiWifiEntity, async_setup_wifi_entities

PARALLEL_UPDATES = 0

# Pixels per module of the QR code.
QR_CODE_SCALE = 8

WIFI_QR_CODE = ImageEntityDescription(
    key="qr_code",
    translation_key="wifi_qr_code",
    entity_category=EntityCategory.DIAGNOSTIC,
    # Contains the password: only shown if the user enables the entity.
    entity_registry_enabled_default=False,
)


def wifi_qr_code_content(broadcast: UnifiWifiBroadcast) -> str | None:
    """Return the text of the QR code to join a WLAN, None if there is none.

    Uses the common "WIFI:T:WPA;S:<name>;P:<password>;;" format understood by
    the camera apps of phones. WLANs with enterprise security need a user
    account and cannot be joined with a QR code.
    """
    if broadcast.passphrase is not None:
        security: str | None = "WPA"
    elif broadcast.security == "OPEN":
        security = None
    else:
        return None
    return helpers.make_wifi_data(
        ssid=broadcast.name,
        password=broadcast.passphrase,
        security=security,
        hidden=broadcast.hidden,
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: UnifiNetworkExtendedConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the QR code images of the WLANs."""
    coordinator = entry.runtime_data.wifi_coordinator
    async_setup_wifi_entities(
        entry,
        coordinator,
        lambda broadcast_id: (
            [UnifiWifiQrCode(hass, coordinator, WIFI_QR_CODE, broadcast_id)]
            if wifi_qr_code_content(coordinator.data.broadcasts[broadcast_id])
            else []
        ),
        async_add_entities,
    )


class UnifiWifiQrCode(UnifiWifiEntity, ImageEntity):
    """QR code to join a WLAN (name, password, hidden)."""

    _attr_content_type = "image/png"

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: UnifiWifiCoordinator,
        description: ImageEntityDescription,
        broadcast_id: str,
    ) -> None:
        """Initialize the image."""
        super().__init__(coordinator, description, broadcast_id)
        ImageEntity.__init__(self, hass)
        self._content = wifi_qr_code_content(coordinator.data.broadcasts[broadcast_id])
        self._image: bytes | None = None
        self._attr_image_last_updated = dt_util.utcnow()

    @property
    def available(self) -> bool:
        """Unavailable while the WLAN has no QR code (e.g. changed to enterprise)."""
        return super().available and self._content is not None

    @callback
    def _handle_coordinator_update(self) -> None:
        """Create a new image when name, password or visibility changed."""
        content = (
            wifi_qr_code_content(broadcast) if (broadcast := self.broadcast) else None
        )
        if content != self._content:
            self._content = content
            self._image = None
            self._attr_image_last_updated = dt_util.utcnow()
        super()._handle_coordinator_update()

    def image(self) -> bytes | None:
        """Return the QR code as PNG (runs in the executor)."""
        if self._image is None and (content := self._content) is not None:
            buffer = io.BytesIO()
            segno.make(content, error="m").save(buffer, kind="png", scale=QR_CODE_SCALE)
            self._image = buffer.getvalue()
        return self._image
