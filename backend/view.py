"""The 3D view's side of the plugin: its panel calls, who builds together, and the "Watch in 3D" button."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def register(api: Any) -> None:
    """Registers the ``live_*`` and ``studio*`` panel calls and the tool ``bob_live_view``."""


def calling_chat() -> str:
    """The chat whose agent called the tool, or ""."""
    return ""


def feed_base(chat: str) -> Path:
    """Where the builds of ``chat`` go for the view (``glb_feed.Run``'s ``base``)."""
    raise NotImplementedError


def announce(phase: str, *, chat: str, summary: str = "", parts: list[str] | None = None) -> None:
    """Tells the window that ``chat`` builds: ``start``, ``done``, ``error`` or ``look``. Never raises."""


def unload() -> None:
    """Stops timers and forgets what was read."""
