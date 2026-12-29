"""Tests for the Skylight Calendar to-do entities."""

from __future__ import annotations

from datetime import timedelta

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.todo import DOMAIN as TODO_DOMAIN
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from pyskylight import AuthenticationError, SkylightError
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.skylight_calendar.const import DOMAIN

from .conftest import FRAME_ID, GROCERY_ID, FakeSkylight

GROCERY = "todo.skylight_grocery_list"


@pytest.fixture
async def entry(hass: HomeAssistant, fake_skylight: FakeSkylight, entry_data) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=FRAME_ID, data=entry_data, title="Home")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _items(hass: HomeAssistant, entity_id: str = GROCERY) -> list[dict]:
    result = await hass.services.async_call(
        TODO_DOMAIN, "get_items", {ATTR_ENTITY_ID: entity_id}, blocking=True, return_response=True
    )
    return result[entity_id]["items"]


async def test_entities_and_items(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    assert entry.state is ConfigEntryState.LOADED
    # State is the number of unchecked items
    assert hass.states.get(GROCERY).state == "1"
    assert hass.states.get("todo.skylight_to_do_list").state == "0"
    items = await _items(hass)
    assert [(i["summary"], i["status"]) for i in items] == [
        ("Strawberries", "needs_action"),
        ("Milk", "completed"),
    ]


async def test_add_item(
    hass: HomeAssistant, entry: MockConfigEntry, fake_skylight: FakeSkylight
) -> None:
    await hass.services.async_call(
        TODO_DOMAIN, "add_item", {ATTR_ENTITY_ID: GROCERY, "item": "Eggs"}, blocking=True
    )
    fake_skylight.create_list_item.assert_awaited_once_with(FRAME_ID, GROCERY_ID, "Eggs")
    assert hass.states.get(GROCERY).state == "2"
    assert "Eggs" in [i["summary"] for i in await _items(hass)]


async def test_check_off_and_rename(
    hass: HomeAssistant, entry: MockConfigEntry, fake_skylight: FakeSkylight
) -> None:
    await hass.services.async_call(
        TODO_DOMAIN,
        "update_item",
        {ATTR_ENTITY_ID: GROCERY, "item": "Strawberries", "status": "completed"},
        blocking=True,
    )
    fake_skylight.update_list_item.assert_awaited_with(
        FRAME_ID, GROCERY_ID, "1", label="Strawberries", status="completed"
    )
    assert hass.states.get(GROCERY).state == "0"

    await hass.services.async_call(
        TODO_DOMAIN,
        "update_item",
        {ATTR_ENTITY_ID: GROCERY, "item": "Milk", "rename": "Oat milk", "status": "needs_action"},
        blocking=True,
    )
    fake_skylight.update_list_item.assert_awaited_with(
        FRAME_ID, GROCERY_ID, "2", label="Oat milk", status="pending"
    )
    items = await _items(hass)
    assert ("Oat milk", "needs_action") in [(i["summary"], i["status"]) for i in items]


async def test_delete_and_clear_completed(
    hass: HomeAssistant, entry: MockConfigEntry, fake_skylight: FakeSkylight
) -> None:
    await hass.services.async_call(
        TODO_DOMAIN, "remove_item", {ATTR_ENTITY_ID: GROCERY, "item": "Strawberries"}, blocking=True
    )
    fake_skylight.delete_list_item.assert_awaited_once_with(FRAME_ID, GROCERY_ID, "1")

    for label in ("A", "B"):
        await hass.services.async_call(
            TODO_DOMAIN, "add_item", {ATTR_ENTITY_ID: GROCERY, "item": label}, blocking=True
        )
        await hass.services.async_call(
            TODO_DOMAIN,
            "update_item",
            {ATTR_ENTITY_ID: GROCERY, "item": label, "status": "completed"},
            blocking=True,
        )
    await hass.services.async_call(
        TODO_DOMAIN, "remove_completed_items", {ATTR_ENTITY_ID: GROCERY}, blocking=True
    )
    # One bulk request for all three completed items (Milk, A, B)
    fake_skylight.delete_list_items.assert_awaited_once()
    assert sorted(fake_skylight.delete_list_items.await_args.args[2]) == ["1001", "1002", "2"]
    assert await _items(hass) == []


async def test_api_error_raises(
    hass: HomeAssistant, entry: MockConfigEntry, fake_skylight: FakeSkylight
) -> None:
    fake_skylight.create_list_item.side_effect = SkylightError("422")
    with pytest.raises(HomeAssistantError, match="Could not add the item"):
        await hass.services.async_call(
            TODO_DOMAIN, "add_item", {ATTR_ENTITY_ID: GROCERY, "item": "Eggs"}, blocking=True
        )


async def test_polling_picks_up_external_changes(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    fake_skylight: FakeSkylight,
    freezer: FrozenDateTimeFactory,
) -> None:
    fake_skylight.lists[GROCERY_ID]["items"].append(["9", "Bread", "pending"])
    fake_skylight.lists["300"] = {"label": "Costco", "items": [["10", "Paper towels", "pending"]]}
    freezer.tick(timedelta(seconds=61))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(GROCERY).state == "2"
    # A list created in Skylight appears without restarting
    assert hass.states.get("todo.skylight_costco").state == "1"


async def test_auth_failure_starts_reauth(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    fake_skylight: FakeSkylight,
    freezer: FrozenDateTimeFactory,
) -> None:
    fake_skylight.request.side_effect = AuthenticationError("expired")
    freezer.tick(timedelta(seconds=61))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)
    flows = hass.config_entries.flow.async_progress()
    assert any(f["context"]["source"] == "reauth" for f in flows)


async def test_unload(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


# ---------------------------------------------------------------- performance behavior


async def test_change_shows_immediately_then_refreshes_one_list(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    fake_skylight: FakeSkylight,
    freezer: FrozenDateTimeFactory,
) -> None:
    fake_skylight.request.reset_mock()
    await hass.services.async_call(
        TODO_DOMAIN,
        "update_item",
        {ATTR_ENTITY_ID: GROCERY, "item": "Strawberries", "status": "completed"},
        blocking=True,
    )
    # Updated from the local copy: no request to Skylight's lists yet
    assert hass.states.get(GROCERY).state == "0"
    fake_skylight.request.assert_not_called()

    # The changed list (only) is re-fetched in the background shortly after
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)
    paths = [c.args[1] for c in fake_skylight.request.await_args_list]
    assert paths == [f"/api/frames/{FRAME_ID}/lists/{GROCERY_ID}"]
    assert hass.states.get(GROCERY).state == "0"


async def test_quick_changes_share_one_refresh(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    fake_skylight: FakeSkylight,
    freezer: FrozenDateTimeFactory,
) -> None:
    fake_skylight.request.reset_mock()
    for label in ("Eggs", "Flour", "Sugar"):
        await hass.services.async_call(
            TODO_DOMAIN, "add_item", {ATTR_ENTITY_ID: GROCERY, "item": label}, blocking=True
        )
    assert hass.states.get(GROCERY).state == "4"
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)
    assert fake_skylight.request.await_count == 1


async def test_failed_change_resyncs_list(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    fake_skylight: FakeSkylight,
    freezer: FrozenDateTimeFactory,
) -> None:
    fake_skylight.update_list_item.side_effect = SkylightError("500")
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            TODO_DOMAIN,
            "update_item",
            {ATTR_ENTITY_ID: GROCERY, "item": "Strawberries", "status": "completed"},
            blocking=True,
        )
    # Local copy unchanged on failure
    assert hass.states.get(GROCERY).state == "1"
    fake_skylight.request.reset_mock()
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)
    assert fake_skylight.request.await_count == 1


async def test_unchanged_poll_does_not_rewrite_state(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    before = hass.states.get(GROCERY).last_updated
    freezer.tick(timedelta(seconds=61))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(GROCERY).last_updated == before


async def test_checked_off_items_are_limited(
    hass: HomeAssistant, fake_skylight: FakeSkylight, entry_data
) -> None:
    fake_skylight.lists[GROCERY_ID]["items"] = [["p1", "Bread", "pending"]] + [
        [f"c{n}", f"Old {n}", "completed", f"2026-01-01T00:00:{n:02d}Z"] for n in range(60)
    ]
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=FRAME_ID,
        data=entry_data,
        options={"completed_limit": 3},
        title="Home",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    items = await _items(hass)
    assert [(i["summary"], i["status"]) for i in items] == [
        ("Bread", "needs_action"),
        ("Old 59", "completed"),  # most recently added first
        ("Old 58", "completed"),
        ("Old 57", "completed"),
    ]


async def test_default_limit_is_50(
    hass: HomeAssistant, fake_skylight: FakeSkylight, entry_data
) -> None:
    fake_skylight.lists[GROCERY_ID]["items"] = [
        [f"c{n}", f"Old {n}", "completed", f"2026-01-01T00:{n // 60:02d}:{n % 60:02d}Z"]
        for n in range(80)
    ]
    entry = MockConfigEntry(domain=DOMAIN, unique_id=FRAME_ID, data=entry_data, title="Home")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert len(await _items(hass)) == 50
