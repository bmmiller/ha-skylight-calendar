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
from homeassistant.util import dt as dt_util
from pyskylight import CalendarEvent as SkylightEvent
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.skylight_calendar.const import DOMAIN
from custom_components.skylight_calendar.coordinator import to_ha_event

from .conftest import FRAME_ID, FakeSkylight

CAL = "calendar.home_calendar"
TZ = "America/Chicago"
CHI = ZoneInfo(TZ)


def ev(eid: str, summary: str, starts_at: str, ends_at: str | None, **attrs: Any) -> dict:
    """A raw calendar_event resource."""
    return {
        "id": eid,
        "type": "calendar_event",
        "attributes": {"summary": summary, "starts_at": starts_at, "ends_at": ends_at, **attrs},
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
    fake_skylight.events = [
        ev("10", "Dentist", "2026-12-05T15:00:00Z", "2026-12-05T16:00:00Z"),  # 9:00-10:00 local
        ev("11", "Soccer", "2026-12-05T23:00:00Z", "2026-12-06T00:30:00Z"),  # 17:00-18:30 local
        ev("12", "Trip", "2026-12-07T00:00:00Z", "2026-12-09T00:00:00Z", all_day=True),
        ev("13", "Cancelled", "2026-12-05T18:00:00Z", None, status="cancelled"),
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
    assert state.attributes["message"] == "Soccer"  # next event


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
        ("Soccer", "2026-12-05T17:00:00-06:00", "2026-12-05T18:30:00-06:00"),
        ("Trip", "2026-12-07", "2026-12-09"),
    ]
    # Query padded by a day each side, with the HA time zone
    args = fake_skylight.get_calendar_events.await_args
    assert args.args == (FRAME_ID, "2026-12-04", "2026-12-12")
    assert args.kwargs == {"timezone": TZ}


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
    assert [e["summary"] for e in result[CAL]["events"]] == ["Soccer"]
