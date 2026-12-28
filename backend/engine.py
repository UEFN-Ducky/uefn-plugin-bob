"""Bob's program: downloaded once, checked by SHA-256, and run with limits.

``engine.json`` names the version and, per platform, file, URL, size and SHA-256. Nothing else is
ever started. A script never gets more than its project folder, its time and its memory.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BUILD_S = 60
RENDER_S = 900
MEMORY_MB = 4096


@dataclass
class Result:
    code: int
    out: str
    err: str
    seconds: float
    stopped: str = ""  # "time", "memory" or "cancel" when Bob did not end by itself


def status() -> dict[str, Any]:
    """{ready, version, supported, detail}. Cheap: never downloads, never starts Bob."""
    return {"ready": False, "version": "", "supported": False, "detail": "Bob isn't set up yet"}


def ensure(progress: Callable[[str, float | None], None] | None = None, cancel: threading.Event | None = None) -> Path:
    """The checked program, downloaded first when it is missing."""
    raise RuntimeError("Bob isn't set up yet")


def run(args: list[str], cwd: Path, *, stdin: str = "", timeout_s: float = BUILD_S, memory_mb: int = MEMORY_MB,
        cancel: threading.Event | None = None) -> Result:
    """Runs Bob in ``cwd``, which is also the only folder its script may read (``--root``)."""
    raise RuntimeError("Bob isn't set up yet")


def unload() -> None:
    """Ends every run that is still going."""
