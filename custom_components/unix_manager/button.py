"""Buttons: refresh repositories, upgrade OS, reboot."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
import time

from homeassistant.components.button import (
    ButtonDeviceClass,
    ButtonEntity,
    ButtonEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .client import UnixClient, UnixError
from .const import OP_NAMES, OP_REBOOT, OP_REFRESH, OP_UPGRADE
from .coordinator import UnixConfigEntry, UnixCoordinator
from .entity import UnixEntity


@dataclass(frozen=True, kw_only=True)
class UnixButtonDescription(ButtonEntityDescription):
    press_fn: Callable[[UnixClient], Awaitable[None]]
    refresh_after: bool = True  # re-poll the host once the press finishes
    confirm: bool = False  # needs a second press within CONFIRM_WINDOW


CONFIRM_WINDOW = 10  # seconds


BUTTONS = (
    UnixButtonDescription(
        key=OP_REFRESH,
        translation_key=OP_REFRESH,
        icon="mdi:database-refresh",
        press_fn=lambda c: c.async_refresh_repositories(),
    ),
    UnixButtonDescription(
        key=OP_UPGRADE,
        translation_key=OP_UPGRADE,
        device_class=ButtonDeviceClass.UPDATE,
        press_fn=lambda c: c.async_upgrade(),
    ),
    # Disabled by default and press-twice: a reboot interrupts whatever the
    # host is doing, and Home Assistant buttons have no confirmation dialog.
    UnixButtonDescription(
        key=OP_REBOOT,
        translation_key=OP_REBOOT,
        device_class=ButtonDeviceClass.RESTART,
        entity_registry_enabled_default=False,
        press_fn=lambda c: c.async_reboot(),
        refresh_after=False,
        confirm=True,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: UnixConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities(UnixButton(entry.runtime_data, d) for d in BUTTONS)


class UnixButton(UnixEntity, ButtonEntity):
    entity_description: UnixButtonDescription

    def __init__(self, coordinator: UnixCoordinator, description: UnixButtonDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description
        self._armed_until = 0.0  # monotonic deadline for the confirming press

    def _confirmed(self) -> bool:
        """First press arms the button, a second one in time confirms."""
        now = time.monotonic()
        if now <= self._armed_until:
            self._armed_until = 0.0
            return True
        self._armed_until = now + CONFIRM_WINDOW
        return False

    async def async_press(self) -> None:
        key = self.entity_description.key
        if self.entity_description.confirm and not self._confirmed():
            # Shown to the user as the press's result; nothing has run.
            raise ServiceValidationError(
                f"Press {OP_NAMES[key]} again within {CONFIRM_WINDOW} seconds "
                f"to confirm on {self.coordinator.config_entry.title}"
            )
        refresh = self.entity_description.refresh_after
        async with self.coordinator.async_operation(key, refresh=refresh):
            try:
                await self.entity_description.press_fn(self.coordinator.client)
            except UnixError as err:
                raise HomeAssistantError(
                    f"{OP_NAMES[key]} failed on {self.coordinator.config_entry.title}: {err}"
                ) from err
