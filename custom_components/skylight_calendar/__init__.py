"""The Skylight Calendar integration."""

from __future__ import annotations

from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pyskylight import PasswordAuth, Skylight

from .const import CONF_FRAME_ID
from .coordinator import (
    SkylightCalendarCoordinator,
    SkylightConfigEntry,
    SkylightCoordinator,
    SkylightData,
)

PLATFORMS: list[Platform] = [Platform.CALENDAR, Platform.TODO]


async def async_setup_entry(hass: HomeAssistant, entry: SkylightConfigEntry) -> bool:
    """Set up Skylight Calendar from a config entry."""
    session = async_get_clientsession(hass)
    client = Skylight(
        PasswordAuth(entry.data[CONF_EMAIL], entry.data[CONF_PASSWORD], session=session),
        session=session,
    )

    frame_id = entry.data[CONF_FRAME_ID]
    lists = SkylightCoordinator(hass, entry, client, frame_id)
    calendar = SkylightCalendarCoordinator(hass, entry, client, frame_id)
    await lists.async_config_entry_first_refresh()
    await calendar.async_config_entry_first_refresh()
    entry.runtime_data = SkylightData(lists=lists, calendar=calendar)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SkylightConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
