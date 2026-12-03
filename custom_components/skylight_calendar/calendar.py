"""Calendar platform for Skylight Calendar: the frame's calendar events."""

from __future__ import annotations

from datetime import datetime

import aiohttp
from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util
from pyskylight import AuthenticationError, NotAuthorizedError, SkylightError

from .const import DOMAIN
from .coordinator import SkylightCalendarCoordinator, SkylightConfigEntry, fetch_events

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SkylightConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the calendar entity."""
    async_add_entities([SkylightCalendarEntity(entry.runtime_data.calendar)])


class SkylightCalendarEntity(CoordinatorEntity[SkylightCalendarCoordinator], CalendarEntity):
    """All events shown on the Skylight frame."""

    _attr_has_entity_name = True
    _attr_name = "Calendar"

    def __init__(self, coordinator: SkylightCalendarCoordinator) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        frame_id = coordinator.frame_id
        self._attr_unique_id = f"{frame_id}_calendar"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, frame_id)},
            name=coordinator.config_entry.title,
            manufacturer="Skylight",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def event(self) -> CalendarEvent | None:
        """The event happening now, or else the next upcoming one."""
        now = dt_util.now()
        for event in self.coordinator.data or []:
            if event.end_datetime_local > now:
                return event
        return None

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        """Return events in a date range (calendar panel, calendar.get_events)."""
        try:
            return await fetch_events(
                self.coordinator.client,
                self.coordinator.frame_id,
                hass.config.time_zone,
                start_date,
                end_date,
            )
        except (AuthenticationError, NotAuthorizedError) as err:
            self.coordinator.config_entry.async_start_reauth(hass)
            raise HomeAssistantError(f"Skylight rejected the credentials: {err}") from err
        except (SkylightError, aiohttp.ClientError, TimeoutError) as err:
            raise HomeAssistantError(f"Error fetching Skylight calendar: {err}") from err
