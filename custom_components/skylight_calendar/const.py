"""Constants for the Skylight Calendar integration."""

from datetime import timedelta
from logging import Logger, getLogger

DOMAIN = "skylight_calendar"
LOGGER: Logger = getLogger(__package__)

CONF_FRAME_ID = "frame_id"

#: Option: create calendar entities from the Skylight calendar (lists are always synced)
CONF_SYNC_CALENDAR = "sync_calendar"
DEFAULT_SYNC_CALENDAR = True

#: Default name of the device that groups the entities; entity names are prefixed with it
#: ("Skylight Grocery List", "Skylight Alex"). Users can rename it.
DEVICE_NAME = "Skylight"

#: How often to poll Skylight for list changes made elsewhere (app, frame display).
SCAN_INTERVAL = timedelta(seconds=60)

#: How often to refresh upcoming calendar events (drives the calendar entity's state).
CALENDAR_SCAN_INTERVAL = timedelta(minutes=5)

#: How far ahead the calendar coordinator looks for the current/next event.
CALENDAR_LOOKAHEAD = timedelta(days=31)

#: How long one calendar range query is shared between the per-category calendar entities.
RANGE_CACHE_SECONDS = 60
