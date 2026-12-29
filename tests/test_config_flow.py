"""Tests for the Skylight Calendar config flow."""

from __future__ import annotations

from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pyskylight import AuthenticationError, Frame, SkylightError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.skylight_calendar.const import DOMAIN

from .conftest import FRAME_ID, FakeSkylight

CREDS = {"email": "user@example.com", "password": "secret"}


async def test_single_frame_creates_entry(hass: HomeAssistant, fake_skylight: FakeSkylight) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], CREDS)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Home"
    assert result["data"] == {**CREDS, "frame_id": FRAME_ID}
    assert result["options"] == {"sync_calendar": True}  # default
    assert result["result"].unique_id == FRAME_ID


async def test_calendar_sync_can_be_turned_off_during_setup(
    hass: HomeAssistant, fake_skylight: FakeSkylight
) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**CREDS, "sync_calendar": False}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {**CREDS, "frame_id": FRAME_ID}  # option is not stored in data
    assert result["options"] == {"sync_calendar": False}


async def test_multiple_frames_asks_which(hass: HomeAssistant, fake_skylight: FakeSkylight) -> None:
    fake_skylight.frames.append(
        Frame.from_resource({"id": "999", "type": "frame", "attributes": {"name": "cabin"}})
    )
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], CREDS)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "frame"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"frame_id": "999"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "cabin"
    assert result["data"]["frame_id"] == "999"


async def test_errors_then_recover(hass: HomeAssistant, fake_skylight: FakeSkylight) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    for exc, key in (
        (AuthenticationError("bad"), "invalid_auth"),
        (SkylightError("down"), "cannot_connect"),
        (RuntimeError("boom"), "unknown"),
    ):
        fake_skylight.get_frames.side_effect = exc
        result = await hass.config_entries.flow.async_configure(result["flow_id"], CREDS)
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"base": key}

    fake_skylight.get_frames.side_effect = None
    fake_skylight.get_frames.return_value = []
    result = await hass.config_entries.flow.async_configure(result["flow_id"], CREDS)
    assert result["errors"] == {"base": "no_frames"}

    fake_skylight.get_frames.return_value = fake_skylight.frames
    result = await hass.config_entries.flow.async_configure(result["flow_id"], CREDS)
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_duplicate_aborts(
    hass: HomeAssistant, fake_skylight: FakeSkylight, entry_data
) -> None:
    MockConfigEntry(domain=DOMAIN, unique_id=FRAME_ID, data=entry_data).add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], CREDS)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reauth(hass: HomeAssistant, fake_skylight: FakeSkylight, entry_data) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=FRAME_ID, data=entry_data, title="x")
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"

    fake_skylight.get_frames.side_effect = AuthenticationError("bad")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"password": "wrong"}
    )
    assert result["errors"] == {"base": "invalid_auth"}

    fake_skylight.get_frames.side_effect = fake_skylight._get_frames
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"password": "new"})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data["password"] == "new"
