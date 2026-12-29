"""Calendar platform for Skylight Calendar.

Home Assistant colors whole calendars, not single events, so Skylight's
profiles and categories become calendar entities, created with the category's
Skylight color. Every event is placed in exactly one of them, so showing all
of them in the Calendar panel shows each event once:

1. the first family-member profile on the event (in Skylight's profile order);
   events for several people list everyone in the title, e.g. "Camp (Alex, Sam)";
2. otherwise its first other category (e.g. a synced team calendar);
3. otherwise ``Skylight other events``.

``Skylight all events`` additionally holds every event, for automations. It is
hidden by default on new installs, as showing it duplicates every event.
"""

from __future__ import annotations

import dataclasses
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
    CalendarData,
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


def placement(item: SkylightCalendarItem, data: CalendarData) -> tuple[str, list[str]]:
    """Where an event goes, and the names of the people on it (in profile order)."""
    categories = data.categories
    ordered = [cid for cid in categories if cid in item.category_ids]
    people = [cid for cid in ordered if categories[cid].linked_to_profile]
    names = [categories[cid].label or cid for cid in people]
    if people:
        return people[0], names
    if ordered:
        return ordered[0], names
    return UNCATEGORIZED, names


def _titled(item: SkylightCalendarItem, names: list[str]) -> CalendarEvent:
    """Name everyone on an event that belongs to several people."""
    if len(names) < 2:
        return item.event
    return dataclasses.replace(item.event, summary=f"{item.event.summary} ({', '.join(names)})")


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
        placed = {placement(item, data)[0] for item in data.items}
        wanted += [cid for cid in data.categories if cid in placed]
        new = [key for key in dict.fromkeys(wanted) if key not in known]
        if new:
            known.update(new)
            async_add_entities(SkylightCalendarEntity(coordinator, key) for key in new)

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class SkylightCalendarEntity(CoordinatorEntity[SkylightCalendarCoordinator], CalendarEntity):
    """One Skylight calendar view: all events, one category, or uncategorized events."""

    # Plain names ("Alex") so the Calendar panel's list stays readable
    _attr_has_entity_name = False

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
            self._attr_name = "Skylight all events"
            # Showing it next to the others would duplicate every event
            self._attr_entity_registry_visible_default = False
        elif key == UNCATEGORIZED:
            self._attr_unique_id = f"{frame_id}_calendar_uncategorized"
            self._attr_name = "Skylight other events"
        else:
            category = coordinator.data.categories[key]
            self._attr_unique_id = f"{frame_id}_calendar_category_{key}"
            self._attr_name = category.label or f"Category {key}"
            # Only used when the entity is first registered; users can recolor it
            self._attr_initial_color = _color(category.color)

    def _events(self, items: list[SkylightCalendarItem]) -> list[CalendarEvent]:
        """This calendar's events, titled with everyone on shared events."""
        data = self.coordinator.data
        result = []
        for item in items:
            key, names = placement(item, data)
            if self._key in (ALL, key):
                result.append(_titled(item, names))
        return result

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
        for event in self._events(self.coordinator.data.items):
            if event.end_datetime_local > now:
                return event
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
        return self._events(items)
