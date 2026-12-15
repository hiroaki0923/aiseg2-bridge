"""Config flow for AiSEG2 Bridge."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlowWithReload
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.httpx_client import get_async_client
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from .api import AiSeg2AuthError, AiSeg2Client, AiSeg2Error
from .const import (
    CONF_POWER_SCAN_INTERVAL,
    CONF_SCAN_INTERVAL,
    DEFAULT_POWER_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_USER,
    DOMAIN,
    MAX_POWER_SCAN_INTERVAL,
    MAX_SCAN_INTERVAL,
    MIN_POWER_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

_PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))

CONNECTION_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): str,
        vol.Required(CONF_USERNAME, default=DEFAULT_USER): str,
        vol.Required(CONF_PASSWORD): _PASSWORD,
    }
)
CREDENTIALS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USERNAME, default=DEFAULT_USER): str,
        vol.Required(CONF_PASSWORD): _PASSWORD,
    }
)
OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL): vol.All(
            int, vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL)
        ),
        vol.Required(CONF_POWER_SCAN_INTERVAL, default=DEFAULT_POWER_SCAN_INTERVAL): vol.All(
            int, vol.Range(min=MIN_POWER_SCAN_INTERVAL, max=MAX_POWER_SCAN_INTERVAL)
        ),
    }
)


def _default_title(host: str) -> str:
    return f"AiSEG2 ({host})"


async def _async_validate(hass: HomeAssistant, data: Mapping[str, Any]) -> str | None:
    """Try to read the circuit list. Return an error key, or None on success."""
    client = AiSeg2Client(get_async_client(hass), data[CONF_HOST], data[CONF_USERNAME], data[CONF_PASSWORD])
    try:
        await client.fetch_circuit_catalog()
    except AiSeg2AuthError:
        return "invalid_auth"
    except AiSeg2Error:
        return "cannot_connect"
    except Exception:
        _LOGGER.exception("Unexpected error while connecting to AiSEG2")
        return "unknown"
    return None


class AiSeg2ConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up, reconfigure and re-authenticate AiSEG2."""

    VERSION = 2
    MINOR_VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Add a new AiSEG2."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._async_abort_entries_match({CONF_HOST: user_input[CONF_HOST]})
            if (error := await _async_validate(self.hass, user_input)) is None:
                return self.async_create_entry(title=_default_title(user_input[CONF_HOST]), data=user_input)
            errors["base"] = error
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(CONNECTION_SCHEMA, user_input or {}),
            errors=errors,
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Change the address or the credentials of an existing AiSEG2."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST]
            if any(
                other.entry_id != entry.entry_id and other.data.get(CONF_HOST) == host
                for other in self._async_current_entries(include_ignore=False)
            ):
                return self.async_abort(reason="already_configured")
            if (error := await _async_validate(self.hass, user_input)) is None:
                # 利用者が付けた名前は残し、既定の名前のときだけ新しいアドレスに合わせる
                old_default = _default_title(entry.data[CONF_HOST])
                title = _default_title(host) if entry.title == old_default else entry.title
                return self.async_update_reload_and_abort(entry, title=title, data_updates=user_input)
            errors["base"] = error
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(CONNECTION_SCHEMA, user_input or entry.data),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Start re-authentication after AiSEG2 rejected the credentials."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for new credentials."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            if (error := await _async_validate(self.hass, {**entry.data, **user_input})) is None:
                return self.async_update_reload_and_abort(entry, data_updates=user_input)
            errors["base"] = error
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=self.add_suggested_values_to_schema(
                CREDENTIALS_SCHEMA, user_input or {CONF_USERNAME: entry.data[CONF_USERNAME]}
            ),
            description_placeholders={"host": entry.data[CONF_HOST]},
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> AiSeg2OptionsFlow:
        """Return the options flow."""
        return AiSeg2OptionsFlow()


class AiSeg2OptionsFlow(OptionsFlowWithReload):
    """Change the update intervals. Home Assistant reloads the entry when they change."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the options form."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(OPTIONS_SCHEMA, self.config_entry.options),
        )
