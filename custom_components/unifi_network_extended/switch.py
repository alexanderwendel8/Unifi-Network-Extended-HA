"""Switches for UniFi Network Extended: firewall policies."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import UnifiNetworkExtendedConfigEntry
from .api import UnifiApiError, UnifiFirewallPolicy, UnifiInvalidAuth
from .const import DOMAIN
from .coordinator import UnifiWifiCoordinator
from .entity import UnifiSiteConfigEntity

# One change at a time: every change reads and rewrites a whole policy.
PARALLEL_UPDATES = 1

FIREWALL_POLICY = SwitchEntityDescription(
    key="firewall_policy",
    translation_key="firewall_policy",
    entity_category=EntityCategory.CONFIG,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: UnifiNetworkExtendedConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up a switch for every user-defined firewall policy."""
    coordinator = entry.runtime_data.wifi_coordinator
    prefix = f"{coordinator.site.id}_firewall_"
    known: set[str] = set()

    @callback
    def _async_update_policies() -> None:
        """Add switches of new policies, remove those of deleted ones."""
        policies = coordinator.data.firewall_policies
        # None: not fetched (yet) or not offered, nothing is known about them.
        if not coordinator.last_update_success or policies is None:
            return
        user_defined = {
            policy_id for policy_id, policy in policies.items() if policy.user_defined
        }
        # Compared with the registry, so policies deleted while Home Assistant
        # was not running are found as well.
        registry = er.async_get(hass)
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
            if (
                entity.domain == "switch"
                and entity.unique_id.startswith(prefix)
                and entity.unique_id.removeprefix(prefix) not in user_defined
            ):
                registry.async_remove(entity.entity_id)
        known.intersection_update(user_defined)
        new_ids = user_defined - known
        known.update(new_ids)
        if new_ids:
            async_add_entities(
                UnifiFirewallPolicySwitch(coordinator, FIREWALL_POLICY, policy_id)
                for policy_id in new_ids
            )

    entry.async_on_unload(coordinator.async_add_listener(_async_update_policies))


class UnifiFirewallPolicySwitch(UnifiSiteConfigEntity, SwitchEntity):
    """Enables or disables a user-defined firewall policy."""

    def __init__(
        self,
        coordinator: UnifiWifiCoordinator,
        description: SwitchEntityDescription,
        policy_id: str,
    ) -> None:
        """Initialize the switch."""
        super().__init__(
            coordinator, description, f"{coordinator.site.id}_firewall_{policy_id}"
        )
        self.policy_id = policy_id
        policy = self.policy
        self._attr_translation_placeholders = {"name": policy.name if policy else ""}

    @property
    def policy(self) -> UnifiFirewallPolicy | None:
        """Return the current policy data, None if it is not available."""
        return (self.coordinator.data.firewall_policies or {}).get(self.policy_id)

    @property
    def available(self) -> bool:
        """Unavailable if the policy was deleted or the update failed."""
        return super().available and self.policy is not None

    @property
    def is_on(self) -> bool | None:
        """Return True if the policy is enabled."""
        return policy.enabled if (policy := self.policy) else None

    @property
    def extra_state_attributes(self) -> dict[str, str]:
        """Return what the policy does with matching traffic."""
        return {"action": policy.action.lower()} if (policy := self.policy) else {}

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the policy."""
        await self._async_set_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the policy."""
        await self._async_set_enabled(False)

    async def _async_set_enabled(self, enabled: bool) -> None:
        coordinator = self.coordinator
        try:
            policy = await coordinator.client.async_set_firewall_policy_enabled(
                coordinator.site.id, self.policy_id, enabled
            )
        except UnifiInvalidAuth as err:
            coordinator.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from err
        except UnifiApiError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="firewall_policy_failed",
                translation_placeholders={
                    "policy": self.policy.name if self.policy else self.policy_id,
                    "error": str(err),
                },
            ) from err
        # Show the state UniFi confirmed right away.
        coordinator.async_set_firewall_policy(policy)
