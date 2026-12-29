"""Tests for the Skylight Calendar calendar entity."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.calendar import DOMAIN as CALENDAR_DOMAIN
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pyskylight import CalendarEvent as SkylightEvent
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.skylight_calendar.const import DOMAIN
from custom_components.skylight_calendar.coordinator import to_ha_event

from .conftest import FRAME_ID, FakeSkylight

CAL = "calendar.skylight_all_events"
OTHER = "calendar.skylight_other_events"
TZ = "America/Chicago"
CHI = ZoneInfo(TZ)


def ev(
    eid: str,
    summary: str,
    starts_at: str | None,
    ends_at: str | None,
    categories: list[str] | None = None,
    **attrs: Any,
) -> dict:
    """A raw calendar_event resource, optionally tagged with category ids."""
    resource: dict[str, Any] = {
        "id": eid,
        "type": "calendar_event",
        "attributes": {"summary": summary, "starts_at": starts_at, "ends_at": ends_at, **attrs},
    }
    if categories is not None:
        resource["relationships"] = {
            "categories": {"data": [{"type": "category", "id": c} for c in categories]}
        }
    return resource


def cat(cid: str, label: str, color: str | None, profile: bool) -> dict:
    """A raw category resource."""
    return {
        "id": cid,
        "type": "category",
        "attributes": {"label": label, "color": color, "linked_to_profile": profile},
    }


def convert(raw: dict):
    return to_ha_event(SkylightEvent.from_resource(raw))


@pytest.fixture
async def tz(hass: HomeAssistant) -> None:
    await hass.config.async_set_time_zone(TZ)


# ---------------------------------------------------------------- conversion


@pytest.mark.parametrize(
    ("starts_at", "ends_at", "start", "end"),
    [
        # Exclusive end: midnight to next midnight, stored as UTC
        (
            "2026-12-05T00:00:00.000Z",
            "2026-12-06T00:00:00.000Z",
            date(2026, 12, 5),
            date(2026, 12, 6),
        ),
        # Inclusive end: same day 23:59
        ("2026-12-05T00:00:00Z", "2026-12-05T23:59:59Z", date(2026, 12, 5), date(2026, 12, 6)),
        # Local midnight expressed in UTC must not shift to the previous day
        ("2026-12-05T06:00:00Z", "2026-12-06T06:00:00Z", date(2026, 12, 5), date(2026, 12, 6)),
        # With an explicit offset
        (
            "2026-12-05T00:00:00-06:00",
            "2026-12-06T00:00:00-06:00",
            date(2026, 12, 5),
            date(2026, 12, 6),
        ),
        # Multi-day
        ("2026-12-05T00:00:00Z", "2026-12-08T00:00:00Z", date(2026, 12, 5), date(2026, 12, 8)),
        # Zero-length or missing end still lasts one day
        ("2026-12-05T00:00:00Z", "2026-12-05T00:00:00Z", date(2026, 12, 5), date(2026, 12, 6)),
        ("2026-12-05T00:00:00Z", None, date(2026, 12, 5), date(2026, 12, 6)),
    ],
)
async def test_all_day_conversion(hass, tz, starts_at, ends_at, start, end) -> None:
    event = convert(ev("1", "Holiday", starts_at, ends_at, all_day=True))
    assert (event.start, event.end) == (start, end)
    assert event.all_day


async def test_timed_conversion(hass, tz) -> None:
    event = convert(
        ev(
            "7",
            "Dentist",
            "2026-12-05T15:00:00Z",
            "2026-12-05T16:30:00Z",
            all_day=False,
            location="Main St",
            description="Bring card",
        )
    )
    assert event.start == datetime(2026, 12, 5, 9, 0, tzinfo=CHI)
    assert event.end == datetime(2026, 12, 5, 10, 30, tzinfo=CHI)
    assert (event.summary, event.location, event.description, event.uid) == (
        "Dentist",
        "Main St",
        "Bring card",
        "7",
    )
    # Missing or non-positive end: one hour
    event = convert(ev("8", "Call", "2026-12-05T15:00:00Z", "2026-12-05T15:00:00Z"))
    assert event.end - event.start == timedelta(hours=1)


async def test_skipped_events(hass, tz) -> None:
    assert convert(ev("1", "X", "2026-12-05T15:00:00Z", None, status="cancelled")) is None
    assert convert(ev("2", "X", None, None)) is None
    assert convert(ev("3", None, "2026-12-05T15:00:00Z", None)).summary == "(no title)"


# ---------------------------------------------------------------- entity


@pytest.fixture
async def entry(
    hass: HomeAssistant, tz, fake_skylight: FakeSkylight, entry_data, freezer: FrozenDateTimeFactory
) -> MockConfigEntry:
    freezer.move_to(datetime(2026, 12, 5, 9, 30, tzinfo=CHI))
    fake_skylight.categories = [
        cat("1", "Alex", "#4A84E6", True),
        cat("2", "Sam", "f63922", True),  # color without '#'
        cat("3", "Pat", "#F8CC50", True),  # profile with no events
        cat("4", "Team Games", "#123456", False),  # non-profile category with events
        cat("5", "Archived", "#000000", False),  # non-profile category without events
    ]
    fake_skylight.events = [
        # 9:00-10:00 local, Alex
        ev("10", "Dentist", "2026-12-05T15:00:00Z", "2026-12-05T16:00:00Z", ["1"]),
        # 17:00-18:30 local, Alex and Sam
        ev("11", "Soccer", "2026-12-05T23:00:00Z", "2026-12-06T00:30:00Z", ["1", "2"]),
        ev("12", "Trip", "2026-12-07T00:00:00Z", "2026-12-09T00:00:00Z", [], all_day=True),
        ev("13", "Cancelled", "2026-12-05T18:00:00Z", None, ["1"], status="cancelled"),
        ev("14", "Big Game", "2026-12-06T01:00:00Z", "2026-12-06T03:00:00Z", ["4"]),
    ]
    entry = MockConfigEntry(domain=DOMAIN, unique_id=FRAME_ID, data=entry_data, title="Home")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_state_current_and_next_event(
    hass: HomeAssistant, entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    state = hass.states.get(CAL)
    assert state.state == "on"  # Dentist is happening at 9:30
    assert state.attributes["message"] == "Dentist"

    freezer.move_to(datetime(2026, 12, 5, 10, 30, tzinfo=CHI))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    state = hass.states.get(CAL)
    assert state.state == "off"
    assert state.attributes["message"] == "Soccer (Alex, Sam)"  # next event


async def test_get_events_action(
    hass: HomeAssistant, entry: MockConfigEntry, fake_skylight: FakeSkylight
) -> None:
    result = await hass.services.async_call(
        CALENDAR_DOMAIN,
        "get_events",
        {
            ATTR_ENTITY_ID: CAL,
            "start_date_time": "2026-12-05T00:00:00-06:00",
            "end_date_time": "2026-12-10T00:00:00-06:00",
        },
        blocking=True,
        return_response=True,
    )
    events = result[CAL]["events"]
    assert [(e["summary"], e["start"], e["end"]) for e in events] == [
        ("Dentist", "2026-12-05T09:00:00-06:00", "2026-12-05T10:00:00-06:00"),
        ("Soccer (Alex, Sam)", "2026-12-05T17:00:00-06:00", "2026-12-05T18:30:00-06:00"),
        ("Big Game", "2026-12-05T19:00:00-06:00", "2026-12-05T21:00:00-06:00"),
        ("Trip", "2026-12-07", "2026-12-09"),
    ]
    # Query padded by a day each side, with the HA time zone and categories side-loaded
    args = fake_skylight.get_calendar_events.await_args
    assert args.args == (FRAME_ID, "2026-12-04", "2026-12-12")
    assert args.kwargs == {"timezone": TZ, "include": ["categories"]}


async def test_get_events_trims_to_range(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    result = await hass.services.async_call(
        CALENDAR_DOMAIN,
        "get_events",
        {
            ATTR_ENTITY_ID: CAL,
            "start_date_time": "2026-12-05T12:00:00-06:00",
            "end_date_time": "2026-12-06T00:00:00-06:00",
        },
        blocking=True,
        return_response=True,
    )
    assert [e["summary"] for e in result[CAL]["events"]] == ["Soccer (Alex, Sam)", "Big Game"]


# ---------------------------------------------------------------- per-category calendars

CATEGORY_CALS = {
    "calendar.skylight_alex": "#4A84E6",
    "calendar.skylight_sam": "#F63922",
    "calendar.skylight_pat": "#F8CC50",
    "calendar.skylight_team_games": "#123456",
}


async def test_category_calendars_and_colors(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    registry = er.async_get(hass)
    for entity_id, color in CATEGORY_CALS.items():
        reg = registry.async_get(entity_id)
        assert reg is not None, entity_id
        assert reg.options["calendar"]["color"] == color
        assert hass.states.get(entity_id).attributes["friendly_name"] in (
            "Skylight Alex",
            "Skylight Sam",
            "Skylight Pat",
            "Skylight Team Games",
        )
    assert hass.states.get(OTHER) is not None
    # Non-profile category with no events gets no calendar
    assert hass.states.get("calendar.skylight_archived") is None
    # The all-events calendar has no default color and is hidden by default
    all_events = registry.async_get(CAL)
    assert "calendar" not in all_events.options
    assert all_events.hidden_by is er.RegistryEntryHider.INTEGRATION


async def _events(hass: HomeAssistant, entity_id: str) -> list[str]:
    result = await hass.services.async_call(
        CALENDAR_DOMAIN,
        "get_events",
        {
            ATTR_ENTITY_ID: entity_id,
            "start_date_time": "2026-12-05T00:00:00-06:00",
            "end_date_time": "2026-12-10T00:00:00-06:00",
        },
        blocking=True,
        return_response=True,
    )
    return [e["summary"] for e in result[entity_id]["events"]]


async def test_each_event_in_exactly_one_calendar(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    assert await _events(hass, "calendar.skylight_alex") == ["Dentist", "Soccer (Alex, Sam)"]
    assert (
        await _events(hass, "calendar.skylight_sam") == []
    )  # shared event goes to the first person
    assert await _events(hass, "calendar.skylight_pat") == []
    assert await _events(hass, "calendar.skylight_team_games") == ["Big Game"]
    assert await _events(hass, OTHER) == ["Trip"]

    placed: list[str] = []
    for entity_id in [*CATEGORY_CALS, OTHER]:
        placed += await _events(hass, entity_id)
    assert sorted(placed) == sorted(await _events(hass, CAL))


async def test_person_wins_over_synced_calendar(
    hass: HomeAssistant, tz, fake_skylight: FakeSkylight, entry_data, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(datetime(2026, 12, 5, 9, 30, tzinfo=CHI))
    fake_skylight.categories = [
        cat("1", "Alex", "#4A84E6", True),
        cat("4", "Camp", "#123456", False),
    ]
    fake_skylight.events = [
        ev("20", "Bball camp", "2026-12-06T15:00:00Z", "2026-12-06T17:00:00Z", ["4", "1"])
    ]
    entry = MockConfigEntry(domain=DOMAIN, unique_id=FRAME_ID, data=entry_data, title="Home")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert await _events(hass, "calendar.skylight_alex") == ["Bball camp"]
    # The synced calendar is never the event's home, so it gets no entity
    assert hass.states.get("calendar.skylight_camp") is None


async def test_category_state(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    assert hass.states.get("calendar.skylight_alex").state == "on"  # Dentist now
    assert hass.states.get("calendar.skylight_sam").state == "off"
    assert hass.states.get("calendar.skylight_pat").state == "off"


async def test_range_query_shared_between_calendars(
    hass: HomeAssistant, entry: MockConfigEntry, fake_skylight: FakeSkylight
) -> None:
    fake_skylight.get_calendar_events.reset_mock()
    for entity_id in [CAL, *CATEGORY_CALS, OTHER]:
        await _events(hass, entity_id)
    assert fake_skylight.get_calendar_events.await_count == 1


async def test_new_category_appears(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    fake_skylight: FakeSkylight,
    freezer: FrozenDateTimeFactory,
) -> None:
    fake_skylight.categories.append(cat("6", "Robin", "#00AA00", True))
    freezer.tick(timedelta(minutes=6))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get("calendar.skylight_robin") is not None


async def test_upgrade_keeps_existing_entity_ids(
    hass: HomeAssistant, tz, fake_skylight: FakeSkylight, entry_data, freezer: FrozenDateTimeFactory
) -> None:
    """Entities registered by v0.3.0 keep their IDs (and colors) after the rename."""
    freezer.move_to(datetime(2026, 12, 5, 9, 30, tzinfo=CHI))
    fake_skylight.categories = [cat("1", "Alex", "#4A84E6", True)]
    entry = MockConfigEntry(domain=DOMAIN, unique_id=FRAME_ID, data=entry_data, title="Home")
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "calendar",
        DOMAIN,
        f"{FRAME_ID}_calendar",
        suggested_object_id="home_calendar",
        config_entry=entry,
    )
    registry.async_get_or_create(
        "calendar",
        DOMAIN,
        f"{FRAME_ID}_calendar_category_1",
        suggested_object_id="home_alex",
        config_entry=entry,
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("calendar.home_alex").attributes["friendly_name"] == "Skylight Alex"
    assert hass.states.get("calendar.home_calendar") is not None


async def test_names(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    assert hass.states.get(CAL).attributes["friendly_name"] == "Skylight All events"
    assert hass.states.get(OTHER).attributes["friendly_name"] == "Skylight Other events"
