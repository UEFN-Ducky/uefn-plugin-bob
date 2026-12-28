"""What agents and the tab do with Bob: ``spec``, ``build``, ``batch``, ``render``, ``inspect``, ``status``."""

from __future__ import annotations

import json
import re
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any

from . import engine, glb_feed, projects, view

READS = (".stl", ".obj", ".glb", ".gltf", ".3mf", ".ply", ".off")
CHOICES = ("ask", "bob", "blender", "best")

_api: Any = None
_LINE = re.compile(r"line (\d+)(?: col (\d+))?: (.*)", re.DOTALL)
_VALUE = re.compile(r"([A-Za-z_]\w*)[ \t]*=[ \t]*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)[ \t]*(?:#.*)?")
_locks = [threading.Lock() for _ in range(32)]  # builds of one project wait for each other
_runs: OrderedDict[tuple[str, str], glb_feed.Run] = OrderedDict()  # (chat, project) -> its model in the view
_runs_lock = threading.Lock()


def register(api: Any) -> None:
    """Registers the actions. Each is the tool ``bob_<name>`` and the panel call ``<name>``."""
    global _api
    _api = api

    @api.action(name="status", label="Bob status", read=True)
    def status() -> dict:
        """Whether Bob is ready on this PC, its version, and which program the person wants for 3D work:
        tool_choice is ask (ask them: Bob, Blender or both), bob, blender or best (you pick what fits the job).
        blender says whether the Blender plugin is on. Bob downloads itself on the first build."""
        return {"ok": True, **engine.status(), "tool_choice": _tool_choice(), "blender": _has_blender()}

    @api.action(name="spec", label="Bob's language", read=True)
    def spec(topic: str = "") -> dict:
        """Bob's script language, from the Bob that runs here. Read it once before your first script. topic:
        materials, scene, anim, rig, sculta, cli, all, or the name of one shape or op (gear, loft, bevel)."""
        return _spec(topic)

    @api.action(name="build", label="Build a model with Bob")
    def build(project: str, script: str = "", edits: list | None = None, item: str = "") -> dict:
        """Build a 3D model from a Bob script and show it to the person live. project: a name makes a new project,
        its name or id again makes the next version. Give the whole script, or edits: [[old, new], ...] on the
        script it has, each old text found exactly once. Neither: build it as it is. item: what the team builds
        together ("Old town"). Returns each part's faces, watertight, holes, volume and size, Bob's warnings (fix
        them), and error with its line when the script fails; the last good model then stays in the view."""
        return _build(project, script, edits, item)

    @api.action(name="inspect", label="Check a model file", read=True)
    def inspect(file: str) -> dict:
        """Check a model: the full path of an stl, obj, glb, gltf, 3mf, ply or off file, or a Bob project for its
        last model. Per part: faces, watertight, holes, volume, size, and where it is open."""
        return _inspect(file)

    api.register_panel_rpc("values", projects._answers(values))


def unload() -> None:
    """Forgets the models in the view. ``engine.unload`` ends the runs."""
    with _runs_lock:
        _runs.clear()


# --------------------------------------------------------------------------- build


def _build(project: str, script: str, edits: list | None, item: str) -> dict[str, Any]:
    chat = view.calling_chat()
    record = projects.save_script(project, _new_script(project, script, edits), item=item)
    what = record["item"] or record["name"]
    out = {"ok": False, "project": record["id"], "name": record["name"], "version": projects.current_version(record),
           "parts": [], "warnings": [], "changed": []}
    phase, summary, names = "error", "", []
    view.announce("start", chat=chat, summary=what)
    try:
        with _locks[hash(record["id"]) % len(_locks)]:
            path = projects.folder(record["id"])
            data = _bob(["eval", "--json", "--scene", "--out", projects.MODEL, projects.SCRIPT], path)
            glb = (path / projects.MODEL).read_bytes() if data["ok"] else b""
        if not data["ok"]:
            out["error"] = _where(data["error"])
            summary = out["error"]["text"]
            return out
        out.update(ok=True, parts=_parts(data), warnings=data.get("warnings") or [])
        if data.get("log"):
            out["log"] = data["log"]
        names = out["changed"] = _show(chat, record, glb)
        phase, summary = "done", what
        return out
    finally:
        view.announce(phase, chat=chat, summary=summary, parts=names)


def _new_script(project: str, script: str, edits: list | None) -> str:
    if script and edits:
        raise ValueError("Give script or edits, not both.")
    if script:
        return script
    text = projects.get(project)["script"]
    for i, pair in enumerate(edits or [], 1):
        if not (isinstance(pair, (list, tuple)) and len(pair) == 2 and all(isinstance(t, str) for t in pair) and pair[0]):
            raise ValueError(f"Edit {i}: give [old text, new text].")
        old, new = (t.replace("\r\n", "\n") for t in pair)
        found = text.count(old)
        if found != 1:
            raise ValueError(f"Edit {i}: {old[:80]!r} is in the script {found} times, not once. Nothing was changed.")
        text = text.replace(old, new)
    return text


def _show(chat: str, record: dict[str, Any], glb: bytes) -> list[str]:
    """Puts the model into the 3D view; the parts that changed. The view never fails a build."""
    key = (chat, record["id"])
    for _ in range(2):
        try:
            with _runs_lock:
                run = _runs.pop(key, None) or glb_feed.Run(view.feed_base(chat), script=record["name"], agent=chat)
                _runs[key] = run
                while len(_runs) > 64:
                    _runs.popitem(last=False)
            changed = run.update(glb)["changed"]
            run.finish()
            return list(changed)
        except Exception as exc:  # a run that is over starts once more
            with _runs_lock:
                _runs.pop(key, None)
            problem = type(exc).__name__
    _api.log(f"3D view: {problem}")
    return []


# --------------------------------------------------------------------------- Bob's answers


def _bob(args: list[str], cwd: Path, **limits: Any) -> dict[str, Any]:
    """Runs Bob and gives its JSON. ``{ok: False, error: text}`` for all that can go wrong."""
    try:
        result = engine.run(args, cwd, **limits)
    except (RuntimeError, OSError) as exc:  # no Bob for this PC, no network, a script that is refused
        return {"ok": False, "error": str(exc) or type(exc).__name__}
    rows = _rows(result.out)
    if result.stopped or not rows:
        return {"ok": False, "error": _ended(result), "stopped": result.stopped}
    return rows[-1] if rows[-1]["ok"] else {**rows[-1], "error": str(rows[-1].get("error") or _ended(result))}


def _rows(out: str) -> list[dict[str, Any]]:
    """The JSON lines among what Bob printed."""
    rows = []
    for line in out.splitlines():
        if line.startswith("{"):
            try:
                row = json.loads(line)
            except ValueError:
                continue  # cut off
            if isinstance(row, dict) and "ok" in row:
                rows.append(row)
    return rows


def _ended(result: engine.Result) -> str:
    if result.stopped == "time":
        return f"Bob was stopped after {result.seconds:.0f} seconds. Use fewer parts, copies or segments, or a smaller picture."
    if result.stopped == "memory":
        return "Bob was stopped: the script needs too much memory. Use fewer parts, copies or segments."
    if result.stopped == "cancel":
        return "Cancelled."
    said = result.err.strip().removeprefix("error: ")
    return said[-2000:] or f"Bob ended with code {result.code} and said nothing."


def _where(text: str) -> dict[str, Any]:
    """{line, column, text} of Bob's ``line L col C: ...``; 0 where it names none."""
    m = _LINE.match(text)
    return {"line": int(m[1]), "column": int(m[2] or 0), "text": m[3]} if m else {"line": 0, "column": 0, "text": text}


def _parts(data: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for name, p in (data.get("parts") or {}).items():
        row = {"name": name, "faces": p.get("faces", 0), "watertight": bool(p.get("watertight")),
               "holes": p.get("genus", 0), "volume": p.get("volume"), "min": p.get("bbox_min"), "max": p.get("bbox_max")}
        if p.get("components", 1) != 1:
            row["pieces"] = p["components"]
        if p.get("open_at"):
            row["open_at"] = p["open_at"]
        rows.append(row)
    return rows


# --------------------------------------------------------------------------- the small ones


def values(project: str) -> list[dict[str, Any]]:
    """[{name, value, line}] of the script's ``name = number`` lines: what the panel gives sliders."""
    found: dict[str, dict[str, Any]] = {}
    for n, line in enumerate(projects.get(project)["script"].split("\n"), 1):
        m = _VALUE.fullmatch(line.rstrip())
        if m and m[1] not in found:  # Bob's --set changes the first one too
            number = m[2]
            found[m[1]] = {"name": m[1], "value": int(number) if re.fullmatch(r"[+-]?\d+", number) else float(number), "line": n}
    return list(found.values())


def _spec(topic: str) -> dict[str, Any]:
    topic = str(topic or "").strip()
    if not re.fullmatch(r"\w{0,40}", topic):
        raise ValueError("A topic is one word: materials, scene, anim, rig, sculta, cli, all, or the name of a shape or op.")
    try:
        result = engine.run(["spec", *([topic] if topic else [])], Path(_api.local_dir("work")))
    except (RuntimeError, OSError) as exc:
        return {"ok": False, "error": str(exc)}
    if result.code or result.stopped:
        return {"ok": False, "error": _ended(result)}
    return {"ok": True, "topic": topic, "text": result.out.strip()}


def _inspect(file: str) -> dict[str, Any]:
    text = str(file or "").strip().strip('"')
    path = Path(text)
    if text.startswith(("\\\\", "//")):
        raise ValueError("Copy the file to this PC first: Bob reads no network folders.")
    if not path.is_absolute():
        path = projects.folder(text) / projects.MODEL
        if not path.is_file():
            raise ValueError("This project has no model yet. Build it first.")
    if path.suffix.lower() not in READS:
        raise ValueError(f"Bob reads {', '.join(e[1:] for e in READS)}.")
    if not path.is_file():
        raise ValueError(f"There is no file {text}")
    # The file's own folder is all that Bob may read here.
    name = f"./{path.name}"
    data = _bob(["inspect", "--json", name], path.parent)
    if not data["ok"]:
        return {"ok": False, "error": data["error"]}
    parts = _parts(data)
    for part in parts:
        part["name"] = path.stem if part["name"] == name else part["name"]
    return {"ok": True, "file": str(path), "parts": parts}


def _tool_choice() -> str:
    try:
        from backend.plugin_api import prefs_plugin_get

        choice = (prefs_plugin_get(_api.plugin_id) or {}).get("tool_choice")
    except Exception:
        choice = ""
    return choice if choice in CHOICES else "ask"


def _has_blender() -> bool:
    try:
        from backend.plugin_api import is_plugin_enabled

        return bool(is_plugin_enabled("blender"))
    except Exception:
        return False
