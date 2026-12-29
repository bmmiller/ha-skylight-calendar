"""Config flow for Skylight Calendar."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from pyskylight import AuthenticationError, Frame, PasswordAuth, Skylight, SkylightError

from .const import (
    CONF_COMPLETED_LIMIT,
    CONF_FRAME_ID,
    CONF_SYNC_CALENDAR,
    DEFAULT_COMPLETED_LIMIT,
    DEFAULT_SYNC_CALENDAR,
    DOMAIN,
    LOGGER,
    MAX_COMPLETED_LIMIT,
)

USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_EMAIL): TextSelector(TextSelectorConfig(type=TextSelectorType.EMAIL)),
        vol.Required(CONF_PASSWORD): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        ),
        vol.Required(CONF_SYNC_CALENDAR, default=DEFAULT_SYNC_CALENDAR): BooleanSelector(),
    }
)


def _frame_title(frame: Frame) -> str:
    return frame.household_name or frame.name or f"Skylight {frame.id}"


class SkylightConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Skylight Calendar."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the flow."""
        self._credentials: dict[str, str] = {}
        self._options: dict[str, Any] = {}
        self._frames: list[Frame] = []

    async def _fetch_frames(self, email: str, password: str) -> tuple[list[Frame], str | None]:
        """Log in and list the account's frames. Returns (frames, error key)."""
        session = async_get_clientsession(self.hass)
        client = Skylight(PasswordAuth(email, password, session=session), session=session)
        try:
            frames = await client.get_frames()
        except AuthenticationError:
            return [], "invalid_auth"
        except (SkylightError, aiohttp.ClientError, TimeoutError):
            return [], "cannot_connect"
        except Exception:  # noqa: BLE001
            LOGGER.exception("Unexpected error logging in to Skylight")
            return [], "unknown"
        finally:
            await client.close()
        if not frames:
            return [], "no_frames"
        return frames, None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the Skylight email and password."""
        errors: dict[str, str] = {}
        if user_input is not None:
            frames, error = await self._fetch_frames(
                user_input[CONF_EMAIL], user_input[CONF_PASSWORD]
            )
            if error:
                errors["base"] = error
            else:
                self._credentials = {
                    CONF_EMAIL: user_input[CONF_EMAIL],
                    CONF_PASSWORD: user_input[CONF_PASSWORD],
                }
                self._options = {
                    CONF_SYNC_CALENDAR: user_input.get(CONF_SYNC_CALENDAR, DEFAULT_SYNC_CALENDAR)
                }
                self._frames = frames
                if len(frames) == 1:
                    return await self._create_entry(frames[0])
                return await self.async_step_frame()

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_frame(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose which household (frame) to add when the account has several."""
        if user_input is not None:
            frame = next(f for f in self._frames if f.id == user_input[CONF_FRAME_ID])
            return await self._create_entry(frame)

        options = [SelectOptionDict(value=f.id, label=_frame_title(f)) for f in self._frames]
        return self.async_show_form(
            step_id="frame",
            data_schema=vol.Schema(
                {vol.Required(CONF_FRAME_ID): SelectSelector(SelectSelectorConfig(options=options))}
            ),
        )

    async def _create_entry(self, frame: Frame) -> ConfigFlowResult:
        await self.async_set_unique_id(frame.id)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=_frame_title(frame),
            data={**self._credentials, CONF_FRAME_ID: frame.id},
            options=self._options,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> SkylightOptionsFlow:
        """Settings that can be changed after setup (Configure button)."""
        return SkylightOptionsFlow()

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Start re-authentication when Skylight rejects the stored credentials."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the password again."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            frames, error = await self._fetch_frames(
                entry.data[CONF_EMAIL], user_input[CONF_PASSWORD]
            )
            if error:
                errors["base"] = error
            elif not any(f.id == entry.data[CONF_FRAME_ID] for f in frames):
                errors["base"] = "frame_not_found"
            else:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]}
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PASSWORD): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    )
                }
            ),
            description_placeholders={"email": entry.data[CONF_EMAIL]},
            errors=errors,
        )


class SkylightOptionsFlow(OptionsFlow):
    """Change settings after setup. Saving reloads the integration."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Calendar sync, and how many checked-off list items to show."""
        if user_input is not None:
            user_input[CONF_COMPLETED_LIMIT] = int(user_input[CONF_COMPLETED_LIMIT])
            return self.async_create_entry(data=user_input)

        options = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SYNC_CALENDAR,
                        default=options.get(CONF_SYNC_CALENDAR, DEFAULT_SYNC_CALENDAR),
                    ): BooleanSelector(),
                    vol.Required(
                        CONF_COMPLETED_LIMIT,
                        default=options.get(CONF_COMPLETED_LIMIT, DEFAULT_COMPLETED_LIMIT),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=0, max=MAX_COMPLETED_LIMIT, step=1, mode=NumberSelectorMode.BOX
                        )
                    ),
                }
            ),
        )
