"""The Skylight Calendar integration."""

from __future__ import annotations

from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pyskylight import PasswordAuth, Skylight

from .const import CONF_FRAME_ID, CONF_SYNC_CALENDAR, DEFAULT_SYNC_CALENDAR, DOMAIN, LOGGER
from .coordinator import (
    SkylightCalendarCoordinator,
    SkylightConfigEntry,
    SkylightCoordinator,
    SkylightData,
)


def _sync_calendar(entry: SkylightConfigEntry) -> bool:
    return bool(entry.options.get(CONF_SYNC_CALENDAR, DEFAULT_SYNC_CALENDAR))


def _platforms(entry: SkylightConfigEntry) -> list[Platform]:
    if _sync_calendar(entry):
        return [Platform.CALENDAR, Platform.TODO]
    return [Platform.TODO]


def _remove_calendar_entities(hass: HomeAssistant, entry: SkylightConfigEntry) -> None:
    """Delete this entry's calendar entities and every setting kept for them.

    Removing an entity normally leaves a record in the registry's deleted
    entities, from which Home Assistant restores its name, color, hidden state
    and so on if the entity is created again. Those records are purged too, so
    turning calendar sync back on starts clean.
    """
    registry = er.async_get(hass)
    for reg_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
        if reg_entry.domain == Platform.CALENDAR:
            LOGGER.debug("Calendar sync is off; removing %s", reg_entry.entity_id)
            registry.async_remove(reg_entry.entity_id)

    deleted = getattr(registry, "deleted_entities", None)
    if not isinstance(deleted, dict):
        return  # Registry internals changed; the entities themselves are already removed
    purged = False
    for key, record in list(deleted.items()):
        if (
            isinstance(key, tuple)
            and len(key) == 3
            and key[0] == Platform.CALENDAR
            and key[1] == DOMAIN
            and getattr(record, "config_entry_id", None) == entry.entry_id
        ):
            del deleted[key]
            purged = True
    if purged:
        registry.async_schedule_save()


async def async_setup_entry(hass: HomeAssistant, entry: SkylightConfigEntry) -> bool:
    """Set up Skylight Calendar from a config entry."""
    session = async_get_clientsession(hass)
    client = Skylight(
        PasswordAuth(entry.data[CONF_EMAIL], entry.data[CONF_PASSWORD], session=session),
        session=session,
    )

    frame_id = entry.data[CONF_FRAME_ID]
    lists = SkylightCoordinator(hass, entry, client, frame_id)
    await lists.async_config_entry_first_refresh()

    calendar: SkylightCalendarCoordinator | None = None
    if _sync_calendar(entry):
        calendar = SkylightCalendarCoordinator(hass, entry, client, frame_id)
        await calendar.async_config_entry_first_refresh()
    else:
        _remove_calendar_entities(hass, entry)

    entry.runtime_data = SkylightData(lists=lists, calendar=calendar)
    # Changing options (e.g. turning calendar sync on or off) reloads the entry
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))

    await hass.config_entries.async_forward_entry_setups(entry, _platforms(entry))
    return True


async def _async_options_updated(hass: HomeAssistant, entry: SkylightConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: SkylightConfigEntry) -> bool:
    """Unload a config entry (only the platforms that were set up)."""
    platforms = [Platform.TODO]
    if entry.runtime_data.calendar is not None:
        platforms.insert(0, Platform.CALENDAR)
    return await hass.config_entries.async_unload_platforms(entry, platforms)
