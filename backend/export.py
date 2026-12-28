"""Models out of Bob: files for other programs, into UEFN, and to and from Blender."""

from __future__ import annotations

from typing import Any

FORMATS = ("glb", "stl", "obj", "3mf", "step", "usdz")


def register(api: Any) -> None:
    """Registers ``export``, ``to_uefn``, ``to_blender`` and ``from_blender``."""
