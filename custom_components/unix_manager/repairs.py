"""Repairs: offer a reboot when a host needs one."""
from __future__ import annotations

import voluptuous as vol

from homeassistant import data_entry_flow
from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir

from .client import UnixError
from .const import DOMAIN, OP_REBOOT


class RebootRepairFlow(RepairsFlow):
    """Confirm, then reboot the host over SSH."""

    def __init__(self, entry_id: str) -> None:
        self._entry_id = entry_id

    async def async_step_init(
        self, user_input: dict[str, str] | None = None
    ) -> data_entry_flow.FlowResult:
        return await self.async_step_confirm()

    async def async_step_confirm(
        self, user_input: dict[str, str] | None = None
    ) -> data_entry_flow.FlowResult:
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if entry is None or not hasattr(entry, "runtime_data"):
            return self.async_abort(reason="not_loaded")
        coordinator = entry.runtime_data

        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                async with coordinator.async_operation(OP_REBOOT, refresh=False):
                    await coordinator.client.async_reboot()
            except UnixError:
                errors["base"] = "reboot_failed"
            except HomeAssistantError:  # an update or refresh is running
                errors["base"] = "busy"
            else:
                # Finishing the flow removes the issue; the poll after the
                # host is back raises it again if it still needs a reboot.
                return self.async_create_entry(data={})

        issue = ir.async_get(self.hass).async_get_issue(DOMAIN, self.issue_id)
        return self.async_show_form(
            step_id="confirm",
            data_schema=vol.Schema({}),
            description_placeholders=issue.translation_placeholders if issue else None,
            errors=errors,
        )


async def async_create_fix_flow(
    hass: HomeAssistant,
    issue_id: str,
    data: dict[str, str | int | float | None] | None,
) -> RepairsFlow:
    assert data is not None
    entry_id = data["entry_id"]
    assert isinstance(entry_id, str)
    return RebootRepairFlow(entry_id)
