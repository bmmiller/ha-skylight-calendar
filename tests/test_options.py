"""Tests for turning Skylight calendar sync on and off."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.skylight_calendar.const import DOMAIN

from .conftest import FRAME_ID, FakeSkylight

PROFILE = {
    "id": "1",
    "type": "category",
    "attributes": {"label": "Alex", "color": "#4A84E6", "linked_to_profile": True},
}


def _calendar_entities(hass: HomeAssistant, entry: MockConfigEntry) -> list[str]:
    registry = er.async_get(hass)
    return sorted(
        e.entity_id
        for e in er.async_entries_for_config_entry(registry, entry.entry_id)
        if e.domain == "calendar"
    )


async def _setup(hass: HomeAssistant, entry_data, options=None) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=FRAME_ID, data=entry_data, options=options or {}, title="Home"
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _set_option(hass: HomeAssistant, entry: MockConfigEntry, value: bool) -> None:
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"sync_calendar": value}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()


async def test_existing_entries_without_option_sync_calendar(
    hass: HomeAssistant, fake_skylight: FakeSkylight, entry_data
) -> None:
    """Entries created before the option existed keep their calendars."""
    fake_skylight.categories = [PROFILE]
    entry = await _setup(hass, entry_data)
    assert _calendar_entities(hass, entry) == [
        "calendar.skylight_alex",
        "calendar.skylight_all_events",
        "calendar.skylight_other_events",
    ]


async def test_turning_calendar_off_removes_everything(
    hass: HomeAssistant, fake_skylight: FakeSkylight, entry_data
) -> None:
    fake_skylight.categories = [PROFILE]
    entry = await _setup(hass, entry_data)
    registry = er.async_get(hass)
    # A user customization that must not survive
    registry.async_update_entity("calendar.skylight_alex", name="My name")

    fake_skylight.get_calendar_events.reset_mock()
    fake_skylight.get_categories.reset_mock()
    await _set_option(hass, entry, False)

    assert entry.state is ConfigEntryState.LOADED
    assert entry.options == {"sync_calendar": False, "completed_limit": 50}
    assert _calendar_entities(hass, entry) == []
    assert hass.states.async_entity_ids("calendar") == []
    # No leftover records from which Home Assistant would restore old settings
    assert not [k for k in registry.deleted_entities if k[0] == "calendar" and k[1] == DOMAIN]
    # No calendar requests to Skylight anymore; lists still work
    fake_skylight.get_calendar_events.assert_not_called()
    fake_skylight.get_categories.assert_not_called()
    assert hass.states.get("todo.skylight_grocery_list").state == "1"

    # And back on: calendars return with their Skylight color, customizations gone
    await _set_option(hass, entry, True)
    assert "calendar.skylight_alex" in _calendar_entities(hass, entry)
    alex = registry.async_get("calendar.skylight_alex")
    assert alex.name is None
    assert alex.options["calendar"]["color"] == "#4A84E6"
    assert hass.states.get("calendar.skylight_alex") is not None


async def test_setup_with_calendar_off(
    hass: HomeAssistant, fake_skylight: FakeSkylight, entry_data
) -> None:
    entry = await _setup(hass, entry_data, {"sync_calendar": False})
    assert _calendar_entities(hass, entry) == []
    fake_skylight.get_calendar_events.assert_not_called()
    assert hass.states.get("todo.skylight_grocery_list") is not None
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_options_form_shows_current_value(
    hass: HomeAssistant, fake_skylight: FakeSkylight, entry_data
) -> None:
    entry = await _setup(hass, entry_data, {"sync_calendar": False})
    result = await hass.config_entries.options.async_init(entry.entry_id)
    schema = result["data_schema"].schema
    key = next(k for k in schema if k == "sync_calendar")
    assert key.default() is False


async def test_completed_limit_option(
    hass: HomeAssistant, fake_skylight: FakeSkylight, entry_data
) -> None:
    fake_skylight.lists["100"]["items"] = [
        [f"c{n}", f"Old {n}", "completed", f"2026-01-01T00:00:{n:02d}Z"] for n in range(10)
    ]
    entry = await _setup(hass, entry_data)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"sync_calendar": True, "completed_limit": 2}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options == {"sync_calendar": True, "completed_limit": 2}
    items = await hass.services.async_call(
        "todo",
        "get_items",
        {"entity_id": "todo.skylight_grocery_list"},
        blocking=True,
        return_response=True,
    )
    assert [i["summary"] for i in items["todo.skylight_grocery_list"]["items"]] == [
        "Old 9",
        "Old 8",
    ]
