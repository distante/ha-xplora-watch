"""Guard the shipped ``manifest.json``.

hassfest rejects a custom integration whose ``requirements`` list a package Home Assistant itself
already depends on (e.g. ``aiohttp``, ``requests``): HA owns those pins, and a second pin in the
manifest can only conflict with them.
"""

from __future__ import annotations

import importlib.metadata
import json
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

import custom_components.xplora_watch as integration

MANIFEST = Path(integration.__file__).parent / "manifest.json"


def _names(requirements: list[str]) -> set[str]:
    return {canonicalize_name(Requirement(r).name) for r in requirements}


def test_manifest_requirements_exclude_home_assistant_core_dependencies() -> None:
    """No manifest requirement may duplicate a dependency of Home Assistant itself."""
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    core = _names(importlib.metadata.requires("homeassistant") or [])

    assert core, "could not read Home Assistant's own dependencies"
    assert _names(manifest["requirements"]) & core == set()
