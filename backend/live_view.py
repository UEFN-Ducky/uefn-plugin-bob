"""What Bob's models look like right now, for the live 3D view in the app window.

Every build writes its scene to a folder (``glb_feed``). ``together`` puts the builds of several
agents who make the same item into one scene, and says who made which part.

The view gets the list of parts once and then only what changed (``lean``), and asks for the shapes
and pictures itself, many in one compressed reply (``shapes``).

The same reader as the Blender plugin's ``live_view``, without the open Blender.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import struct
import threading
import time
import zlib
from pathlib import Path
from typing import Any

# Bytes of new geometry and textures per reply; the rest comes with the next one. The window reads
# a reply between two pictures, so a big one makes the view stutter.
FEED_BUDGET = 1024 * 1024
# A mesh or picture bigger than this is only announced; the view fetches it with ``piece``.
PIECE = 2 * 1024 * 1024
PACK = 6 * 1024 * 1024  # bytes of shapes and pictures in one reply of ``shapes``, before they are compressed
MAX_KNOWN = 20_000
TOOL = "bob"  # what made a part, when its feed does not say: the other one is "blender"
ME = "me"  # the folder of builds that no chat made
MAX_LABELS = 200
# A run that wrote nothing for this long was stopped: it never says it is done.
QUIET_S = 180.0
MAX_RUNS = 12  # of one chat, side by side
_RECENT_S = 3600.0
_OLD_S = 7 * 24 * 3600.0
_KEEP_S = 90.0  # what was read for a view is forgotten this long after its last question
_KEEP_SCENES = 4  # of one crew: a view that missed some changes still gets only the difference


def _split(raw: bytes) -> tuple[dict[str, Any], memoryview]:
    size = struct.unpack_from("<I", raw)[0]
    return json.loads(raw[4:4 + size]), memoryview(raw)[4 + size:]


def _blob_name(key: str) -> str:
    """The file of a mesh or picture, as ``glb_feed`` names it."""
    return hashlib.blake2b(key.encode(), digest_size=16).hexdigest() + ".bin"


def _open_blob(path: Path) -> tuple[dict[str, Any], int, int]:
    """(description, where the data starts, how long it is) without reading the data."""
    with open(path, "rb") as fh:
        head = struct.unpack("<I", fh.read(4))[0]
        return json.loads(fh.read(head)), 4 + head, path.stat().st_size - 4 - head


def piece(folders: list[Path], key: str, at: int = 0) -> dict[str, Any]:
    """The next bytes of a mesh or picture the view was told about, from ``at`` on."""
    for folder in folders:
        try:
            path = folder / _blob_name(str(key))
            _about, start, size = _open_blob(path)
            with open(path, "rb") as fh:
                fh.seek(start + max(0, int(at)))
                return {"ok": True, "size": size, "data": base64.b64encode(fh.read(PIECE)).decode("ascii")}
        except (OSError, ValueError, struct.error):
            continue
    return {"ok": False, "error": "That part is gone"}


def _announced(about: dict[str, Any], size: int) -> dict[str, Any]:
    return {**{k: v for k, v in about.items() if k not in ("at", "uv")}, "size": size, "later": True}


def _cuts(key: str, about: dict[str, Any], size: int) -> list[tuple[str, int, int]]:
    """(name, start, length) of each array in the data of a mesh or picture."""
    if about.get("file"):
        cuts = [("data", size)]
    elif key.startswith("img:"):
        cuts = [("rgba", about["w"] * about["h"] * 4)]
    elif "layers" in about:
        cuts = [("pos", about["verts"] * 12), ("nor", about["verts"] * 8), ("idx", about["tris"] * 12)]
        cuts += [(f"layer{n}", about["verts"] * row["width"] * (2 if row["half"] else 4)) for n, row in enumerate(about["layers"])]
    else:  # a run that started before the plugin's update
        cuts = [("pos", about["verts"] * 12), ("nor", about["verts"] * 4), ("idx", about["tris"] * 12),
                ("uvs", about["verts"] * 8 if about["uv"] else 0)]
    out, at = [], 0
    for name, length in cuts:
        if at + length > size:
            raise ValueError("The file is cut short")
        out.append((name, at, length))
        at += length
    return out


def _for_view(key: str, about: dict[str, Any], body: memoryview) -> dict[str, Any]:
    """One mesh or picture as the view gets it: its arrays cut out and base64'd."""
    out = {k: v for k, v in about.items() if k not in ("at", "size", "uv")}
    for name, at, length in _cuts(key, about, len(body)):
        out[name] = base64.b64encode(body[at:at + length]).decode("ascii")
    return out


def _reply(head: dict[str, Any], blobs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    if "lamps" in head:
        head = {**head, "world": None, **lighting([head])}
    return {
        "ok": True, "same": False, "ms": 0, **{k: v for k, v in head.items() if k != "blobs"},
        "meshes": {k: v for k, v in blobs.items() if k.startswith("mesh:")},
        "images": {k: v for k, v in blobs.items() if k.startswith("img:")},
    }


# ---------------------------------------------------------------------- where the feeds are


def feed_base(root: Path, chat: str) -> Path:
    """The feed folder of ``chat`` in ``root``. A name that is no plain id gets a folder named by its
    hash, so nothing the page sends leads out of ``root``."""
    if not chat:
        return root / ME
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", chat) or chat.lower() == ME:
        chat = "x" + hashlib.blake2b(chat.encode(), digest_size=16).hexdigest()
    return root / chat


def feeds_in(root: Path, now: float | None = None, within: float = _RECENT_S) -> dict[str, Path]:
    """chat id ("" for a build no chat made) -> its feed folder, for the chats that built lately."""
    now = time.time() if now is None else now
    out: dict[str, Path] = {}
    try:
        folders = [Path(f.path) for f in os.scandir(root) if f.is_dir()]
    except OSError:
        return out
    for folder in folders:
        run = newest_run(folder)
        if run and now - run[1] < within:
            out["" if folder.name == ME else folder.name] = folder
    return out


def tidy(root: Path, now: float | None = None) -> None:
    """Deletes the feeds nobody built into for ``_OLD_S``. Building the project again brings one back."""
    now = time.time() if now is None else now
    try:
        folders = [Path(f.path) for f in os.scandir(root) if f.is_dir(follow_symlinks=False)]
    except OSError:
        return
    for folder in folders:
        try:
            last = (folder / "runs").stat().st_mtime  # no such folder: not a feed
        except OSError:
            continue
        run = newest_run(folder)
        if now - max(last, run[1] if run else 0.0) > _OLD_S:
            shutil.rmtree(folder, ignore_errors=True)


def blender_dir(local: Path) -> Path:
    """Where the Blender plugin's headless runs write in a sandbox's local app data."""
    return local.joinpath("UEFN-Ducky", "blender_live")


def sandbox_roots() -> list[Path]:
    """Where chats' sandboxes live: the app's data folder, and on Windows the walled ones in
    ProgramData (``UEFN-Ducky-<user SID>``; another user's folder just can't be listed)."""
    roots: list[Path] = []
    try:
        from backend.plugin_api import paths  # backend.sandbox.paths

        roots.append(Path(paths.root()))
    except Exception:  # an app without sandboxes
        pass
    if os.name == "nt" and os.environ.get("ProgramData"):
        roots += [p / "sandboxes" for p in Path(os.environ["ProgramData"]).glob("UEFN-Ducky-*")]
    return roots


def sandboxes(roots: list[Path], now: float | None = None, within: float = _RECENT_S) -> dict[str, Path]:
    """chat id -> its sandbox's local app data, for the sandboxes in use lately."""
    out: dict[str, Path] = {}
    now = time.time() if now is None else now
    folders: list[Path] = []
    for root in roots:
        try:
            folders += root.iterdir()
        except OSError:
            continue
    for folder in folders:
        try:
            used = max((folder / name).stat().st_mtime for name in (".last_used", "work") if (folder / name).exists())
        except (OSError, ValueError):
            continue
        local = folder / "appdata" / "Local"
        if now - used < within and local.is_dir():
            out[folder.name] = local
    return out


def _files(base: Path) -> list[tuple[float, str, tuple[int, int]]]:
    """(last write, file, what ``_head`` tells versions apart by) of every run in a folder, newest first.
    One listing: asking each of a team's thousand files on its own took most of a look (Dec 26 2026)."""
    out = []
    try:
        with os.scandir(base / "runs") as rows:
            for row in rows:
                if row.name.endswith(".json"):
                    at = row.stat()
                    out.append((at.st_mtime, row.path, (at.st_mtime_ns, at.st_size)))
    except OSError:
        pass
    return sorted(out, reverse=True)


def newest_run(base: Path) -> tuple[Path, float] | None:
    files = _files(base)
    return (Path(files[0][1]), files[0][0]) if files else None


def set_label(base: Path, script: str, label: str) -> None:
    """Remembers what a chat's Bob project is a part of. A build takes milliseconds, so the times of
    two runs can't tell parts of one model from two models."""
    rows = _labels(base)
    if rows.get(script) == label:
        return
    rows.pop(script, None)
    tmp = base / f"labels-{os.getpid()}.tmp"
    tmp.write_text(json.dumps(dict([*rows.items(), (script, label)][-MAX_LABELS:])), encoding="utf-8")
    tmp.replace(base / "labels.json")


def _labels(base: Path) -> dict[str, str]:
    try:
        rows = json.loads((base / "labels.json").read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in rows.items()}
    except (OSError, ValueError, AttributeError):
        return {}


def bob_runs(base: Path) -> list[tuple[float, str, tuple[int, int], str]]:
    """``_files`` and the project of each, for Bob's runs that belong to the same model as the newest."""
    labels, out, label = _labels(base), [], ""
    for at, file, stamp in _files(base):
        try:
            script = brief(Path(file))["script"]
        except (OSError, ValueError):  # being replaced this instant: the next look has it
            continue
        his = labels.get(script, script).casefold()
        label = label if out else his
        if his == label:
            out.append((at, file, stamp, script))
    return out


def side_by_side(base: Path, tool: str = TOOL) -> list[tuple[Path, float, float, tuple[int, int]]]:
    """(file, start, last write, version) of the runs that make up a chat's scene now.
    Bob: the last run of each project that is part of the same model as the newest.
    Blender: the newest run and those that went on at the same time: one agent building parts in
    parallel. A run that ended before those began is an old version."""
    if tool == "bob":
        last: dict[str, tuple[float, str, tuple[int, int]]] = {}
        for at, file, stamp, script in bob_runs(base):
            last.setdefault(script, (at, file, stamp))
        files = list(last.values())[:MAX_RUNS]
    else:
        files = _files(base)[:MAX_RUNS]
    out: list[tuple[Path, float, float, tuple[int, int]]] = []
    for at, file, stamp in files:
        if tool != "bob" and out and at <= min(r[1] for r in out):
            break
        path = Path(file)
        first = path.stem.partition("-")[0]
        out.append((path, int(first) / 1000 if first.isdigit() else at, at, stamp))
    return out


class _Head(dict[str, Any]):
    """What a run's file says, and when that was written."""

    stamp: tuple[int, int] = (0, 0)
    _paints: dict[str, tuple[str, dict[str, Any]]] | None = None

    def paints(self) -> dict[str, tuple[str, dict[str, Any]]]:
        """name -> (what it says, the material): equal ones say the same."""
        if self._paints is None:
            self._paints = {name: (hashlib.blake2b(json.dumps(m, sort_keys=True).encode(), digest_size=12).hexdigest(), m)
                            for name, m in self["materials"].items()}
        return self._paints


def _head(path: Path, stamp: tuple[int, int]) -> _Head:
    """A run's file, read again only when it changed."""
    kept = _Seen.heads.get(str(path))
    if kept and kept[0] == stamp:
        return kept[1]
    for again in (True, True, False):
        try:
            head = _Head(json.loads(path.read_text(encoding="utf-8")))
            head.stamp = stamp
            _Seen.heads[str(path)] = (stamp, head)
            return head
        except (OSError, ValueError):  # it is being replaced this instant
            if not again:
                raise
            time.sleep(0.01)
    raise AssertionError


def brief(path: Path) -> dict[str, Any]:
    """What a list says about a run: ``script``, how many ``parts``, whether it is ``done``. The list is
    asked for every few seconds with a team's whole day in it, so only changed files are read."""
    at = path.stat()
    stamp = (at.st_mtime_ns, at.st_size)
    kept = _Seen.briefs.get(str(path))
    if kept is None or kept[0] != stamp:
        head = json.loads(path.read_text(encoding="utf-8"))
        kept = (stamp, {"script": str(head.get("script") or ""), "parts": len(head.get("objects") or []), "done": bool(head.get("done"))})
        _Seen.briefs[str(path)] = kept
        _Seen.touch()
    return kept[1]


def is_starter(o: dict[str, Any]) -> bool:
    """Blender's own starting cube, untouched: every run that opens no file has it for a moment."""
    return o["id"] == "Cube" and o["materials"] == ["Material"] and o["matrix"] == [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]


def is_starter_lamp(lamp: dict[str, Any]) -> bool:
    """The lamp every new Blender scene has, untouched."""
    return lamp["id"] == "Light" and lamp["type"] == "POINT" and lamp["power"] == [1000.0] * 3 and [round(v, 2) for v in lamp["matrix"][12:15]] == [4.08, 1.01, 5.9]


def _lit(head: dict[str, Any]) -> bool:
    """Somebody lit this scene: a lamp, or a world that is more than one plain color."""
    if any(not is_starter_lamp(x) for x in head.get("lamps") or ()):
        return True
    return len(((head.get("world") or {}).get("graph") or {}).get("nodes") or ()) > 1


def lighting(heads: list[dict[str, Any]]) -> dict[str, Any]:
    """The lamps and world of the newest run that lit its scene. One run's only: two agents who both
    built the studio would light it twice."""
    lit = next((h for h in heads if _lit(h)), None)
    if lit is None:
        return {"lamps": [], "world": None, "rays": None}
    return {"lamps": [x for x in lit["lamps"] if not is_starter_lamp(x)], "world": lit.get("world"), "rays": lit.get("rays"), "view": lit.get("view")}


def _is_twin(row: dict[str, Any], o: dict[str, Any], run: dict[str, Any]) -> bool:
    """Two parts of one name are one part: never when two tools made them. Bob's parts mostly stand at
    the middle of the scene, so there the place says nothing, but the project does."""
    if row["tool"] != run["tool"]:
        return False
    shape, place = row["mesh"] == o["mesh"], row["matrix"] == o["matrix"]
    return row["_script"] == run["script"] or (shape and place) if run["tool"] == "bob" else shape or place


def _merge(runs: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, Path]]:
    """One scene from several (newest first). A part two runs hold under one name (``_is_twin``) is one
    part: the newest version, credited to whoever had that shape first. Different parts that share a
    name are all kept. Equal materials are one material. Also says whose folder has each shape and
    picture."""
    kept: dict[str, list[dict[str, Any]]] = {}
    materials: dict[str, Any] = {}
    same: dict[str, str] = {}  # what a material says -> its name in the scene
    where: dict[str, Path] = {}
    for run in runs:
        names = {}
        for name, (stamp, material) in run["head"].paints().items():
            if stamp not in same:
                same[stamp] = name if name not in materials else f"{name}@{run['id']}"
                materials[same[stamp]] = material
                for key in _pictures(material):
                    where.setdefault(key, run["base"])
            names[name] = same[stamp]
        for o in run["head"]["objects"]:
            if run["tool"] == "blender" and is_starter(o):
                continue
            rows = kept.setdefault(o["id"], [])
            twin = next((k for k in rows if _is_twin(k, o, run)), None)
            if twin is None:
                rows.append({**o, "materials": [names.get(n) for n in o["materials"]], "by": run["id"], "tool": run["tool"],
                             "_start": run["start"], "_script": run["script"]})
                where.setdefault(o["mesh"], run["base"])
            elif twin["mesh"] == o["mesh"] and run["start"] < twin["_start"]:
                twin.update(by=run["id"], _start=run["start"])
    objects = []
    for name, rows in kept.items():
        for n, row in enumerate(sorted(rows, key=lambda r: r["by"])):
            del row["_start"], row["_script"]
            objects.append({**row, "id": name if n == 0 else f"{name} ({n + 1})"})
    return objects, materials, where


def _pictures(material: dict[str, Any]) -> list[str]:
    return material.get("images", [material["image"]] if "image" in material else [])


class _Scene:
    """The runs of a crew merged, as they were at one moment."""

    def __init__(self, stamp: tuple[Any, ...], rev: str, runs: list[dict[str, Any]], before: _Scene | None) -> None:
        self.stamp, self.rev = stamp, rev
        rows, self.materials, self.where = _merge(runs)
        # A part that is as it was stays the very same row: the difference between two scenes is quick to tell.
        old = before.objects if before else {}
        self.objects = {o["id"]: old[o["id"]] if old.get(o["id"]) == o else o for o in rows}
        # How a picture is developed ("view") means nothing to the other tool's viewer.
        heads = [r["head"] if r["tool"] == TOOL else {k: v for k, v in r["head"].items() if k != "view"} for r in runs]
        head = {k: v for k, v in heads[0].items() if k in ("file", "scene", "skipped", "script", "view")}
        if view := next((h["view"] for h in heads if h.get("view")), None):
            head["view"] = view
        light = lighting(heads)
        self.head = {**head, **{k: v for k, v in light.items() if v is not None}}
        if "lamps" in self.head:
            self.head = {**self.head, "world": None, **lighting([self.head])}
        for key in _pictures(self.head.get("world") or {}):
            for run in runs:
                if key in _pictures(run["head"].get("world") or {}):
                    self.where.setdefault(key, run["base"])

    def since(self, old: _Scene | None) -> dict[str, Any]:
        """The scene for a view: all of it, or what is different from ``old``, which the view has."""
        if old is None:
            return {**self.head, "objects": list(self.objects.values()), "materials": self.materials}
        return {
            **self.head, "from": old.rev,
            "set": [o for i, o in self.objects.items() if old.objects.get(i) is not o], "gone": [i for i in old.objects if i not in self.objects],
            "materials": {n: m for n, m in self.materials.items() if old.materials.get(n) != m},
            "unused": [n for n in old.materials if n not in self.materials],
        }


class _Seen:
    """What the views looked at lately. Forgotten ``_KEEP_S`` after the last question, so an app
    nobody watches a build in keeps nothing."""

    lock = threading.RLock()
    heads: dict[str, tuple[tuple[int, int], _Head]] = {}
    scenes: dict[tuple[str, ...], list[_Scene]] = {}  # the folders of a crew -> its last scenes, newest first
    blobs: dict[str, tuple[int, set[str]]] = {}  # folder -> the names in it, as of its last change
    briefs: dict[str, tuple[tuple[int, int], dict[str, Any]]] = {}
    at = 0.0
    timer: threading.Timer | None = None

    @classmethod
    def touch(cls) -> None:
        with cls.lock:
            cls.at = time.monotonic()
            if cls.timer is None:
                cls.wait(_KEEP_S)

    @classmethod
    def wait(cls, seconds: float) -> None:
        cls.timer = threading.Timer(seconds, cls.forget)
        cls.timer.daemon = True
        cls.timer.start()

    @classmethod
    def forget(cls, now: bool = False) -> None:
        with cls.lock:
            left = _KEEP_S - (time.monotonic() - cls.at)
            if left > 0 and not now:
                return cls.wait(left)
            if cls.timer is not None:
                cls.timer.cancel()
            cls.timer = None
            cls.heads.clear()
            cls.scenes.clear()
            cls.blobs.clear()
            cls.briefs.clear()


def feed(base: Path, known: list[str] | None = None, since: str = "") -> dict[str, Any]:
    """What one chat builds now. Never raises."""
    return together([{"chat": "", "name": "", "base": base}], known, since)


def _title(script: str) -> str:
    return script.removesuffix(".py").removesuffix(".pipe")


def _runs_of(crew: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The runs that make up a crew's scene, the one that wrote last first."""
    now, runs = time.time(), []
    own: dict[str, str] = {}  # chat -> the id of its own row
    chats: dict[str, list[tuple[Any, ...]]] = {}  # an agent may use both tools at once
    for who in crew:
        chats.setdefault(who["chat"], []).extend((who, *row) for row in side_by_side(who["base"], who.get("tool", TOOL)))
    for chat, rows in chats.items():
        own[chat] = f"{chat}#0" if len(rows) == 1 else chat
        for n, (who, path, start, at, stamp) in enumerate(sorted(rows, key=lambda r: r[2])):
            head = _head(path, stamp)
            script, agent = str(head.get("script") or ""), str(head.get("agent") or "")
            runs.append({
                "tool": who.get("tool", TOOL),
                "id": f"{chat}#{n}", "start": start, "at": at, "head": head, "stem": path.stem, "script": script, "base": who["base"],
                "name": (agent if agent != chat else "") or (
                    _title(script) if len(rows) > 1 and script else who["name"] or _title(script)),
                "lead": who.get("lead") if len(rows) == 1 else {
                    "id": who["chat"], "name": who["name"] or "Bob", "lead": who.get("lead")},
                "running": not head.get("done") and now - at < QUIET_S,
            })

    def row_of(lead: dict[str, Any] | None) -> dict[str, Any] | None:  # a lead that builds too is one row, not two
        return lead and {**lead, "id": own.get(lead["id"], lead["id"]), "lead": row_of(lead.get("lead"))}

    for run in runs:
        run["lead"] = row_of(run["lead"])
    return sorted(runs, key=lambda r: r["at"], reverse=True)


def together(crew: list[dict[str, Any]], known: list[str] | None = None, since: str = "", lean: bool = False) -> dict[str, Any]:
    """The builds of a crew ({chat, name, base, lead, tool} each) as one scene. Never raises.
    Runs one chat has side by side are its sub-agents; ``lead`` is who the chat itself works for.
    ``lean``: no shapes and pictures in the reply (the view asks ``shapes`` for them), and only what
    is different from the scene the view has (``since``) when that is still known here."""
    try:
        _Seen.touch()
        runs = _runs_of(crew)
        if not runs:
            return {"ok": False, "error": "This run shows nothing yet"}
        rev = hashlib.blake2b("|".join(sorted(f"{r['stem']}:{r['head']['rev']}" for r in runs)).encode(), digest_size=10).hexdigest()
        state = {
            "rev": rev, "running": any(r["running"] for r in runs),
            "agents": [{"id": r["id"], "name": r["name"], "running": r["running"], "lead": r["lead"], "tool": r["tool"]} for r in runs],
        }
        if since == rev:
            return {"ok": True, "same": True, **state}
        with _Seen.lock:
            past = _Seen.scenes.setdefault(tuple(str(who["base"]) for who in crew), [])
            stamp = tuple((r["id"], r["stem"], r["head"].stamp) for r in runs)
            if not past or past[0].stamp != stamp:
                past.insert(0, _Scene(stamp, rev, runs, past[0] if past else None))
                del past[_KEEP_SCENES:]
                shown, folders = {id(r["head"]) for r in runs}, {str(who["base"] / "runs") for who in crew}
                for path, (_stamp, head) in list(_Seen.heads.items()):  # an agent's last run is over: its file is not needed again
                    if id(head) not in shown and os.path.dirname(path) in folders:
                        del _Seen.heads[path]
            scene = past[0]
            old = next((s for s in past[1:] if since and s.rev == since), None)
        if lean:
            return {"ok": True, "same": False, "lean": True, "ms": 0, "pending": 0, "meshes": {}, "images": {}, **scene.since(old), **state}
        have = set(known or [])
        objects = list(scene.objects.values())
        want = dict.fromkeys([o["mesh"] for o in objects] + [
            key for m in [*scene.materials.values(), scene.head.get("world") or {}] for key in _pictures(m)])
        blobs: dict[str, dict[str, Any]] = {}
        used = pending = 0
        for key in want:
            if key in have:
                continue
            if used > FEED_BUDGET:
                pending += 1
                continue
            path = _find_blob(crew, key)
            if path is None:  # tidied away: then it shows up with the next change
                continue
            try:
                about, _start, size = _open_blob(path)
                if size > PIECE and ("layers" in about or about.get("file")):
                    blobs[key] = _announced(about, size)
                else:
                    blobs[key] = _for_view(key, *_split(path.read_bytes()))
                    used += size
            except OSError:
                continue
        return {**_reply(scene.head, blobs), "objects": objects, "materials": scene.materials, "pending": pending, **state}
    except Exception as exc:
        return {"ok": False, "error": str(exc) or type(exc).__name__}


def _find_blob(crew: list[dict[str, Any]], key: str) -> Path | None:
    """The file of a mesh or picture. The scene knows whose it is; an older one (the time-lapse) is
    looked up by name in every folder of the crew."""
    name = _blob_name(str(key))
    with _Seen.lock:
        scenes = _Seen.scenes.get(tuple(str(who["base"]) for who in crew), [])
        base = next((s.where[key] for s in scenes if key in s.where), None)
    if base is not None and (path := base / "blobs" / name).is_file():
        return path
    for who in crew:
        folder = who["base"] / "blobs"
        try:
            changed = folder.stat().st_mtime_ns
            kept = _Seen.blobs.get(str(folder))
            if kept is None or kept[0] != changed:
                kept = (changed, set(os.listdir(folder)))
                _Seen.blobs[str(folder)] = kept
        except OSError:
            continue
        if name in kept[1]:
            return folder / name
    return None


def shapes(crew: list[dict[str, Any]], keys: list[str]) -> dict[str, Any]:
    """Meshes and pictures of a crew by name, as many of ``keys`` as fit into one reply: ``rows`` say
    where each array is in ``pack`` (deflated, base64). ``left`` are for the next question, ``gone``
    are not there (any more). One too big for a reply is only announced, for ``piece``."""
    _Seen.touch()
    rows, left, gone = [], [], []
    pack, used, out = zlib.compressobj(1), 0, []
    for key in [str(k) for k in keys][:MAX_KNOWN]:
        if used >= PACK:
            left.append(key)
            continue
        path = _find_blob(crew, key)
        try:
            if path is None:
                raise OSError(key)
            about, start, size = _open_blob(path)
            if size > PIECE and ("layers" in about or about.get("file")):
                rows.append({"key": key, **_announced(about, size)})
                continue
            if used and used + size > PACK:
                left.append(key)
                continue
            body = memoryview(path.read_bytes())[start:]
            row = {"key": key, **{k: v for k, v in about.items() if k not in ("at", "size", "uv")}, "at": {}}
            for name, at, length in _cuts(key, about, len(body)):
                row["at"][name] = [used, length]
                out.append(pack.compress(body[at:at + length]))
                spare = -length % 4  # numbers of 4 bytes must start at a multiple of 4
                out.append(pack.compress(bytes(spare)))
                used += length + spare
            rows.append(row)
        except (OSError, ValueError, KeyError, struct.error):
            gone.append(key)
    out.append(pack.flush())
    return {"ok": True, "rows": rows, "left": left, "gone": gone, "size": used, "pack": base64.b64encode(b"".join(out)).decode("ascii")}
