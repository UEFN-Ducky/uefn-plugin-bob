"""The list in the Bob tab: who builds right now, and the model files of the projects.

Tools run in another process than the page, so "it builds" and "stop it" are small files in the
chat's feed folder. Actions take only what this module listed itself: a path from the page is looked
up in a fresh list, never used as given.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from . import live_view

DAY_S = 24 * 3600.0
BUSY_S = 1800.0  # longer than any build or render may take: its process was killed
KINDS = {".glb", ".gltf", ".stl", ".obj", ".3mf", ".step", ".usdz", ".blend"}
MAX_FILES = 200
_POLL_S = 0.3

_META: dict[str, tuple[float, dict[str, str]]] = {}
_META_S = 20.0  # the live view asks about every agent more than once a second


def chat_meta(chat: str) -> dict[str, str]:
    """A chat's title, the group it sits in and, for a group, its lead."""
    at, row = _META.get(chat, (0.0, {}))
    if row and time.monotonic() - at < _META_S:
        return row
    row = {"title": "", "group": "", "lead": "", "is_group": ""}
    try:
        from backend.plugin_api import load_conversation_meta

        meta = load_conversation_meta(chat)
        row = {
            "title": str(getattr(meta, "title", "") or ""), "group": str(getattr(meta, "parent_conv_id", "") or ""),
            "lead": str(getattr(meta, "leader_conv_id", "") or ""), "is_group": "1" if getattr(meta, "is_group", False) else "",
        }
    except Exception:  # an app without it: no names and no teams
        pass
    _META[chat] = (time.monotonic(), row)
    return row


def chat_title(chat: str) -> str:
    return chat_meta(chat)["title"]


# ---------------------------------------------------------------------- at work, and Stop


class _Work:
    """The builds this process has going: feed folder -> an event per build, set when it is over."""

    lock = threading.Lock()
    going: dict[Path, list[threading.Event]] = {}


def _busy_file(base: Path) -> Path:
    return base / f"busy-{os.getpid()}"


def _stamp(path: Path) -> int:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0


def begin(base: Path, cancel: threading.Event | None = None) -> None:
    """A build starts. ``cancel`` is set when the person presses Stop, whichever process shows the tab."""
    over = threading.Event()
    before = _stamp(base / "stop")
    with _Work.lock:
        _Work.going.setdefault(base, []).append(over)
        base.mkdir(parents=True, exist_ok=True)
        _busy_file(base).write_text("", encoding="utf-8")
    if cancel is not None:
        threading.Thread(target=_wait_for_stop, args=(base / "stop", before, cancel, over), daemon=True, name="bob-stop").start()


def _wait_for_stop(path: Path, before: int, cancel: threading.Event, over: threading.Event) -> None:
    while not over.wait(_POLL_S):
        if _stamp(path) != before:
            cancel.set()
            return


def end(base: Path) -> None:
    """The oldest build that ``begin`` started is over."""
    with _Work.lock:
        going = _Work.going.get(base) or []
        if going:
            going.pop(0).set()
        if not going:
            _Work.going.pop(base, None)
            _busy_file(base).unlink(missing_ok=True)


def end_all() -> None:
    with _Work.lock:
        for base, going in _Work.going.items():
            for over in going:
                over.set()
            try:
                _busy_file(base).unlink(missing_ok=True)
            except OSError:
                pass
        _Work.going.clear()


def is_busy(base: Path, now: float | None = None) -> bool:
    now = time.time() if now is None else now
    try:
        return any(now - f.stat().st_mtime < BUSY_S for f in base.glob("busy-*"))
    except OSError:  # it ended this instant
        return False


def stop_run(root: Path, chat: str) -> dict[str, Any]:
    """Tells the process that builds for ``chat`` to end that build."""
    base = live_view.feed_base(root, chat)
    if not is_busy(base):
        return {"ok": False, "error": "That build has already ended"}
    (base / "stop").write_text(str(time.time_ns()), encoding="utf-8")
    return {"ok": True}


# ---------------------------------------------------------------------- the lists


def runs(root: Path, now: float | None = None) -> list[dict[str, Any]]:
    """The newest build of each chat, newest first."""
    now = time.time() if now is None else now
    out: list[dict[str, Any]] = []
    for chat, base in live_view.feeds_in(root, now, DAY_S).items():
        found = live_view.newest_run(base)
        try:
            if not found:
                continue
            head = live_view.brief(found[0])
            head = {**head, "parts": sum(live_view.brief(r[0])["parts"] for r in live_view.side_by_side(base))}
        except (OSError, ValueError):  # being replaced this instant: the next look has it
            continue
        number = found[0].stem.rpartition("-")[2]
        out.append({
            "chat": chat, "title": (chat_title(chat) or "A chat") if chat else "Bob",
            "script": head["script"], "at": int(found[1] * 1000), "parts": head["parts"],
            "running": is_busy(base, now) or (not head["done"] and now - found[1] < live_view.QUIET_S),
            "pid": int(number) if number.isdigit() else 0,
        })
    return sorted(out, key=lambda r: r["at"], reverse=True)


def files(projects: Path) -> list[dict[str, Any]]:
    """The models in the projects' ``out`` folders, newest first."""
    out: list[dict[str, Any]] = []
    for folder in projects.glob("*/out"):
        try:
            for row in os.scandir(folder):
                kind = os.path.splitext(row.name)[1].lower()
                if kind in KINDS and row.is_file():
                    st = row.stat()
                    out.append({"path": row.path, "name": row.name, "kind": kind[1:], "size": st.st_size,
                                "at": int(st.st_mtime * 1000), "project": folder.parent.name})
        except OSError:
            continue
    return sorted(out, key=lambda r: r["at"], reverse=True)[:MAX_FILES]


def show_file(projects: Path, path: str) -> dict[str, Any]:
    """Opens the folder of a listed file, with the file picked."""
    want = os.path.normcase(str(path or ""))
    found = next((r["path"] for r in files(projects) if os.path.normcase(r["path"]) == want), None)
    if found is None:
        return {"ok": False, "error": "That file is gone"}
    if sys.platform == "win32":
        subprocess.Popen(f'explorer /select,"{found}"')  # noqa: S602,S603 - explorer needs this exact quoting
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", found])
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(found)])
    return {"ok": True}
