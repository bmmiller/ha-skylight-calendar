"""Calendar platform for Skylight Calendar.

Home Assistant colors whole calendars, not single events, so Skylight's
profiles and categories each become their own calendar entity, created with
the category's Skylight color:

- ``Calendar``: every event (handy for automations)
- one calendar per family-member profile, and per other category that has events
- ``Other events``: events without any category
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

import aiohttp
from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util
from pyskylight import AuthenticationError, NotAuthorizedError, SkylightError

from .const import DOMAIN
from .coordinator import (
    SkylightCalendarCoordinator,
    SkylightCalendarItem,
    SkylightConfigEntry,
)

PARALLEL_UPDATES = 0

ALL = "all"
UNCATEGORIZED = "uncategorized"


def _color(value: str | None) -> str | None:
    """Normalize a Skylight color to #RRGGBB (the API sometimes omits the '#')."""
    if not value:
        return None
    value = value.strip()
    if not value.startswith("#"):
        value = f"#{value}"
    if len(value) == 7 and all(c in "0123456789abcdefABCDEF" for c in value[1:]):
        return value.upper()
    return None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SkylightConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the calendar entities, adding category calendars as they appear."""
    coordinator = entry.runtime_data.calendar
    known: set[str] = set()

    @callback
    def _add_new() -> None:
        data = coordinator.data
        wanted = [ALL, UNCATEGORIZED]
        wanted += [cid for cid, cat in data.categories.items() if cat.linked_to_profile]
        used = {cid for item in data.items for cid in item.category_ids}
        wanted += [cid for cid in data.categories if cid in used]
        new = [key for key in dict.fromkeys(wanted) if key not in known]
        if new:
            known.update(new)
            async_add_entities(SkylightCalendarEntity(coordinator, key) for key in new)

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class SkylightCalendarEntity(CoordinatorEntity[SkylightCalendarCoordinator], CalendarEntity):
    """One Skylight calendar view: all events, one category, or uncategorized events."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: SkylightCalendarCoordinator, key: str) -> None:
        """Initialize the entity. key is ALL, UNCATEGORIZED or a category id."""
        super().__init__(coordinator)
        self._key = key
        frame_id = coordinator.frame_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, frame_id)},
            name=coordinator.config_entry.title,
            manufacturer="Skylight",
            entry_type=DeviceEntryType.SERVICE,
        )
        if key == ALL:
            # Unique ID kept from the first calendar release
            self._attr_unique_id = f"{frame_id}_calendar"
            self._attr_name = "Calendar"
        elif key == UNCATEGORIZED:
            self._attr_unique_id = f"{frame_id}_calendar_uncategorized"
            self._attr_name = "Other events"
        else:
            category = coordinator.data.categories[key]
            self._attr_unique_id = f"{frame_id}_calendar_category_{key}"
            self._attr_name = category.label or f"Category {key}"
            # Only used when the entity is first registered; users can recolor it
            self._attr_initial_color = _color(category.color)

    def _matches(self) -> Callable[[SkylightCalendarItem], bool]:
        if self._key == ALL:
            return lambda item: True
        if self._key == UNCATEGORIZED:
            return lambda item: not item.category_ids
        return lambda item: self._key in item.category_ids

    @callback
    def _handle_coordinator_update(self) -> None:
        """Follow category renames made in Skylight."""
        category = self.coordinator.data.categories.get(self._key)
        if category is not None and category.label:
            self._attr_name = category.label
        super()._handle_coordinator_update()

    @property
    def event(self) -> CalendarEvent | None:
        """The event happening now, or else the next upcoming one."""
        now = dt_util.now()
        matches = self._matches()
        for item in self.coordinator.data.items:
            if matches(item) and item.event.end_datetime_local > now:
                return item.event
        return None

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        """Return events in a date range (calendar panel, calendar.get_events)."""
        try:
            items = await self.coordinator.async_items_in_range(start_date, end_date)
        except (AuthenticationError, NotAuthorizedError) as err:
            self.coordinator.config_entry.async_start_reauth(hass)
            raise HomeAssistantError(f"Skylight rejected the credentials: {err}") from err
        except (SkylightError, aiohttp.ClientError, TimeoutError) as err:
            raise HomeAssistantError(f"Error fetching Skylight calendar: {err}") from err
        matches = self._matches()
        return [item.event for item in items if matches(item)]
