"""Checks on the integration's manifest."""

import json
import re
from pathlib import Path

MANIFEST = Path(__file__).resolve().parents[1] / "custom_components/skylight_calendar/manifest.json"

#: Calendar versioning: YYYY.MM.X with a two-digit month, X counting up from 1 each month
VERSION_RE = re.compile(r"^\d{4}\.(0[1-9]|1[0-2])\.[1-9]\d*$")


def test_version_is_calendar_versioned() -> None:
    version = json.loads(MANIFEST.read_text())["version"]
    assert VERSION_RE.match(version), (
        f"manifest version {version!r} must be YYYY.MM.X, e.g. 2026.12.1 or 2027.01.2"
    )
