"""Data update coordinator for Skylight Calendar."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine, Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import aiohttp
from homeassistant.components.calendar import CalendarEvent
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from pyskylight import (
    AuthenticationError,
    Category,
    NotAuthorizedError,
    Skylight,
    SkylightError,
)
from pyskylight import CalendarEvent as SkylightEvent

from .const import (
    CALENDAR_LOOKAHEAD,
    CALENDAR_SCAN_INTERVAL,
    DOMAIN,
    LIST_REFRESH_DELAY,
    LOGGER,
    RANGE_CACHE_SECONDS,
    SCAN_INTERVAL,
)


@dataclass
class SkylightData:
    """Runtime data for a config entry."""

    lists: SkylightCoordinator
    calendar: SkylightCalendarCoordinator | None


type SkylightConfigEntry = ConfigEntry[SkylightData]


@dataclass(frozen=True, slots=True)
class ListItemData:
    """The parts of a Skylight list item the integration uses."""

    id: str
    label: str
    completed: bool
    created_at: str


@dataclass(frozen=True, slots=True)
class ListData:
    """A Skylight list and its items, in Skylight's order."""

    id: str
    label: str
    items: tuple[ListItemData, ...]


def parse_list(payload: Any) -> ListData:
    """Read a GET /lists/{id} response directly.

    Building pyskylight models for a list with a thousand checked-off items
    takes ~100 ms of event-loop time (it resolves type hints per item); reading
    the few fields used here takes ~1 ms.
    """
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        raise SkylightError("Unexpected list response from Skylight")
    attributes = data.get("attributes") or {}
    items = []
    for resource in payload.get("included") or ():
        if not isinstance(resource, dict) or resource.get("type") != "list_item":
            continue
        attrs = resource.get("attributes") or {}
        items.append(
            ListItemData(
                id=str(resource.get("id", "")),
                label=str(attrs.get("label") or ""),
                completed=attrs.get("status") == "completed",
                created_at=str(attrs.get("created_at") or ""),
            )
        )
    return ListData(
        id=str(data.get("id", "")), label=str(attributes.get("label") or ""), items=tuple(items)
    )


class SkylightCoordinator(DataUpdateCoordinator[dict[str, ListData]]):
    """Every list on the frame, with its items, keyed by list id.

    Polls all lists every SCAN_INTERVAL. After a change made from Home
    Assistant, the local copy is updated at once (so the UI never waits on
    Skylight) and only the changed list is re-fetched in the background.
    Listeners are only called when the data actually changed.
    """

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
            always_update=False,
        )
        self.client = client
        self.frame_id = frame_id
        self._list_refreshers: dict[str, Debouncer[Coroutine[Any, Any, None]]] = {}

    def _path(self, suffix: str = "") -> str:
        return f"/api/frames/{self.frame_id}/lists{suffix}"

    async def _fetch_list(self, list_id: str) -> ListData:
        return parse_list(await self.client.request("GET", self._path(f"/{list_id}")))

    async def _async_update_data(self) -> dict[str, ListData]:
        """Fetch all lists and their items."""
        try:
            index = await self.client.request("GET", self._path())
            ids = [
                str(r["id"])
                for r in (index or {}).get("data") or ()
                if isinstance(r, dict) and "id" in r
            ]
            full = await asyncio.gather(*(self._fetch_list(list_id) for list_id in ids))
        except (AuthenticationError, NotAuthorizedError) as err:
            raise ConfigEntryAuthFailed(f"Skylight rejected the credentials: {err}") from err
        except (SkylightError, aiohttp.ClientError, TimeoutError) as err:
            raise UpdateFailed(f"Error talking to Skylight: {err}") from err
        return {lst.id: lst for lst in full}

    @callback
    def async_update_list_locally(
        self, list_id: str, items: Callable[[tuple[ListItemData, ...]], Iterable[ListItemData]]
    ) -> None:
        """Apply a change to the local copy of a list right away."""
        current = self.data.get(list_id) if self.data else None
        if current is None:
            return
        new = dict(self.data)
        new[list_id] = ListData(current.id, current.label, tuple(items(current.items)))
        self.async_set_updated_data(new)

    @callback
    def async_schedule_list_refresh(self, list_id: str) -> None:
        """Re-fetch one list in the background, coalescing quick successive changes."""
        refresher = self._list_refreshers.get(list_id)
        if refresher is None:

            async def _refresh() -> None:
                try:
                    fresh = await self._fetch_list(list_id)
                except (SkylightError, aiohttp.ClientError, TimeoutError) as err:
                    LOGGER.debug("Background refresh of list %s failed: %s", list_id, err)
                    return
                if self.data is not None:
                    self.async_set_updated_data({**self.data, list_id: fresh})

            refresher = Debouncer(
                self.hass,
                LOGGER,
                cooldown=LIST_REFRESH_DELAY,
                immediate=False,
                function=_refresh,
                background=True,
            )
            self._list_refreshers[list_id] = refresher
        refresher.async_schedule_call()

    async def async_shutdown(self) -> None:
        """Cancel pending background refreshes."""
        for refresher in self._list_refreshers.values():
            refresher.async_shutdown()
        await super().async_shutdown()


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


@dataclass(frozen=True)
class SkylightCalendarItem:
    """A converted event plus the Skylight categories (profiles) it belongs to."""

    event: CalendarEvent
    category_ids: frozenset[str]


@dataclass
class CalendarData:
    """Upcoming events and the frame's categories, keyed by category id."""

    items: list[SkylightCalendarItem]
    categories: dict[str, Category]


def _category_ids(event: SkylightEvent) -> frozenset[str]:
    ids = set(event.category_ids)
    if event.category_id:
        ids.add(event.category_id)
    return frozenset(str(i) for i in ids)


async def fetch_events(
    client: Skylight, frame_id: str, time_zone: str, start: datetime, end: datetime
) -> list[SkylightCalendarItem]:
    """Fetch events overlapping [start, end) and convert them, sorted by start.

    The query is padded by a day on each side (the API takes dates, and treats
    date_max as exclusive), then trimmed to the requested range.
    """
    date_min = (dt_util.as_local(start).date() - timedelta(days=1)).isoformat()
    date_max = (dt_util.as_local(end).date() + timedelta(days=2)).isoformat()
    events = await client.get_calendar_events(
        frame_id, date_min, date_max, timezone=time_zone, include=["categories"]
    )

    result: list[SkylightCalendarItem] = []
    seen: set[str] = set()
    for skylight_event in events:
        ha_event = to_ha_event(skylight_event)
        if ha_event is None or (ha_event.uid and ha_event.uid in seen):
            continue
        if ha_event.end_datetime_local > start and ha_event.start_datetime_local < end:
            result.append(SkylightCalendarItem(ha_event, _category_ids(skylight_event)))
            if ha_event.uid:
                seen.add(ha_event.uid)
    result.sort(key=lambda item: item.event.start_datetime_local)
    return result


class SkylightCalendarCoordinator(DataUpdateCoordinator[CalendarData]):
    """Upcoming events and categories, plus a short cache for calendar range queries.

    Every calendar entity (one per category) asks for the same range when the
    Calendar panel opens; the cache turns those into a single Skylight request.
    """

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
        self._range_cache: dict[tuple[datetime, datetime], tuple[float, asyncio.Task]] = {}

    async def _async_update_data(self) -> CalendarData:
        """Fetch categories and events from the start of today through the lookahead."""
        start = dt_util.start_of_local_day()
        try:
            categories, items = await asyncio.gather(
                self.client.get_categories(self.frame_id),
                fetch_events(
                    self.client,
                    self.frame_id,
                    self.hass.config.time_zone,
                    start,
                    start + CALENDAR_LOOKAHEAD,
                ),
            )
        except (AuthenticationError, NotAuthorizedError) as err:
            raise ConfigEntryAuthFailed(f"Skylight rejected the credentials: {err}") from err
        except (SkylightError, aiohttp.ClientError, TimeoutError) as err:
            raise UpdateFailed(f"Error fetching Skylight calendar: {err}") from err
        self._range_cache.clear()
        return CalendarData(items=items, categories={str(c.id): c for c in categories})

    async def async_items_in_range(
        self, start: datetime, end: datetime
    ) -> list[SkylightCalendarItem]:
        """Events in a range, shared between entities for RANGE_CACHE_SECONDS."""
        now = self.hass.loop.time()
        key = (start, end)
        cached = self._range_cache.get(key)
        if cached is None or cached[0] < now:
            for stale in [k for k, (expiry, _) in self._range_cache.items() if expiry < now]:
                del self._range_cache[stale]
            task = self.hass.async_create_task(
                fetch_events(self.client, self.frame_id, self.hass.config.time_zone, start, end),
                eager_start=True,
            )
            self._range_cache[key] = (now + RANGE_CACHE_SECONDS, task)
            cached = self._range_cache[key]
        try:
            return await asyncio.shield(cached[1])
        except Exception:
            # Don't keep a failed fetch around for other callers
            if self._range_cache.get(key, (0, None))[1] is cached[1]:
                del self._range_cache[key]
            raise
