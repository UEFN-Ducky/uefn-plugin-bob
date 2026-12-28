"""The 3D view's side of the plugin: its panel calls, who builds together, and the "Watch in 3D" button."""

from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path
from typing import Any

from . import crew, engine, history, live_view, projects, studio

log = logging.getLogger("uefn.plugin.bob")
PLUGIN_ID = "bob"
_TIDY_S = 3600.0
_HINT = (
    "Every bob_build shows up in the view by itself. Big models: give each agent its own part and the same item, "
    "Bob or Blender: all of them land in one 3D view."
)


class _State:
    root: Path | None = None  # the feeds of all chats
    projects = Path()
    tidied = 0.0


def register(api: Any) -> None:
    """Registers the ``live_*`` and ``studio*`` panel calls and the tool ``bob_live_view``."""
    _State.root = Path(api.local_dir("live"))
    _State.projects = Path(api.local_dir("projects"))
    api.register_panel_rpc("live_view", _live_view)
    api.register_panel_rpc("live_shapes", _live_shapes)
    api.register_panel_rpc("live_piece", _live_piece)
    api.register_panel_rpc("live_history", _live_history)
    api.register_panel_rpc("live_look", _live_look)
    api.register_panel_rpc("live_runs", _live_runs)
    api.register_panel_rpc("live_team", _live_team)
    api.register_panel_rpc("live_source", _live_source)
    api.register_panel_rpc("studio", _studio)
    api.register_panel_rpc("studio_stop", _studio_stop)
    api.register_panel_rpc("studio_show_file", _studio_show_file)
    api.tool(name="bob_live_view", intent=r"\b(bob|watch|live view)\b")(bob_live_view)


def _root() -> Path:
    if _State.root is None:
        raise RuntimeError("The Bob plugin is not loaded")
    return _State.root


def calling_chat() -> str:
    """The chat whose agent called the tool, or ""."""
    try:
        from backend.plugin_api import _resolve_ask_user_conv_id

        return _resolve_ask_user_conv_id() or ""
    except Exception:
        return ""


def feed_base(chat: str) -> Path:
    """Where the builds of ``chat`` go for the view (``glb_feed.Run``'s ``base``)."""
    return live_view.feed_base(_root(), chat)


def set_item(chat: str, item: str) -> str:
    """Remembers what ``chat`` builds: agents with one item share one scene. Empty keeps the last one."""
    return crew.set_item(str(_root()), chat, item)


def announce(phase: str, *, chat: str, summary: str = "", parts: list[str] | None = None, item: str = "",
             cancel: threading.Event | None = None, live: bool = True, show: bool = False) -> None:
    """Tells the window that ``chat`` builds: ``start``, ``done``, ``error`` or ``look``. Never raises.
    Each ``start`` needs its ``done`` or ``error``. ``item``: what is built, for the team's one scene.
    ``cancel`` (with ``start``): set when the person presses Stop, for ``engine.run``.
    ``live``: a build goes on. ``show``: the person asked for the button again after closing it."""
    try:
        folder = str(_root())
        if item:
            crew.set_item(folder, chat, item)
        if phase == "start":
            studio.begin(feed_base(chat), cancel)
        elif phase in ("done", "error"):
            studio.end(feed_base(chat))
        if phase == "done":
            _file_under_item(folder, chat, item)
        from backend.plugin_api import push_ui_event

        push_ui_event({
            "type": "bob_activity",
            "plugin_id": PLUGIN_ID,
            "conv_id": chat,
            "name": studio.chat_title(chat) if chat else "",
            "item": crew.item_of(folder, chat),
            "lead": crew.lead_of(chat),
            "watchers": crew.watchers(folder, chat)[1:],
            "parts": parts or [],
            "live": live,
            "show": show,
            "phase": phase,
            "source": "headless",
            "summary": summary,
            "at": int(time.time() * 1000),
        })
    except Exception:  # the view is a bonus; it never fails a tool
        log.debug("bob activity push failed", exc_info=True)


def _file_under_item(folder: str, chat: str, item: str) -> None:
    """The project just built is part of its item: the scene shows a chat's projects of one item together,
    and the last one alone when it has none. A run is named after its project (``tools._show``)."""
    base = feed_base(chat)
    run = live_view.newest_run(base)
    if run is None:
        return
    name = live_view.brief(run[0])["script"]
    if not item:
        try:
            item = str(projects.get(name)["item"] or "")
        except Exception:  # deleted meanwhile, or two of that name
            item = ""
        if item:
            crew.set_item(folder, chat, item)
    live_view.set_label(base, name, item or crew.item_of(folder, chat) or name)


def unload() -> None:
    """Stops timers and forgets what was read."""
    studio.end_all()
    live_view._Seen.forget(now=True)
    crew.forget()


# ---------------------------------------------------------------------- the panel's calls


def _name(chat: str) -> str:
    return crew.item_of(str(_root()), chat) or (studio.chat_title(chat) if chat else "")


def _live_view(known: list[str] | None = None, since: str = "", source: str = "headless", chat: str = "", lean: bool = False) -> dict[str, Any]:
    feeds = crew.feeds(str(_root()), chat)
    if not feeds:
        return {"ok": False, "error": "This chat has not built anything lately"}
    return {**live_view.together(feeds, known, since, lean), "name": _name(chat)}


def _live_shapes(keys: list[str] | None = None, chat: str = "") -> dict[str, Any]:
    return live_view.shapes(crew.feeds(str(_root()), chat), keys or [])


def _live_piece(key: str, at: int = 0, source: str = "headless", chat: str = "") -> dict[str, Any]:
    return live_view.piece([f["base"] / "blobs" for f in crew.feeds(str(_root()), chat)], key, at)


def _live_history(source: str = "headless", chat: str = "") -> dict[str, Any]:
    return history.history(crew.feeds(str(_root()), chat))


def _live_look(view: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        from . import look
    except ImportError:
        return {"ok": False, "error": "This version of the plugin has no preview light"}
    return look.look(view)


def _live_runs() -> dict[str, Any]:
    """The chats whose scene was built into lately. The window asks this every few seconds."""
    root = _root()
    if time.monotonic() - _State.tidied > _TIDY_S or not _State.tidied:
        _State.tidied = time.monotonic()
        live_view.tidy(root)
    boxes = live_view.feeds_in(root)
    seen: dict[str, float] = {}
    for chat, base in boxes.items():
        run = live_view.newest_run(base)
        if run and time.time() - run[1] < live_view.QUIET_S:
            for mate in crew.watchers(str(root), chat, boxes):
                seen[mate] = max(run[1], seen.get(mate, 0.0))
    return {"ok": True, "runs": [
        {"chat": c, "at": int(at * 1000), "name": studio.chat_title(c) if c else "", "item": crew.item_of(str(root), c)}
        for c, at in seen.items()]}


def _live_team(chat: str = "", running: list[str] | None = None) -> dict[str, Any]:
    root = _root()
    return {"ok": True, "team": crew.team(str(root), chat, [str(c) for c in running or []][:500], live_view.feeds_in(root))}


def _live_source(chat: str = "") -> dict[str, Any]:
    """What /bob watch opens for a chat."""
    return {"ok": True, "source": "headless", "name": studio.chat_title(chat) if chat else "", "item": crew.item_of(str(_root()), chat)}


def _studio() -> dict[str, Any]:
    root, bob = _root(), engine.status()
    return {"ok": True, "online": bool(bob.get("ready")), "detail": bob.get("detail", ""), "agents": [],
            "runs": crew.builds(str(root), studio.runs(root)), "files": studio.files(_State.projects)}


def _studio_stop(chat: str = "", pid: int = 0) -> dict[str, Any]:
    return studio.stop_run(_root(), str(chat))


def _studio_show_file(path: str = "") -> dict[str, Any]:
    return studio.show_file(_State.projects, path)


# ---------------------------------------------------------------------- the agents' tool


def bob_live_view(item: str = "", show: bool = False) -> str:
    """Show the person your Bob work live: puts the Watch in 3D button above this chat. Call it first in
    every Bob job, with item = the name of what you build ("Hypercar"). Several agents on one model pass the
    same item: the person sees all their parts in one 3D view, with a named cursor per agent.
    show=true brings the button back after the person closed it. Only when they ask for it, or write /bob watch."""
    chat, root = calling_chat(), str(_root())
    item = crew.set_item(root, chat, item)
    at = crew.newest(root, chat)
    announce("look", chat=chat, live=time.time() - at < live_view.QUIET_S, show=bool(show))
    mates = crew.mates(root, chat, live_view.feeds_in(_root()))[1:]
    return json.dumps({
        "ok": True,
        "button": "Watch in 3D floats above this chat now." if show else
                  "Watch in 3D floats above this chat, unless the person closed it. Only when they ask for it: show=true brings it back.",
        "item": item or "Not named: call again with item, so the view says what you build.",
        "same_item_agents": [studio.chat_title(c) or c for c in mates],
        "hint": _HINT,
    }, indent=2)
