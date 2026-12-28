"""Bob for UEFN Ducky: agents model in 3D with short scripts, and the person watches them build."""

from __future__ import annotations

from typing import Any

from . import engine, export, projects, tools, view


def register(api: Any) -> None:
    for part in (projects, view, tools, export):
        part.register(api)


def unload() -> None:
    tools.unload()
    view.unload()
    engine.unload()
