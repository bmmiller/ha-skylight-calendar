"""Fixtures for Skylight Calendar tests."""

from __future__ import annotations

import copy
import dataclasses
import sys
from collections.abc import Generator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from pyskylight import CalendarEvent, Category, Frame, ListItem, SkylightList

# Make `custom_components` importable from the repository root
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

FRAME_ID = "1234567"
GROCERY_ID = "100"
TODO_ID = "200"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load integrations from custom_components."""


def make_list(list_id: str, label: str, items: list[tuple[str, str, str]]) -> SkylightList:
    """Build a SkylightList with items given as (id, label, status)."""
    resource = {"id": list_id, "type": "list", "attributes": {"label": label, "kind": "shopping"}}
    return dataclasses.replace(
        SkylightList.from_resource(resource),
        items=[
            ListItem.from_resource(
                {"id": iid, "type": "list_item", "attributes": {"label": lbl, "status": status}}
            )
            for iid, lbl, status in items
        ],
    )


class FakeSkylight:
    """In-memory stand-in for the Skylight API, patched onto pyskylight.Skylight."""

    def __init__(self) -> None:
        self.lists: dict[str, dict[str, Any]] = {
            GROCERY_ID: {
                "label": "Grocery List",
                "items": [["1", "Strawberries", "pending"], ["2", "Milk", "completed"]],
            },
            TODO_ID: {"label": "To-Do List", "items": []},
        }
        self.next_id = 1000
        self.frames = [
            Frame.from_resource({"id": FRAME_ID, "type": "frame", "attributes": {"name": "Home"}})
        ]
        self.get_frames = AsyncMock(side_effect=self._get_frames)
        self.get_lists = AsyncMock(side_effect=self._get_lists)
        self.get_list = AsyncMock(side_effect=self._get_list)
        self.create_list_item = AsyncMock(side_effect=self._create)
        self.update_list_item = AsyncMock(side_effect=self._update)
        self.delete_list_item = AsyncMock(side_effect=self._delete_one)
        self.delete_list_items = AsyncMock(side_effect=self._delete_many)
        #: Raw GET requests (what the list coordinator uses)
        self.request = AsyncMock(side_effect=self._request)
        self.close = AsyncMock()
        #: Raw calendar_event resources returned for any date range
        self.events: list[dict[str, Any]] = []
        self.get_calendar_events = AsyncMock(side_effect=self._get_events)
        #: Raw category resources (Skylight profiles and calendar categories)
        self.categories: list[dict[str, Any]] = []
        self.get_categories = AsyncMock(side_effect=self._get_categories)

    async def _get_events(
        self,
        frame_id: str,
        date_min: str,
        date_max: str,
        *,
        timezone: str | None = None,
        include: list[str] | None = None,
    ) -> list[CalendarEvent]:
        assert frame_id == FRAME_ID
        return [CalendarEvent.from_resource(r) for r in self.events]

    async def _get_categories(self, frame_id: str) -> list[Category]:
        assert frame_id == FRAME_ID
        return [Category.from_resource(r) for r in self.categories]

    def _raw_list(self, list_id: str) -> dict[str, Any]:
        data = self.lists[list_id]
        return {
            "data": {"id": list_id, "type": "list", "attributes": {"label": data["label"]}},
            "included": [
                {
                    "id": iid,
                    "type": "list_item",
                    "attributes": {
                        "label": lbl,
                        "status": status,
                        # Later items were added later
                        "created_at": f"2026-11-{1 + n % 28:02d}T{n // 28 % 24:02d}:00:00Z"
                        if len(i) < 4
                        else i[3],
                    },
                }
                for n, i in enumerate(data["items"])
                for iid, lbl, status in [i[:3]]
            ],
            "meta": {"sections": []},
        }

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        assert method == "GET"
        prefix = f"/api/frames/{FRAME_ID}/lists"
        assert path.startswith(prefix), path
        rest = path[len(prefix) :]
        if not rest:
            return {
                "data": [
                    {"id": lid, "type": "list", "attributes": {"label": d["label"]}}
                    for lid, d in self.lists.items()
                ]
            }
        return self._raw_list(rest.lstrip("/"))

    async def _get_frames(self) -> list[Frame]:
        return self.frames

    async def _get_lists(self, frame_id: str) -> list[SkylightList]:
        assert frame_id == FRAME_ID
        return [make_list(lid, data["label"], []) for lid, data in self.lists.items()]

    async def _get_list(self, frame_id: str, list_id: str) -> SkylightList:
        data = self.lists[list_id]
        return make_list(list_id, data["label"], [tuple(i) for i in data["items"]])

    async def _create(self, frame_id: str, list_id: str, label: str) -> ListItem:
        self.next_id += 1
        item = [str(self.next_id), label, "pending"]
        self.lists[list_id]["items"].append(item)
        return ListItem.from_resource(
            {
                "id": item[0],
                "type": "list_item",
                "attributes": {"label": label, "status": "pending"},
            }
        )

    async def _update(self, frame_id: str, list_id: str, item_id: str, **fields: str) -> ListItem:
        for item in self.lists[list_id]["items"]:
            if item[0] == item_id:
                item[1] = fields.get("label", item[1])
                item[2] = fields.get("status", item[2])
                return ListItem.from_resource(
                    {
                        "id": item_id,
                        "type": "list_item",
                        "attributes": {"label": item[1], "status": item[2]},
                    }
                )
        raise AssertionError(f"unknown item {item_id}")

    async def _delete_one(self, frame_id: str, list_id: str, item_id: str) -> None:
        await self._delete_many(frame_id, list_id, [item_id])

    async def _delete_many(self, frame_id: str, list_id: str, item_ids: list[str]) -> None:
        self.lists[list_id]["items"] = [
            i for i in self.lists[list_id]["items"] if i[0] not in item_ids
        ]


@pytest.fixture
def fake_skylight() -> Generator[FakeSkylight]:
    """Patch pyskylight.Skylight everywhere the integration uses it."""
    fake = FakeSkylight()
    with (
        patch("custom_components.skylight_calendar.Skylight", return_value=fake),
        patch("custom_components.skylight_calendar.config_flow.Skylight", return_value=fake),
    ):
        yield fake


@pytest.fixture
def entry_data() -> dict[str, str]:
    """Config entry data."""
    return copy.deepcopy({"email": "user@example.com", "password": "secret", "frame_id": FRAME_ID})
