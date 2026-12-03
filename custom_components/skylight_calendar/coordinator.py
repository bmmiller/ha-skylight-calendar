"""Data update coordinator for Skylight Calendar."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import aiohttp
from homeassistant.components.calendar import CalendarEvent
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from pyskylight import (
    AuthenticationError,
    NotAuthorizedError,
    Skylight,
    SkylightError,
    SkylightList,
)
from pyskylight import CalendarEvent as SkylightEvent

from .const import CALENDAR_LOOKAHEAD, CALENDAR_SCAN_INTERVAL, DOMAIN, LOGGER, SCAN_INTERVAL


@dataclass
class SkylightData:
    """Runtime data for a config entry."""

    lists: SkylightCoordinator
    calendar: SkylightCalendarCoordinator


type SkylightConfigEntry = ConfigEntry[SkylightData]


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


def _raw_date(value: object) -> date | None:
    """The calendar date written in an API timestamp, ignoring its time zone."""
    if isinstance(value, str) and len(value) >= 10:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def to_ha_event(event: SkylightEvent) -> CalendarEvent | None:
    """Convert a Skylight event to a Home Assistant calendar event.

    All-day events use the date written in the API's timestamp, so a stored
    midnight is never shifted into the previous day by a time zone conversion,
    and their length in days comes from the start/end difference. That handles
    both an exclusive end (next midnight) and an inclusive one (23:59 the same day).
    """
    if event.starts_at is None or (event.status or "").lower() == "cancelled":
        return None
    raw = event.attributes
    summary = event.summary or "(no title)"

    if event.all_day:
        start_d = _raw_date(raw.get("starts_at")) or event.starts_at.date()
        days = 1
        if event.ends_at is not None and event.ends_at > event.starts_at:
            days = max(1, round((event.ends_at - event.starts_at).total_seconds() / 86400))
        start: date | datetime = start_d
        end: date | datetime = start_d + timedelta(days=days)
    else:
        start = dt_util.as_local(event.starts_at)
        ends_at = event.ends_at if event.ends_at and event.ends_at > event.starts_at else None
        end = dt_util.as_local(ends_at) if ends_at else start + timedelta(hours=1)

    return CalendarEvent(
        start=start,
        end=end,
        summary=summary,
        description=event.description or None,
        location=event.location or None,
        uid=event.id,
    )


async def fetch_events(
    client: Skylight, frame_id: str, time_zone: str, start: datetime, end: datetime
) -> list[CalendarEvent]:
    """Fetch events overlapping [start, end) and convert them, sorted by start.

    The query is padded by a day on each side (the API takes dates, and treats
    date_max as exclusive), then trimmed to the requested range.
    """
    date_min = (dt_util.as_local(start).date() - timedelta(days=1)).isoformat()
    date_max = (dt_util.as_local(end).date() + timedelta(days=2)).isoformat()
    events = await client.get_calendar_events(frame_id, date_min, date_max, timezone=time_zone)

    result: list[CalendarEvent] = []
    seen: set[str] = set()
    for skylight_event in events:
        ha_event = to_ha_event(skylight_event)
        if ha_event is None or (ha_event.uid and ha_event.uid in seen):
            continue
        if ha_event.end_datetime_local > start and ha_event.start_datetime_local < end:
            result.append(ha_event)
            if ha_event.uid:
                seen.add(ha_event.uid)
    result.sort(key=lambda e: e.start_datetime_local)
    return result


class SkylightCalendarCoordinator(DataUpdateCoordinator[list[CalendarEvent]]):
    """Keeps the upcoming events, used for the calendar entity's current/next event."""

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
            name=f"{DOMAIN}_calendar",
            update_interval=CALENDAR_SCAN_INTERVAL,
        )
        self.client = client
        self.frame_id = frame_id

    async def _async_update_data(self) -> list[CalendarEvent]:
        """Fetch events from the start of today through the lookahead window."""
        start = dt_util.start_of_local_day()
        try:
            return await fetch_events(
                self.client,
                self.frame_id,
                self.hass.config.time_zone,
                start,
                start + CALENDAR_LOOKAHEAD,
            )
        except (AuthenticationError, NotAuthorizedError) as err:
            raise ConfigEntryAuthFailed(f"Skylight rejected the credentials: {err}") from err
        except (SkylightError, aiohttp.ClientError, TimeoutError) as err:
            raise UpdateFailed(f"Error fetching Skylight calendar: {err}") from err
