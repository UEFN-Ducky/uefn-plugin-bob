"""Bob projects: one record each in ``api.data`` (shared with the team when the person turned that on),
and a folder on this PC where Bob builds.

Record ``project.<id>``: {id, name, script, item, settings, versions: [{id, n, at, note, script}], picture, updated}.
Folder ``<local_dir>/projects/<id>/``: ``main.pipe``, the files the script loads, and ``out/``.

``n`` counts a project's versions for people (4); ``id`` tells two versions apart that teammates
made at the same time. A deleted project waits in ``<local_dir>/deleted`` for an undo on this PC.
"""

from __future__ import annotations

import json
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any

SCRIPT = "main.pipe"
MODEL = "out/model.glb"
PICTURE = "out/render.png"

MAX_VERSIONS = 50
MAX_SCRIPT = 200_000  # characters
MAX_RECORD = 900_000  # bytes: a doc holds 1 MB, a shared one a little less
MAX_NAME = 80
KEEP_DELETED = 20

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
    record = get(project)
    path = _folder(record["id"])
    (path / "out").mkdir(parents=True, exist_ok=True)
    main, script = path / SCRIPT, record["script"].encode("utf-8")
    if not main.is_file() or main.read_bytes() != script:
        _write(main, script)
    return path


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
                      "picture": "", "updated": 0}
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
        copy = {**source, "id": _new_id(name), "name": name, "versions": [], "picture": ""}
        _add_version(copy, source["script"], f"Copied from {source['name']}")
        old, new = _folder(source["id"]), _folder(copy["id"])
        if old.is_dir():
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
        folder(copy["id"])
        _ledger("bob_project_duplicate", copy, "record",
                {"command": "bob_project_delete", "params": {"project": copy["id"]}},
                summary=f"Copied {source['name']} to {name}")
        return {"ok": True, "project": copy["id"], "name": name}


def delete(project: str) -> dict[str, Any]:
    with _lock:
        record = get(project)
        pid = record["id"]
        kept = _deleted() / pid
        kept.mkdir(parents=True, exist_ok=True)
        picture = _api.data.get_file(record["picture"]) if record["picture"] else None
        if picture:
            _write(kept / "picture.png", picture)
        _write(kept / "project.json", json.dumps({"scope": _scope(), "record": record}).encode("utf-8"))
        try:
            _api.data.delete(_KEY + pid)
            if record["picture"]:
                _api.data.delete_file(record["picture"])
        except PermissionError:
            if _api.data.get(_KEY + pid) is not None:  # locked: nothing was deleted
                shutil.rmtree(kept, ignore_errors=True)
                raise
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
                "restored": row["n"]}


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
        _save(record, touch=False)
        folder(pid)
        shutil.rmtree(kept, ignore_errors=True)
        _ledger("bob_project_restore", record, "record",
                {"command": "bob_project_delete", "params": {"project": pid}}, summary=f"Brought back {record['name']}")
        return {"ok": True, "project": pid, "name": record["name"], "version": current_version(record)}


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
    record = {"name": pid, "script": "", "item": "", "settings": {}, "picture": "", "updated": 0, **value,
              "id": pid, "versions": rows}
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
