"""Bob projects: one record each in ``api.data`` (shared with the team when the person turned that on),
and a folder on this PC where Bob builds.

Record ``project.<id>``: {id, name, script, item, settings, versions: [{id, n, at, note, script}], picture, files: [{id, at}],
updated}. The files that the script names are kept under ``files/<id>/<path>``, so a teammate's build finds them;
``files`` in the record says when each was changed.
Folder ``<local_dir>/projects/<id>/``: ``main.pipe``, the files the script loads, and ``out/``.

``n`` counts a project's versions for people (4); ``id`` tells two versions apart that teammates
made at the same time. A deleted project waits in ``<local_dir>/deleted`` for an undo on this PC.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import unquote

SCRIPT = "main.pipe"
MODEL = "out/model.glb"
PICTURE = "out/render.png"

MAX_VERSIONS = 50
MAX_SCRIPT = 200_000  # characters
MAX_RECORD = 900_000  # bytes: a doc holds 1 MB, a shared one a little less
MAX_NAME = 80
KEEP_DELETED = 20
MAX_FILE = 100 * 1024 * 1024  # bytes, what ``put_file`` takes
SHARED = frozenset({".png", ".hdr", ".jpg", ".jpeg", ".stl", ".obj", ".mtl", ".glb", ".gltf", ".bin", ".3mf", ".ply", ".off"})
_IN_SYNC = "out/files.json"  # {path: {sha, stamp}} as this PC and the team last had it
_STRINGS = re.compile(r"#[^\n]*|\"([^\"]*)\"|'([^']*)'")  # as Bob reads a script: no escapes
_DEVICE = re.compile(r"(?:con|prn|aux|nul|com\d|lpt\d)(?:\..*)?", re.IGNORECASE)

_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
_KEY = "project."
_api: Any = None
_lock = threading.RLock()


def register(api: Any) -> None:
    """Keeps ``api`` and registers the project actions."""
    global _api
    _api = api
    api.data.on_change(_synced)

    @api.action(name="projects", label="Bob projects", read=True)
    def projects() -> dict:
        """All Bob projects, the last changed first: id, name, item, how many versions."""
        return {"ok": True, "projects": listing()}

    @api.action(name="project", label="Open a Bob project", read=True, rpc=False)
    def project(project: str, version: str | int = "") -> dict:
        """One Bob project by id or name: its script, its versions and its folder on this PC (put files
        that the script loads there). version= gives the script of that version instead."""
        record = get(project)
        if version != "":
            return {"ok": True, "project": record["id"], "version": _version(record, version)}
        versions = [{k: v for k, v in row.items() if k != "script"} for row in record["versions"]]
        return {"ok": True, "project": {**record, "versions": versions}, "folder": str(folder(record["id"]))}

    # The panel shows old versions, so it gets their scripts too.
    api.register_panel_rpc("project", _answers(lambda project: {"ok": True, "project": get(project)}))

    @api.action(name="project_rename", label="Rename a Bob project")
    def project_rename(project: str, name: str) -> dict:
        """Give a Bob project another name. Its id stays."""
        return rename(project, name)

    @api.action(name="project_duplicate", label="Copy a Bob project")
    def project_duplicate(project: str, name: str = "") -> dict:
        """Copy a Bob project with its script, picture and files, to try something without touching the original."""
        return duplicate(project, name)

    @api.action(name="project_delete", label="Delete a Bob project", destructive=True)
    def project_delete(project: str) -> dict:
        """Delete a Bob project for everyone who shares it. bob_project_restore(project) on this PC brings it back."""
        return delete(project)

    @api.action(name="project_restore", label="Restore a Bob project")
    def project_restore(project: str, version: str | int = "") -> dict:
        """Go back to an older version (its number or id): it becomes the newest version, nothing is lost.
        Without version: bring back a project that was deleted on this PC."""
        return restore(project, version)


# --------------------------------------------------------------------------- reading


def listing() -> list[dict[str, Any]]:
    """{id, name, item, picture, updated, versions} of every project, the last changed first."""
    rows = [{"id": r["id"], "name": r["name"], "item": r["item"], "picture": r["picture"], "updated": r["updated"],
             "versions": len(r["versions"])} for r in _records()]
    return sorted(rows, key=lambda r: r["updated"], reverse=True)


def get(project: str) -> dict[str, Any]:
    """The whole record, by id or by name."""
    record = _find(project)
    if record is None:
        raise ValueError(f"There is no Bob project {str(project).strip()!r}.")
    return record


def folder(project: str) -> Path:
    """The project's folder on this PC, with ``main.pipe`` as the record has it."""
    return _ready(get(project))[0]


def prepare(project: str) -> tuple[Path, list[str]]:
    """``folder`` for a build: also shares the files that the script names. The notes say which files
    teammates won't have, and where two people changed the same one."""
    with _lock:
        record = get(project)
        path, notes = _ready(record)
        return path, notes + _share_files(record, path)


def current_version(record: dict[str, Any]) -> int:
    """The number of the newest version, 0 for none."""
    return max((int(v["n"]) for v in record["versions"]), default=0)


# --------------------------------------------------------------------------- changing


def save_script(project: str, script: str, note: str = "", *, item: str = "") -> dict[str, Any]:
    """Stores a new version (creating the project when it is new) and writes ``main.pipe``.

    Returns the record. The script it already has makes no new version."""
    script = str(script).replace("\r\n", "\n")
    if not script.strip():
        raise ValueError("The script is empty.")
    if len(script) > MAX_SCRIPT:
        raise ValueError(f"The script is over {MAX_SCRIPT:,} characters. Load big shapes from files instead.")
    with _lock:
        record = _find(project)
        new = record is None
        if new:
            name = _clean_name(project)
            record = {"id": _new_id(name), "name": name, "script": "", "item": "", "settings": {}, "versions": [],
                      "picture": "", "files": [], "updated": 0}
        before = record["versions"][-1]["id"] if record["versions"] else ""
        item = _line(item)
        changed = record["script"] != script or not record["versions"]
        if changed or (item and item != record["item"]):
            record["item"] = item or record["item"]
            if changed:
                _add_version(record, script, note)
            _save(record)
            if new:
                undo = {"command": "bob_project_delete", "params": {"project": record["id"]}}
            else:
                undo = {"command": "bob_project_restore", "params": {"project": record["id"], "version": before}}
            if changed:
                _ledger("bob_build", record, "record" if new else "script", undo, before={"version": before},
                        summary=f"{record['name']}: version {current_version(record)}")
        folder(record["id"])
        return record


def set_picture(project: str, png: bytes) -> str:
    """Keeps the project's newest picture and returns its path in the plugin's files."""
    with _lock:
        record = get(project)
        path = f"pictures/{record['id']}.png"
        _api.data.put_file(path, png)
        if record["picture"] != path:
            record["picture"] = path
            _put(record)
        _tell(record["id"])
        return path


def rename(project: str, name: str) -> dict[str, Any]:
    with _lock:
        record, name = get(project), _clean_name(name)
        old = record["name"]
        if name != old:
            record["name"] = name
            _save(record)
            _ledger("bob_project_rename", record, "name",
                    {"command": "bob_project_rename", "params": {"project": record["id"], "name": old}},
                    before={"name": old}, summary=f"{old} is now {name}")
        return {"ok": True, "project": record["id"], "name": name}


def duplicate(project: str, name: str = "") -> dict[str, Any]:
    with _lock:
        source = get(project)
        name = _clean_name(name or f"{source['name'][:MAX_NAME - 5]} copy")
        copy = {**source, "id": _new_id(name), "name": name, "versions": [], "picture": "", "files": []}
        _add_version(copy, source["script"], f"Copied from {source['name']}")
        old, new = folder(source["id"]), _folder(copy["id"])
        shutil.copytree(old, new, ignore=lambda at, names: ["out"] if Path(at) == old and "out" in names else [])
        try:
            picture = _api.data.get_file(source["picture"]) if source["picture"] else None
            if picture:
                copy["picture"] = f"pictures/{copy['id']}.png"
                _api.data.put_file(copy["picture"], picture)
            _save(copy)
        except PermissionError:
            shutil.rmtree(new, ignore_errors=True)
            raise
        notes = prepare(copy["id"])[1]
        _ledger("bob_project_duplicate", copy, "record",
                {"command": "bob_project_delete", "params": {"project": copy["id"]}},
                summary=f"Copied {source['name']} to {name}")
        return {"ok": True, "project": copy["id"], "name": name, **({"notes": notes} if notes else {})}


def delete(project: str) -> dict[str, Any]:
    with _lock:
        record = get(project)
        pid = record["id"]
        kept = _deleted() / pid
        shutil.rmtree(kept, ignore_errors=True)
        kept.mkdir(parents=True, exist_ok=True)
        picture = _api.data.get_file(record["picture"]) if record["picture"] else None
        if picture:
            _write(kept / "picture.png", picture)
        shared = [row["path"] for row in _api.data.files(_files_key(pid))]
        for key in shared:
            safe = _local(kept / "files", _from_key(key[len(_files_key(pid)):]))
            data = _api.data.get_file(key) if safe else None
            if data is not None:
                _write(safe, data)
        _write(kept / "project.json", json.dumps({"scope": _scope(), "record": record}).encode("utf-8"))
        try:
            _api.data.delete(_KEY + pid)
        except PermissionError:  # locked: nothing was deleted
            shutil.rmtree(kept, ignore_errors=True)
            raise
        for key in [*([record["picture"]] if record["picture"] else []), *shared]:
            try:
                _api.data.delete_file(key)
            except PermissionError:  # a teammate holds this one: it stays, without its project
                _api.log("a file of a deleted project is locked and stays")
        _unsearch(pid)
        _drop_old_deleted()
        _tell(pid)
        _ledger("bob_project_delete", record, "record",
                {"command": "bob_project_restore", "params": {"project": pid}}, summary=f"Deleted {record['name']}")
        return {"ok": True, "project": pid, "name": record["name"]}


def restore(project: str, version: str | int = "") -> dict[str, Any]:
    if version == "" or version is None:
        return _undelete(project)
    with _lock:
        record = get(project)
        row = _version(record, version)
        before = record["versions"][-1]["id"]
        if row["script"] != record["script"]:
            _add_version(record, row["script"], f"Restored version {row['n']}")
            _save(record)
            folder(record["id"])
            _ledger("bob_project_restore", record, "script",
                    {"command": "bob_project_restore", "params": {"project": record["id"], "version": before}},
                    before={"version": before}, summary=f"{record['name']}: back to version {row['n']}")
        return {"ok": True, "project": record["id"], "name": record["name"], "version": current_version(record),
                "restored": row["n"], "hint": "This brought back the script. bob_build(project) builds its model."}


def _undelete(project: str) -> dict[str, Any]:
    pid = str(project).strip()
    with _lock:
        kept = _deleted() / pid if _ID.fullmatch(pid) else None
        if _find(pid) is not None:
            raise ValueError("Give the version to go back to.")
        if kept is None or not (kept / "project.json").is_file():
            raise ValueError(f"No deleted Bob project {pid!r} is kept on this PC.")
        saved = json.loads((kept / "project.json").read_text(encoding="utf-8"))
        if saved["scope"] != _scope():
            raise ValueError("This project was deleted from another copy of the data. Switch Bob to that copy first.")
        record = saved["record"]
        if (kept / "picture.png").is_file():
            _api.data.put_file(record["picture"], (kept / "picture.png").read_bytes())
        for file in sorted((kept / "files").rglob("*")):
            key = _to_key(file.relative_to(kept / "files").as_posix()) if file.is_file() else ""
            if key:
                _api.data.put_file(_files_key(pid) + key, file.read_bytes())
        _save(record, touch=False)
        folder(pid)
        shutil.rmtree(kept, ignore_errors=True)
        _ledger("bob_project_restore", record, "record",
                {"command": "bob_project_delete", "params": {"project": pid}}, summary=f"Brought back {record['name']}")
        return {"ok": True, "project": pid, "name": record["name"], "version": current_version(record)}


# --------------------------------------------------------------------------- the files a script loads


def _ready(record: dict[str, Any]) -> tuple[Path, list[str]]:
    with _lock:
        path = _folder(record["id"])
        (path / "out").mkdir(parents=True, exist_ok=True)
        main, script = path / SCRIPT, record["script"].encode("utf-8")
        if not main.is_file() or main.read_bytes() != script:
            _write(main, script)
        return path, _fetch_files(record, path)


def _local(root: Path, name: str) -> Path | None:
    """The file ``name`` in ``root``, or None for a name that leads elsewhere, into ``out/``, or to a kind of
    file that Bob doesn't read. Names come from scripts and from teammates' data."""
    parts = name.split("/")
    if (not name or ".." in name or re.search(r'[\x00-\x1f\\:*?"<>|~]', name) or parts[0].casefold() == "out"
            or any(not p or p[0] in ". " or p[-1] in ". " or _DEVICE.fullmatch(p) for p in parts)
            or Path(name).suffix.lower() not in SHARED):
        return None
    path = root / name
    try:  # a link in the folder can lead out of it too
        return path if path.resolve().is_relative_to(root.resolve()) else None
    except (OSError, RuntimeError):
        return None


def _files_key(pid: str) -> str:
    return f"files/{pid}/"


def _to_key(name: str) -> str:
    """``name`` in the letters the host allows: others as ``_-`` and two hex digits. "" when it gets too long."""
    key = "".join(c if re.fullmatch(r"[a-z0-9./-]", c) or (c == "_" and name[i + 1:i + 2] != "-")
                  else "".join(f"_-{b:02x}" for b in c.encode("utf-8")) for i, c in enumerate(name))
    return key if len(key) <= 180 else ""


def _from_key(key: str) -> str:
    return re.sub(rb"_-([0-9a-f]{2})", lambda m: bytes([int(m[1], 16)]), key.encode("utf-8")).decode("utf-8", "replace")


def _named_files(root: Path, script: str) -> list[str]:
    """The files of the folder that the script names, and those that a glTF among them needs."""
    found: dict[str, None] = {}
    for m in _STRINGS.finditer(script):
        name = (m[1] or m[2] or "").replace("\\", "/").removeprefix("./")
        path = _local(root, name)
        if path is None or not path.is_file():
            continue
        found[name] = None
        if path.suffix.lower() == ".gltf":
            beside = name.rpartition("/")[0]
            for uri in _gltf_files(path):
                side = f"{beside}/{uri}" if beside else uri
                there = _local(root, side)
                if there is not None and there.is_file():
                    found[side] = None
    return list(found)


def _gltf_files(path: Path) -> list[str]:
    try:
        doc = json.loads(path.read_bytes()) if path.stat().st_size <= MAX_FILE else {}
        rows = [row for kind in ("buffers", "images") for row in doc.get(kind) or []]
        return [unquote(row["uri"]) for row in rows if isinstance(row.get("uri"), str) and not row["uri"].startswith("data:")]
    except (OSError, ValueError, AttributeError, TypeError, RecursionError):
        return []  # Bob says what is wrong with it


def _stamp(path: Path) -> list[int]:
    at = path.stat()
    return [at.st_size, at.st_mtime_ns]


def _when(path: Path) -> int:
    """When the file was changed or came here, in ms: a copied file keeps its old time of change."""
    at = path.stat()
    return int(max(at.st_mtime, at.st_ctime) * 1000)


def _sha(path: Path, last: dict[str, Any]) -> str:
    """The file's SHA-256, "" when there is none. ``last``: how it was in sync, to read it only when it changed."""
    if not path.is_file():
        return ""
    if last.get("stamp") == _stamp(path):
        return str(last["sha"])
    with open(path, "rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def _beside(path: Path, sha: str) -> Path:
    return path.with_name(f"{path.stem}.other-{sha[:6]}{path.suffix}")


def _in_sync(root: Path) -> dict[str, dict[str, Any]]:
    try:
        rows = json.loads((root / _IN_SYNC).read_text(encoding="utf-8"))
        return {k: v for k, v in rows.items() if isinstance(v, dict) and isinstance(v.get("sha"), str)}
    except (OSError, ValueError, AttributeError):
        return {}


def _keep_in_sync(root: Path, before: dict[str, Any], now: dict[str, Any]) -> None:
    if now != before:
        _write(root / _IN_SYNC, json.dumps(now).encode("utf-8"))


def _fetch_files(record: dict[str, Any], root: Path) -> list[str]:
    """Brings the team's files that are missing or older here. A file changed on both sides: the newer one
    gets the name, the other one stays beside it."""
    prefix, notes = _files_key(record["id"]), []
    before = _in_sync(root)
    now, times = dict(before), {f["id"]: f["at"] for f in record["files"]}
    for row in _api.data.files(prefix):
        name = _from_key(row["path"][len(prefix):])
        path = _local(root, name)
        if path is None:
            _api.log("a shared file has a name that is not allowed: left out")
            continue
        last, theirs = before.get(name, {}), row["sha256"]
        try:
            mine = _sha(path, last)
            if mine == theirs:
                now[name] = {"sha": theirs, "stamp": _stamp(path)}
                continue
            if mine and theirs == last.get("sha"):
                continue  # changed here only: the next build shares it
            data = _api.data.get_file(row["path"])
            if data is None:
                if not mine:
                    notes.append(f"{name} hasn't arrived from the team yet.")
                continue
            if mine and mine != last.get("sha"):
                if _when(path) >= times.get(name, 0):
                    other = _beside(path, theirs)
                    _write(other, data)
                    now[name] = {"sha": theirs}
                    notes.append(f"{name} was changed here and by a teammate. Yours is newer and stays; theirs is {other.name}.")
                    continue
                other = _beside(path, mine)
                path.replace(other)
                notes.append(f"{name} was changed here and by a teammate. Theirs is newer; yours is {other.name}.")
            _write(path, data)
            now[name] = {"sha": theirs, "stamp": _stamp(path)}
        except OSError as exc:
            notes.append(f"{name} from the team can't be written here: {exc.strerror or exc}")
    _keep_in_sync(root, before, now)
    return notes


def _share_files(record: dict[str, Any], root: Path) -> list[str]:
    """Keeps the files that the script names with the project. Never fails a build."""
    prefix, notes = _files_key(record["id"]), []
    names = _named_files(root, record["script"])
    if not names:
        return []
    have = {row["path"]: row["sha256"] for row in _api.data.files(prefix)}
    before = _in_sync(root)
    now, times = dict(before), {f["id"]: f["at"] for f in record["files"]}
    for name in names:
        path, key = root / name, _to_key(name)
        try:
            if not key:
                raise ValueError("its name is too long")
            if path.stat().st_size > MAX_FILE:
                raise ValueError(f"it is over {MAX_FILE // 1024 // 1024} MB")
            stamp, sha = _stamp(path), _sha(path, before.get(name, {}))
            if have.get(prefix + key) != sha:
                _api.data.put_file(prefix + key, path.read_bytes())
                times[name] = _when(path)
            now[name] = {"sha": sha, "stamp": stamp}
        except (ValueError, OSError) as exc:  # too big, locked by a teammate, or gone
            notes.append(f"Teammates won't have {name}: {exc}")
    files = [{"id": n, "at": at} for n, at in sorted(times.items())]
    if files != record["files"]:
        record["files"] = files
        try:
            _put(record)
        except PermissionError as exc:
            notes.append(str(exc))
    _keep_in_sync(root, before, now)
    return notes


# --------------------------------------------------------------------------- helpers


def _answers(fn: Any) -> Any:
    """A panel call that answers expected problems instead of raising (``api.action`` does it by itself)."""

    def run(*args: Any, **params: Any) -> Any:
        try:
            return fn(*args, **params)
        except (ValueError, PermissionError, OSError, RuntimeError) as exc:
            return {"ok": False, "error": str(exc) or type(exc).__name__}

    return run


def _whole(key: str, value: Any) -> dict[str, Any] | None:
    """A record with every field, or None for a doc that is none (it may come from a teammate's app)."""
    pid = key[len(_KEY):]
    if not isinstance(value, dict) or not _ID.fullmatch(pid):
        return None
    rows = [{"note": "", "at": 0, **v, "n": v["n"] if isinstance(v.get("n"), int) else i}
            for i, v in enumerate(value.get("versions") or [], 1)
            if isinstance(v, dict) and isinstance(v.get("script"), str) and v.get("id")]
    rows.sort(key=lambda v: v["at"])  # two teammates' versions, merged, come in any order
    files = [{"id": f["id"], "at": f["at"]} for f in value.get("files") or []
             if isinstance(f, dict) and isinstance(f.get("id"), str) and isinstance(f.get("at"), int)]
    record = {"name": pid, "script": "", "item": "", "settings": {}, "picture": "", "updated": 0, **value,
              "id": pid, "versions": rows, "files": sorted(files, key=lambda f: f["id"])}
    if record["picture"] != f"pictures/{pid}.png":
        record["picture"] = ""
    return record


def _records() -> list[dict[str, Any]]:
    return [r for k, v in _api.data.items(_KEY).items() if (r := _whole(k, v))]


def _find(project: str) -> dict[str, Any] | None:
    text = str(project or "").strip()
    if _ID.fullmatch(text):
        record = _whole(_KEY + text, _api.data.get(_KEY + text))
        if record:
            return record
    named = [r for r in _records() if r["name"].casefold() == text.casefold()]
    if len(named) > 1:
        raise ValueError(f"{len(named)} projects are named {text!r}. Give the id: {', '.join(r['id'] for r in named)}.")
    return named[0] if named else None


def _version(record: dict[str, Any], version: str | int) -> dict[str, Any]:
    wanted = str(version).strip()
    for row in reversed(record["versions"]):
        if wanted in (row["id"], str(row["n"])):
            return row
    have = ", ".join(str(v["n"]) for v in record["versions"][-10:])
    raise ValueError(f"{record['name']} has no version {wanted!r}. The newest ones: {have or 'none'}.")


def _line(text: str) -> str:
    return " ".join(str(text or "").split())[:MAX_NAME]


def _clean_name(name: str) -> str:
    name = _line(name)
    if not name:
        raise ValueError("Give the project a name.")
    return name


def _new_id(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40].strip("-")
    return f"{slug or 'project'}-{uuid.uuid4().hex[:6]}"


def _add_version(record: dict[str, Any], script: str, note: str) -> None:
    record["script"] = script
    record["versions"] = [*record["versions"], {
        "id": uuid.uuid4().hex[:10], "n": current_version(record) + 1, "at": int(time.time() * 1000),
        "note": _line(note), "script": script}][-MAX_VERSIONS:]
    while len(record["versions"]) > 1 and len(json.dumps(record, ensure_ascii=False).encode("utf-8")) > MAX_RECORD:
        record["versions"].pop(0)


def _put(record: dict[str, Any]) -> None:
    _api.data.put(_KEY + record["id"], record)


def _save(record: dict[str, Any], touch: bool = True) -> None:
    if touch:
        record["updated"] = int(time.time() * 1000)
    _put(record)
    _search(record)
    _tell(record["id"])


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        new.write_bytes(data)
        new.replace(path)
    finally:
        new.unlink(missing_ok=True)


def _folder(pid: str) -> Path:
    if not _ID.fullmatch(pid):
        raise ValueError(f"{pid!r} is no project id.")
    return Path(_api.local_dir("projects")) / pid


def _deleted() -> Path:
    return Path(_api.local_dir("deleted"))


def _drop_old_deleted() -> None:
    """Only the newest deleted projects can come back; the folders of older ones go."""
    rows = sorted((p for p in _deleted().iterdir() if (p / "project.json").is_file()),
                  key=lambda p: (p / "project.json").stat().st_mtime, reverse=True)
    for old in rows[KEEP_DELETED:]:
        shutil.rmtree(old, ignore_errors=True)
        if _ID.fullmatch(old.name) and _api.data.get(_KEY + old.name) is None:
            shutil.rmtree(_folder(old.name), ignore_errors=True)


def _scope() -> list[str]:
    scope = _api.data.scope() or {}
    return [str(scope.get("kind") or ""), str(scope.get("spaceId") or "")]


def _ledger(command: str, record: dict[str, Any], facet: str, undo: dict[str, Any], *, before: Any = None,
            summary: str = "") -> None:
    pid = record["id"]
    _api.changeset.record(command=command, kind="project", ident=pid, facet=facet, before=before, inverse=[undo],
                          targets=[{"kind": "project", "id": pid, "label": record["name"], "path": pid}],
                          summary=summary, slot=f"bob://project/{pid}/{facet}")


def _search(record: dict[str, Any]) -> None:
    try:
        _api.search.upsert(_KEY + record["id"], record["name"],
                           "\n".join(t for t in (record["name"], record["item"], record["script"]) if t))
    except Exception as exc:  # finding it by meaning is a bonus; the project is saved
        _api.log(f"search: {type(exc).__name__}")


def _unsearch(pid: str) -> None:
    try:
        _api.search.delete(_KEY + pid)
    except Exception as exc:
        _api.log(f"search: {type(exc).__name__}")


def _tell(pid: str) -> None:
    """Open Bob panels hear that a project changed here (a teammate's change comes from the host)."""
    try:
        from backend.plugin_api import push_agent_event

        push_agent_event({"type": "bob_changed", "project": pid})
    except Exception:  # no window to tell
        pass


def _synced(keys: list[str]) -> None:
    """A teammate's changes arrived: search follows. ``folder()`` compares the script on every use."""
    for key in keys or []:
        if key.startswith(_KEY) and _ID.fullmatch(key[len(_KEY):]):
            record = _whole(key, _api.data.get(key))
            if record:
                _search(record)
            else:
                _unsearch(key[len(_KEY):])
