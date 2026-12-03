"""To-do list platform for Skylight Calendar: one entity per Skylight list."""

from __future__ import annotations

from collections.abc import Awaitable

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
from pyskylight import ListItemStatus, SkylightError

from .const import DOMAIN
from .coordinator import SkylightConfigEntry, SkylightCoordinator

PARALLEL_UPDATES = 0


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
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, frame_id)},
            name=coordinator.config_entry.title,
            manufacturer="Skylight",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def available(self) -> bool:
        """The list is unavailable if it was deleted in Skylight."""
        return super().available and self._list_id in self.coordinator.data

    @property
    def todo_items(self) -> list[TodoItem] | None:
        """Return the items on the list."""
        skylight_list = self.coordinator.data.get(self._list_id)
        if skylight_list is None:
            return None
        return [
            TodoItem(
                uid=item.id,
                summary=item.label or "",
                status=TodoItemStatus.COMPLETED if item.completed else TodoItemStatus.NEEDS_ACTION,
            )
            for item in skylight_list.items
        ]

    @callback
    def _handle_coordinator_update(self) -> None:
        """Keep the entity name in sync with renames made in Skylight."""
        skylight_list = self.coordinator.data.get(self._list_id)
        if skylight_list is not None and skylight_list.label:
            self._attr_name = skylight_list.label
        super()._handle_coordinator_update()

    async def _call(self, action: Awaitable[object], what: str) -> None:
        """Run a Skylight call, then refresh so every list reflects the change."""
        try:
            await action
        except (SkylightError, aiohttp.ClientError, TimeoutError) as err:
            raise HomeAssistantError(f"Could not {what} on Skylight: {err}") from err
        finally:
            await self.coordinator.async_refresh()

    async def async_create_todo_item(self, item: TodoItem) -> None:
        """Add an item to the list."""
        client, frame_id = self.coordinator.client, self.coordinator.frame_id
        label = (item.summary or "").strip()
        if not label:
            raise HomeAssistantError("An item needs a name")

        async def _create() -> None:
            created = await client.create_list_item(frame_id, self._list_id, label)
            if item.status == TodoItemStatus.COMPLETED:
                await client.update_list_item(
                    frame_id, self._list_id, created.id, status=ListItemStatus.COMPLETED
                )

        await self._call(_create(), "add the item")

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
        await self._call(
            self.coordinator.client.update_list_item(
                self.coordinator.frame_id, self._list_id, item.uid, **fields
            ),
            "update the item",
        )

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        """Delete items (one request, also for "Clear completed")."""
        client, frame_id = self.coordinator.client, self.coordinator.frame_id
        if len(uids) == 1:
            action = client.delete_list_item(frame_id, self._list_id, uids[0])
        else:
            action = client.delete_list_items(frame_id, self._list_id, uids)
        await self._call(action, "delete the items")
