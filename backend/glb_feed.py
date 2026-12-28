"""Bob's GLB as the live scene of the 3D view.

The view reads ``<base>/runs/<ms>-<n>.json`` (+ ``.log``) and ``<base>/blobs/<hash>.bin``, the format
that headless Blender runs write too. Bob's GLB is Y up; the feed is Z up, in metres, with matrices
column by column.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any


class Run:
    """One agent's build in the view. Only meshes and pictures that are new are written."""

    def __init__(self, base: Path, *, script: str, agent: str = "") -> None:
        self.base, self.script, self.agent = base, script, agent

    def update(self, glb: bytes) -> dict[str, Any]:
        """Shows this model now. Returns {parts: [names], changed: [names], gone: [names]}."""
        raise NotImplementedError

    def finish(self) -> None:
        """The agent is done; the model stays in the view."""
        raise NotImplementedError
