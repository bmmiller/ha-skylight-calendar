"""Checks on the integration's manifest."""

import json
import re
from pathlib import Path

MANIFEST = Path(__file__).resolve().parents[1] / "custom_components/skylight_calendar/manifest.json"

#: Calendar versioning: YYYY.M.X with no zero padding (1-12), X counting up from 1 each month
VERSION_RE = re.compile(r"^\d{4}\.([1-9]|1[0-2])\.[1-9]\d*$")


def test_version_is_calendar_versioned() -> None:
    version = json.loads(MANIFEST.read_text())["version"]
    assert VERSION_RE.match(version), (
        f"manifest version {version!r} must be YYYY.M.X, e.g. 2026.12.1 or 2027.1.2"
    )


def test_version_pattern() -> None:
    for good in ("2026.12.1", "2027.1.1", "2027.9.12", "2027.10.1"):
        assert VERSION_RE.match(good), good
    for bad in (
        "2027.01.1",
        "2026.12.0",
        "2026.13.1",
        "2026.0.1",
        "0.6.0",
        "2026.12",
        "v2026.12.1",
    ):
        assert not VERSION_RE.match(bad), bad
