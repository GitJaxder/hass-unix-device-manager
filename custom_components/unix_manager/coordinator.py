"""Data update coordinator."""
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers import device_registry as dr, issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import HostKeyMismatch, UnixClient, UnixData, UnixError, fingerprint
from .const import (
    BOOT_TIME_TOLERANCE,
    CONF_HOST_KEY,
    CONF_INTERVAL,
    CONF_STATS_INTERVAL,
    DEFAULT_INTERVAL,
    DEFAULT_STATS_INTERVAL,
    DOMAIN,
    OP_NAMES,
    OP_UPGRADE,
)
from .stats import UnixStats

_LOGGER = logging.getLogger(__name__)

type UnixConfigEntry = ConfigEntry[UnixCoordinator]


class UnixCoordinator(DataUpdateCoordinator[UnixData]):
    """Polls OS version and pending updates."""

    config_entry: UnixConfigEntry
    stats: UnixStatsCoordinator  # hardware sensors, polled more often

    def __init__(
        self, hass: HomeAssistant, entry: UnixConfigEntry, client: UnixClient
    ) -> None:
        minutes = entry.options.get(CONF_INTERVAL, DEFAULT_INTERVAL)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=timedelta(minutes=minutes),
        )
        self.client = client
        # Key of the button/update action running on the host, if any.
        self.operation: str | None = None
        self._boot_time: int | None = None  # last seen by the stats poll

    @property
    def upgrading(self) -> bool:
        return self.operation == OP_UPGRADE

    @callback
    def async_check_boot_time(self) -> None:
        """Refresh when the stats poll shows the host has rebooted."""
        boot = self.stats.data.boot_time if self.stats.data else None
        if boot is None:
            return
        previous, self._boot_time = self._boot_time, boot
        if previous is not None and abs(boot - previous) > BOOT_TIME_TOLERANCE:
            _LOGGER.debug("%s rebooted, re-checking updates", self.config_entry.title)
            self.config_entry.async_create_task(self.hass, self.async_request_refresh())

    @asynccontextmanager
    async def async_operation(
        self, key: str, *, refresh: bool = True
    ) -> AsyncIterator[None]:
        """Mark a refresh or upgrade as running, rejecting overlapping ones.

        Entities are told when it starts and ends so the UI can show it. The
        data is re-polled before it ends, so an update entity doesn't flash
        "update available" between the upgrade finishing and the next poll.
        A reboot skips that (refresh=False): the host is going down, and the
        boot-time check refreshes once it is back.
        """
        if self.operation is not None:
            raise HomeAssistantError(
                f"{OP_NAMES[self.operation]} is already running on "
                f"{self.config_entry.title}; wait for it to finish"
            )
        self.operation = key
        self.async_update_listeners()
        try:
            yield
            if refresh:
                await self.async_refresh()
        finally:
            self.operation = None
            self.async_update_listeners()

    async def _async_update_data(self) -> UnixData:
        try:
            data = await self.client.async_poll()
        except HostKeyMismatch as err:
            raise ConfigEntryAuthFailed(f"host key changed: {err}") from err
        except UnixError as err:
            raise UpdateFailed(str(err)) from err
        self._pin_host_key()
        self._sync_device_registry(data)
        self._sync_reboot_issue(data)
        return data

    @property
    def reboot_issue_id(self) -> str:
        return f"reboot_required_{self.config_entry.entry_id}"

    def _sync_reboot_issue(self, data: UnixData) -> None:
        """List a host that needs a reboot under Settings -> Repairs."""
        reboot = data.reboot
        if not reboot.required:
            ir.async_delete_issue(self.hass, DOMAIN, self.reboot_issue_id)
            return
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            self.reboot_issue_id,
            is_fixable=True,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="reboot_required",
            translation_placeholders={
                "host": self.config_entry.title,
                "packages": ", ".join(reboot.packages) or "not listed by the host",
                "reasons": "; ".join(reboot.reasons),
            },
            data={"entry_id": self.config_entry.entry_id},
        )

    def _pin_host_key(self) -> None:
        """Store the key seen on first contact (entries created before pinning)."""
        entry = self.config_entry
        if entry.data.get(CONF_HOST_KEY) or not self.client.host_key:
            return
        _LOGGER.warning(
            "Pinned SSH host key for %s: %s",
            entry.title,
            fingerprint(self.client.host_key),
        )
        self.hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_HOST_KEY: self.client.host_key}
        )

    def _sync_device_registry(self, data: UnixData) -> None:
        """Keep the device page current, e.g. after an OS upgrade."""
        registry = dr.async_get(self.hass)
        device = registry.async_get_device(
            identifiers={(DOMAIN, self.config_entry.entry_id)}
        )
        if device is None:  # first refresh: entities haven't created it yet
            return
        if (device.sw_version, device.hw_version) != (data.os_version, data.architecture):
            registry.async_update_device(
                device.id, sw_version=data.os_version, hw_version=data.architecture
            )


class UnixStatsCoordinator(DataUpdateCoordinator[UnixStats]):
    """Polls CPU, memory, disk and temperature on a short interval."""

    config_entry: UnixConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: UnixConfigEntry, client: UnixClient
    ) -> None:
        seconds = entry.options.get(CONF_STATS_INTERVAL, DEFAULT_STATS_INTERVAL)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title} stats",
            update_interval=timedelta(seconds=seconds),
        )
        self.client = client

    async def _async_update_data(self) -> UnixStats:
        try:
            return await self.client.async_stats()
        except HostKeyMismatch as err:
            raise ConfigEntryAuthFailed(f"host key changed: {err}") from err
        except UnixError as err:
            raise UpdateFailed(str(err)) from err
