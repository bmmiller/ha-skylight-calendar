"""The Skylight Calendar integration."""

from __future__ import annotations

from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pyskylight import PasswordAuth, Skylight

from .const import CONF_FRAME_ID
from .coordinator import SkylightConfigEntry, SkylightCoordinator

PLATFORMS: list[Platform] = [Platform.TODO]


async def async_setup_entry(hass: HomeAssistant, entry: SkylightConfigEntry) -> bool:
    """Set up Skylight Calendar from a config entry."""
    session = async_get_clientsession(hass)
    client = Skylight(
        PasswordAuth(entry.data[CONF_EMAIL], entry.data[CONF_PASSWORD], session=session),
        session=session,
    )

    coordinator = SkylightCoordinator(hass, entry, client, entry.data[CONF_FRAME_ID])
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SkylightConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
