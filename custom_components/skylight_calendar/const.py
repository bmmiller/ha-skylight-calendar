"""Constants for the Skylight Calendar integration."""

from datetime import timedelta
from logging import Logger, getLogger

DOMAIN = "skylight_calendar"
LOGGER: Logger = getLogger(__package__)

CONF_FRAME_ID = "frame_id"

#: How often to poll Skylight for list changes made elsewhere (app, frame display).
SCAN_INTERVAL = timedelta(seconds=60)
