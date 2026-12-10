"""Binary sensor: the host needs a reboot to finish applying updates."""
from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import UnixConfigEntry, UnixCoordinator
from .entity import UnixEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: UnixConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    # Like the hardware sensors: a host none of the checks work on (e.g. a
    # container without kernel modules) gets no entity rather than "unknown".
    if coordinator.data.reboot.required is not None:
        async_add_entities([UnixRebootRequired(coordinator)])


class UnixRebootRequired(UnixEntity, BinarySensorEntity):
    """Shown as True/False (see strings.json) rather than On/Off."""

    _attr_translation_key = "reboot_required"

    def __init__(self, coordinator: UnixCoordinator) -> None:
        super().__init__(coordinator, "reboot_required")

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.data.reboot.required

    @property
    def icon(self) -> str:
        return "mdi:restart-alert" if self.is_on else "mdi:restart"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        reboot = self.coordinator.data.reboot
        return {
            # The updates the reboot is for, shown first in the more-info dialog.
            "packages": reboot.packages,
            "reasons": reboot.reasons,
            "running_kernel": reboot.running_kernel,
            "newest_kernel": reboot.newest_kernel,
        }
