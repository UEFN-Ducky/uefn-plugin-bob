"""What agents and the tab do with Bob: ``spec``, ``build``, ``batch``, ``render``, ``inspect``, ``status``."""

from __future__ import annotations

from typing import Any


def register(api: Any) -> None:
    """Registers the actions. Each is the tool ``bob_<name>`` and the panel call ``<name>``."""
