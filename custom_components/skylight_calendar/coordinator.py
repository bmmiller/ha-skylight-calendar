"""Data update coordinator for Skylight Calendar."""

from __future__ import annotations

import asyncio

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from pyskylight import (
    AuthenticationError,
    NotAuthorizedError,
    Skylight,
    SkylightError,
    SkylightList,
)

from .const import DOMAIN, LOGGER, SCAN_INTERVAL

type SkylightConfigEntry = ConfigEntry[SkylightCoordinator]


class SkylightCoordinator(DataUpdateCoordinator[dict[str, SkylightList]]):
    """Fetches every list on the frame, with its items, keyed by list id."""

    config_entry: SkylightConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: SkylightConfigEntry,
        client: Skylight,
        frame_id: str,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL,
        )
        self.client = client
        self.frame_id = frame_id

    async def _async_update_data(self) -> dict[str, SkylightList]:
        """Fetch all lists and their items."""
        try:
            lists = await self.client.get_lists(self.frame_id)
            full = await asyncio.gather(
                *(self.client.get_list(self.frame_id, lst.id) for lst in lists)
            )
        except (AuthenticationError, NotAuthorizedError) as err:
            raise ConfigEntryAuthFailed(f"Skylight rejected the credentials: {err}") from err
        except (SkylightError, aiohttp.ClientError, TimeoutError) as err:
            raise UpdateFailed(f"Error talking to Skylight: {err}") from err
        return {lst.id: lst for lst in full}
