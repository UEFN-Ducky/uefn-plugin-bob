"""Bob projects: one record each in ``api.data`` (shared with the team when the person turned that on),
and a folder on this PC where Bob builds.

Record ``project.<id>``: {id, name, script, item, settings, versions: [{id, at, note, script}], picture, updated}.
Folder ``<local_dir>/projects/<id>/``: ``main.pipe``, the files the script loads, and ``out/``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

SCRIPT = "main.pipe"
MODEL = "out/model.glb"
PICTURE = "out/render.png"


def register(api: Any) -> None:
    """Keeps ``api`` and registers the project actions."""


def listing() -> list[dict[str, Any]]:
    """{id, name, item, picture, updated, versions} of every project, the last changed first."""
    raise NotImplementedError


def get(project: str) -> dict[str, Any]:
    """The whole record, by id or by name."""
    raise NotImplementedError


def save_script(project: str, script: str, note: str = "") -> dict[str, Any]:
    """Stores a new version (creating the project when it is new) and writes ``main.pipe``."""
    raise NotImplementedError


def folder(project: str) -> Path:
    """The project's folder on this PC, with ``main.pipe`` as the record has it."""
    raise NotImplementedError
