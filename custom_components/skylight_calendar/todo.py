"""To-do list platform for Skylight Calendar: one entity per Skylight list."""

from __future__ import annotations

import dataclasses
from collections.abc import Awaitable
from typing import TypeVar

import aiohttp
from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util
from pyskylight import ListItemStatus, SkylightError

from .const import CONF_COMPLETED_LIMIT, DEFAULT_COMPLETED_LIMIT, DEVICE_NAME, DOMAIN
from .coordinator import ListData, ListItemData, SkylightConfigEntry, SkylightCoordinator

PARALLEL_UPDATES = 0

T = TypeVar("T")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SkylightConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create a to-do entity for every Skylight list, including lists added later."""
    coordinator = entry.runtime_data.lists
    known: set[str] = set()

    @callback
    def _add_new_lists() -> None:
        new = [list_id for list_id in coordinator.data if list_id not in known]
        if new:
            known.update(new)
            async_add_entities(SkylightTodoListEntity(coordinator, list_id) for list_id in new)

    _add_new_lists()
    entry.async_on_unload(coordinator.async_add_listener(_add_new_lists))


class SkylightTodoListEntity(CoordinatorEntity[SkylightCoordinator], TodoListEntity):
    """A Skylight grocery or to-do list."""

    _attr_has_entity_name = True
    _attr_supported_features = (
        TodoListEntityFeature.CREATE_TODO_ITEM
        | TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.DELETE_TODO_ITEM
    )

    def __init__(self, coordinator: SkylightCoordinator, list_id: str) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self._list_id = list_id
        frame_id = coordinator.frame_id
        self._attr_unique_id = f"{frame_id}_{list_id}"
        self._attr_name = coordinator.data[list_id].label or f"List {list_id}"
        self._items_source: ListData | None = None
        self._items: list[TodoItem] | None = None
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, frame_id)},
            name=DEVICE_NAME,
            manufacturer="Skylight",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def available(self) -> bool:
        """The list is unavailable if it was deleted in Skylight."""
        return super().available and self._list_id in self.coordinator.data

    @property
    def _completed_limit(self) -> int:
        return int(
            self.coordinator.config_entry.options.get(CONF_COMPLETED_LIMIT, DEFAULT_COMPLETED_LIMIT)
        )

    def _build_items(self) -> list[TodoItem] | None:
        skylight_list = self.coordinator.data.get(self._list_id)
        if skylight_list is None:
            return None
        pending = [i for i in skylight_list.items if not i.completed]
        done = [i for i in skylight_list.items if i.completed]
        # Most recently added checked-off items first, up to the limit
        done.sort(key=lambda i: i.created_at, reverse=True)
        done = done[: self._completed_limit]
        return [
            TodoItem(uid=i.id, summary=i.label, status=TodoItemStatus.NEEDS_ACTION) for i in pending
        ] + [TodoItem(uid=i.id, summary=i.label, status=TodoItemStatus.COMPLETED) for i in done]

    @property
    def todo_items(self) -> list[TodoItem] | None:
        """The list's items, built once per data change."""
        data = self.coordinator.data.get(self._list_id)
        if self._items_source is not data:
            self._items_source = data
            self._items = self._build_items()
        return self._items

    @callback
    def _handle_coordinator_update(self) -> None:
        """Keep the entity name in sync with renames made in Skylight."""
        skylight_list = self.coordinator.data.get(self._list_id)
        if skylight_list is not None and skylight_list.label:
            self._attr_name = skylight_list.label
        super()._handle_coordinator_update()

    async def _write(self, action: Awaitable[T], what: str) -> T:
        """Send a change to Skylight; on failure re-sync the list and report it."""
        try:
            return await action
        except (SkylightError, aiohttp.ClientError, TimeoutError) as err:
            self.coordinator.async_schedule_list_refresh(self._list_id)
            raise HomeAssistantError(f"Could not {what} on Skylight: {err}") from err

    def _done(self) -> None:
        """After a successful change: confirm it against Skylight in the background."""
        self.coordinator.async_schedule_list_refresh(self._list_id)

    async def async_create_todo_item(self, item: TodoItem) -> None:
        """Add an item to the list."""
        client, frame_id = self.coordinator.client, self.coordinator.frame_id
        label = (item.summary or "").strip()
        if not label:
            raise HomeAssistantError("An item needs a name")
        completed = item.status == TodoItemStatus.COMPLETED

        created = await self._write(
            client.create_list_item(frame_id, self._list_id, label), "add the item"
        )
        if completed:
            await self._write(
                client.update_list_item(
                    frame_id, self._list_id, created.id, status=ListItemStatus.COMPLETED
                ),
                "check off the new item",
            )
        new = ListItemData(
            id=str(created.id),
            label=created.label or label,
            completed=completed,
            created_at=dt_util.utcnow().isoformat(),
        )
        self.coordinator.async_update_list_locally(self._list_id, lambda items: (*items, new))
        self._done()

    async def async_update_todo_item(self, item: TodoItem) -> None:
        """Rename an item and/or check it off or back on."""
        if item.uid is None:
            raise HomeAssistantError("Item has no id")
        fields: dict[str, str] = {}
        if item.summary is not None:
            fields["label"] = item.summary
        if item.status is not None:
            fields["status"] = (
                ListItemStatus.COMPLETED
                if item.status == TodoItemStatus.COMPLETED
                else ListItemStatus.PENDING
            )
        if not fields:
            return
        await self._write(
            self.coordinator.client.update_list_item(
                self.coordinator.frame_id, self._list_id, item.uid, **fields
            ),
            "update the item",
        )

        def _apply(items: tuple[ListItemData, ...]) -> list[ListItemData]:
            return [
                dataclasses.replace(
                    i,
                    label=fields.get("label", i.label),
                    completed=(
                        fields["status"] == ListItemStatus.COMPLETED
                        if "status" in fields
                        else i.completed
                    ),
                )
                if i.id == item.uid
                else i
                for i in items
            ]

        self.coordinator.async_update_list_locally(self._list_id, _apply)
        self._done()

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        """Delete items (one request, also for "Clear completed")."""
        client, frame_id = self.coordinator.client, self.coordinator.frame_id
        if len(uids) == 1:
            action = client.delete_list_item(frame_id, self._list_id, uids[0])
        else:
            action = client.delete_list_items(frame_id, self._list_id, uids)
        await self._write(action, "delete the items")
        gone = set(uids)
        self.coordinator.async_update_list_locally(
            self._list_id, lambda items: [i for i in items if i.id not in gone]
        )
        self._done()
