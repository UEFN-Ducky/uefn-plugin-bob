"""What agents and the tab do with Bob: ``spec``, ``build``, ``batch``, ``render``, ``inspect``, ``status``."""

from __future__ import annotations

import json
import math
import re
import shutil
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import engine, glb_feed, projects, view

READS = (".stl", ".obj", ".glb", ".gltf", ".3mf", ".ply", ".off")
CHOICES = ("ask", "bob", "blender", "best")
MOVIE = "out/render.gif"
BATCH = "out/batch"
MAX_BATCH = 40
MAX_SIDE = 4096
MAX_FRAMES = 240
MAX_SEEN = 3_500_000  # bytes of a picture that goes to the agent as an image
AGENT_WAIT_S = 90.0  # longer work goes on; the same call again waits for its result
PANEL_WAIT_S = 20.0
ROW_AFTER_S = 2.0  # quick work gets no row in the activity list
ALERT_AFTER_S = 20.0
KEEP_RESULT_S = 600.0

_api: Any = None
_LINE = re.compile(r"line (\d+)(?: col (\d+))?: (.*)", re.DOTALL)
_VALUE = re.compile(r"([A-Za-z_]\w*)[ \t]*=[ \t]*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)[ \t]*(?:#.*)?")
_locks = [threading.Lock() for _ in range(32)]  # builds of one project wait for each other
_runs: OrderedDict[str, tuple[str, glb_feed.Run]] = OrderedDict()  # chat -> the project it shows, and its model in the view
_runs_lock = threading.Lock()
_jobs: dict[str, "_Job"] = {}
_jobs_lock = threading.Lock()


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

    @api.action(name="build", label="Build a model with Bob", node=False)
    def build(project: str, script: str = "", edits: list | None = None, item: str = "") -> dict:
        """Build a 3D model from a Bob script and show it to the person live. project: a name makes a new project,
        its name or id again makes the next version. Give the whole script, or edits: [[old, new], ...] on the
        script it has, each old text found exactly once. Neither: build it as it is. item: what the team builds
        together ("Old town"). Returns each part's faces, watertight, holes, volume and size, Bob's warnings (fix
        them), notes about files (which ones teammates won't have), and error with its line when the script fails; the last good model then stays in the view."""
        return _build(project, script, edits, item)

    @api.action(name="inspect", label="Check a model file", read=True)
    def inspect(file: str) -> dict:
        """Check a model: the full path of an stl, obj, glb, gltf, 3mf, ply or off file, or a Bob project for its
        last model. Per part: faces, watertight, holes, volume, size, and where it is open."""
        return _inspect(file)

    @api.action(name="batch", label="Build many variants with Bob", node=False)
    def batch(project: str, scripts: list | None = None, sets: list | None = None) -> dict:
        """Build up to 40 models in one run, to compare sizes or ideas. sets: values for names of the script, one
        model each: [{"width": 1.2}, {"width": 1.6, "legs": 6}]. scripts: other scripts than the project's own,
        [{"name": "round", "script": "..."}]; every set runs with every script. Returns per model its file,
        parts and warnings, or its error. Saves no version: build the best one with bob_build."""
        return _batch(project, scripts, sets, AGENT_WAIT_S)

    render = projects._answers(_render)

    # A tool and a panel call of their own: only the agent gets the picture as an image.
    @api.tool(name="bob_render", intent=r"\bbob\b")
    def bob_render(project: str, preview: bool = True, width: int = 0, height: int = 0, frames: int = 0) -> Any:
        """Draw a picture of a Bob project and look at it. preview: 400 pixels wide, few samples, seconds. Not preview:
        the size and quality in the script's render(), up to 15 minutes; the person sees its progress. width and
        height: another size. frames above 1: an animation as GIF. Still running after 90 seconds? Call it again
        with the same arguments and it waits for the result."""
        return _with_picture(render(project=project, preview=preview, width=width, height=height, frames=frames,
                                    wait_s=AGENT_WAIT_S))

    # Their pins are in plugin.json.
    api.register_pipeline_node("bob.build", projects._answers(_build_node))
    api.register_pipeline_node("bob.batch", projects._answers(_batch_node))
    api.register_pipeline_node("bob.render", projects._answers(_render_node))
    api.register_panel_rpc("render", render)
    # Only for the tab: sliders, its first download, and the Cancel of a row.
    for name, fn in {"values": values, "setup": setup, "cancel_job": cancel_job}.items():
        api.register_panel_rpc(name, projects._answers(fn))


def unload() -> None:
    """Cancels the work that goes on and forgets the models in the view."""
    with _jobs_lock:
        for job in _jobs.values():
            job.cancel.set()
        _jobs.clear()
    with _runs_lock:
        _runs.clear()


# --------------------------------------------------------------------------- build


def _build(project: str, script: str, edits: list | None, item: str) -> dict[str, Any]:
    chat = view.calling_chat()
    record = projects.save_script(project, _new_script(project, script, edits), item=item)
    what = record["item"] or record["name"]
    out = {"ok": False, "project": record["id"], "name": record["name"], "version": projects.current_version(record),
           "parts": [], "warnings": [], "changed": []}
    phase, summary, names, cancel = "error", "", [], threading.Event()
    view.announce("start", chat=chat, summary=what, item=item, cancel=cancel)
    try:
        with _locks[hash(record["id"]) % len(_locks)]:
            path, notes = projects.prepare(record["id"])
            if notes:
                out["notes"] = notes
            data = _bob(["eval", "--json", "--scene", "--out", projects.MODEL, projects.SCRIPT], path,
                        cancel=cancel)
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
    try:
        with _runs_lock:
            shown, run = _runs.pop(chat, ("", None))
            # Another project is another run: the view shows runs that overlap in time side by side.
            if run is None or shown != record["id"]:
                run = glb_feed.Run(view.feed_base(chat), script=record["name"], agent=chat)
            _runs[chat] = (record["id"], run)
            while len(_runs) > 64:
                _runs.popitem(last=False)
        changed = run.update(glb, record["script"])["changed"]
        run.finish()
        return list(changed)
    except Exception as exc:
        with _runs_lock:
            _runs.pop(chat, None)  # the next build starts a new one
        _api.log(f"3D view: {type(exc).__name__}")
        return []


# --------------------------------------------------------------------------- Bob's answers


def _bob(args: list[str], cwd: Path, **limits: Any) -> dict[str, Any]:
    """Runs Bob and gives its JSON. ``{ok: False, error: text}`` for all that can go wrong."""
    rows, error = _bob_rows(args, cwd, **limits)
    if error:
        return {"ok": False, "error": error}
    return rows[-1] if rows[-1]["ok"] else {**rows[-1], "error": str(rows[-1].get("error") or "Bob gave no reason.")}


def _bob_rows(args: list[str], cwd: Path, **limits: Any) -> tuple[list[dict[str, Any]], str]:
    """Bob's JSON lines, and why it did not answer to the end ("" when it did)."""
    try:
        result = engine.run(args, cwd, **limits)
    except (RuntimeError, OSError) as exc:  # no Bob for this PC, no network, a script that is refused
        return [], str(exc) or type(exc).__name__
    rows = _rows(result.out)
    return rows, _ended(result) if result.stopped or not rows else ""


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


# --------------------------------------------------------------------------- pictures


def _render(project: str, preview: bool = True, width: int = 0, height: int = 0, frames: int = 0,
            wait_s: float = PANEL_WAIT_S) -> dict[str, Any]:
    record = projects.get(project)
    pid, version = record["id"], projects.current_version(record)
    width, height, frames = int(width or 0), int(height or 0), int(frames or 0)
    if any(side and not 16 <= side <= MAX_SIDE for side in (width, height)):
        raise ValueError(f"A picture is 16 to {MAX_SIDE} pixels wide and high.")
    if not 0 <= frames <= MAX_FRAMES:
        raise ValueError(f"An animation has at most {MAX_FRAMES} frames.")
    moves = frames > 1
    target = MOVIE if moves else projects.PICTURE
    # A script with an animation draws all of its frames unless --frames says 1.
    args = ["eval", "--json", "--render", target, "--frames", str(frames if moves else 1)]
    if preview:
        args.append("--preview")
    if width or height:
        args += ["--size", f"{width or height * 4 // 3}x{height or max(16, width * 3 // 4)}"]

    def work(job: _Job) -> dict[str, Any]:
        path = projects.folder(pid)
        data = _bob([*args, projects.SCRIPT], path, timeout_s=engine.RENDER_S, cancel=job.cancel)
        if not data["ok"]:
            return {"ok": False, "project": pid, "version": version, "error": data["error"]}
        out = {"ok": True, "project": pid, "name": record["name"], "version": version, "path": str(path / target),
               "warnings": data.get("warnings") or []}
        if not moves:
            try:
                projects.set_picture(pid, (path / target).read_bytes())
            except (PermissionError, ValueError) as exc:  # locked by a teammate, or deleted by now
                out["note"] = f"The project keeps its old picture: {exc}"
        return out

    return _work(f"render-{pid}", f"Bob draws {record['name']}", [version, args], work, wait_s)


def _with_picture(out: dict[str, Any]) -> Any:
    """What the agent gets: the answer, and a still picture as an image beside it."""
    path = Path(out.get("path") or "")
    if not out["ok"] or not path.is_file():
        return out
    if path.suffix != ".png":
        return {**out, "chat_view": {"title": out["name"], "media": [str(path)]}}
    raw = path.read_bytes()
    try:
        from backend.plugin_api import save_capture_for_agents
        from mcp.server.fastmcp import Image

        saved = save_capture_for_agents(raw, prefix="bob_render")
        if saved.get("ok"):  # the next render replaces the project's picture, not the one in the chat
            out = {**out, "path": saved["path"], "media_url": saved.get("media_url")}
        if len(raw) <= MAX_SEEN:
            return [json.dumps(out, indent=2), Image(data=raw, format="png")]
    except Exception as exc:  # the file is there all the same
        _api.log(f"picture for the agent: {type(exc).__name__}")
    return out


# --------------------------------------------------------------------------- many at once


def _batch(project: str, scripts: list | None = None, sets: list | None = None, wait_s: float = PANEL_WAIT_S) -> dict[str, Any]:
    record = projects.get(project)
    if not scripts and not sets:
        raise ValueError("Give sets (values to try), scripts, or both.")
    texts = _named_scripts(record, scripts or [])
    variants = [_set(s) for s in sets or []]
    count = len(texts) * max(1, len(variants))
    if count > MAX_BATCH:
        raise ValueError(f"That is {count} models. One batch builds at most {MAX_BATCH}.")
    pid = record["id"]
    args = ["eval", "--json", "--scene", "--out-dir", BATCH, "--ext", "glb"]
    for v in variants:
        args += ["--variant", v]

    def work(job: _Job) -> dict[str, Any]:
        root = projects.folder(pid)
        path = root / BATCH
        shutil.rmtree(path, ignore_errors=True)
        path.mkdir(parents=True, exist_ok=True)
        for name, text in texts.items():
            (path / f"{name}.pipe").write_text(text, encoding="utf-8", newline="\n")
        rows, error = _bob_rows([*args, *(f"{BATCH}/{name}.pipe" for name in texts)], root, cancel=job.cancel,
                                timeout_s=min(engine.RENDER_S, engine.BUILD_S + 10 * count))
        plan = [(name, k) for name in texts for k in (range(len(variants)) if variants else (None,))]
        models = []
        for (name, k), row in zip(plan, rows):
            model = {"name": name, "ok": row["ok"], **({} if k is None else {"set": variants[k]})}
            if row["ok"]:
                file = path / (f"{name}.glb" if k is None else f"{name}_{k}.glb")
                model.update(file=str(file), parts=_parts(row), warnings=row.get("warnings") or [])
            else:
                model["error"] = _where(str(row.get("error") or ""))
            models.append(model)
        good = sum(m["ok"] for m in models)
        out = {"ok": good > 0, "project": pid, "models": models, "good": good, "failed": count - good}
        if not error and len(rows) < count:
            error = f"Bob answered for {len(rows)} of {count} models."
        if error or not good:
            out["error"] = error or "No model could be built. Each one says why."
        return out

    return _work(f"batch-{pid}", f"Bob builds {count} models of {record['name']}", [texts, variants], work, wait_s)


def _named_scripts(record: dict[str, Any], scripts: list) -> dict[str, str]:
    """{file name: script}. No _ in a name: Bob writes variant 2 of ``a`` as ``a_2``."""
    out: dict[str, str] = {}
    for i, row in enumerate(scripts or [{"name": record["name"], "script": record["script"]}], 1):
        row = {"script": row} if isinstance(row, str) else row
        text = row.get("script") if isinstance(row, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"Script {i}: give {{\"name\": ..., \"script\": ...}}.")
        if len(text) > projects.MAX_SCRIPT:
            raise ValueError(f"Script {i} is over {projects.MAX_SCRIPT:,} characters.")
        base = re.sub(r"[^a-z0-9]+", "-", str(row.get("name") or "").lower()).strip("-")[:40] or f"script-{i}"
        name = base if base not in out else f"{base}--{i}"
        out[name] = text.replace("\r\n", "\n")
    return out


def _set(values: Any) -> str:
    """One set as Bob's ``a=1;b=2``."""
    if isinstance(values, str) and "=" in values:
        return values.strip()
    if not isinstance(values, dict) or not values:
        raise ValueError("A set is {name: value, ...}, for example {\"width\": 1.2}.")
    for name in values:
        if not re.fullmatch(r"[A-Za-z_]\w*", str(name)):
            raise ValueError(f"{name!r} is no name of a script.")
    return ";".join(f"{name}={_literal(value)}" for name, value in values.items())


def _literal(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)) and math.isfinite(value):
        return repr(value)
    if isinstance(value, str) and not ('"' in value and "'" in value):
        quote = "'" if '"' in value else '"'  # Bob's strings have no escapes
        return f"{quote}{value}{quote}"
    if isinstance(value, (list, tuple)):
        row = ",".join(_literal(v) for v in value)
        flat = len(value) > 1 and not any(isinstance(v, (list, tuple)) for v in value)
        return f"({row})" if flat else f"[{row}]"
    raise ValueError(f"Bob has no value for {value!r}.")


# --------------------------------------------------------------------------- workflow nodes


def _pins(ctx: dict[str, Any]) -> Callable[[str], Any]:
    """What came into a pin, else the node's setting, else ""."""
    rows = [ctx.get("inputs") or {}, ctx.get("config") or {}]
    return lambda name: next((r[name] for r in rows if r.get(name) not in (None, "")), "")


def _build_node(ctx: dict[str, Any]) -> dict[str, Any]:
    pin = _pins(ctx)
    fenced = re.search(r"```\w*\n(.*?)```", str(pin("script")), re.DOTALL)  # agents like to wrap code
    script = fenced[1] if fenced else str(pin("script"))
    if not script.strip():
        raise ValueError("The node got no script.")
    name = str(pin("project") or pin("item") or time.strftime("Model %Y-%m-%d %H.%M.%S"))
    out = _build(name, script, None, str(pin("item")))
    if not out["ok"]:
        where = f"Line {out['error']['line']}: " if out["error"]["line"] else ""
        return {**out, "error": where + out["error"]["text"]}
    return {**out, "text": "\n".join([*map(_in_words, out["parts"]), *out["warnings"]])}


def _batch_node(ctx: dict[str, Any]) -> dict[str, Any]:
    pin = _pins(ctx)
    scripts, sets = (json.loads(v) if isinstance(v, str) and v else v or None for v in (pin("scripts"), pin("sets")))
    out = _batch(str(pin("project")), scripts, sets, engine.RENDER_S + 60)
    if "models" not in out:
        return out
    lines = [f"{m.get('set') or m['name']}: " + ("built" if m["ok"] else m["error"]["text"]) for m in out["models"]]
    return {**out, "results": out["models"], "text": "\n".join([f"{out['good']} built, {out['failed']} failed", *lines])}


def _render_node(ctx: dict[str, Any]) -> dict[str, Any]:
    pin = _pins(ctx)
    preview = str(pin("preview")).lower() in ("true", "1", "yes", "on")
    # Two renders draw at a time, so this one may wait for others before its own 15 minutes.
    out = _render(str(pin("project")), preview, int(float(pin("width") or 0)), int(float(pin("height") or 0)),
                  wait_s=4 * engine.RENDER_S)
    if not out.get("path"):
        return out
    return {**out, "image": {"kind": "image", "path": out["path"], "name": Path(out["path"]).name},
            "text": f"Picture of {out['name']}, version {out['version']}"}


def _in_words(part: dict[str, Any]) -> str:
    holes = part["holes"]
    return (f"{part['name']}: {'watertight' if part['watertight'] else 'NOT watertight'}, "
            f"{holes} {'hole' if holes == 1 else 'holes'}, volume {part['volume']}")


# --------------------------------------------------------------------------- long work


class _Job:
    """Work with a row in the activity list. Cancel sets ``cancel``, from whichever process it comes."""

    def __init__(self, key: str, title: str, same: Any) -> None:
        self.key, self.title, self.same, self.id = key, title, same, f"plugin:{_api.plugin_id}:{key}"
        self.cancel, self.done = threading.Event(), threading.Event()
        self.result: dict[str, Any] = {}
        self.detail, self.percent, self.start, self.end = "", None, time.monotonic(), 0.0

    def progress(self, detail: str, percent: float | None) -> None:
        self.detail, self.percent = detail, percent

    def push(self, phase: str) -> None:
        seconds = int(time.monotonic() - self.start)
        try:
            from backend.plugin_api import push_ui_event

            push_ui_event({"type": "background_job", "id": self.id, "source": "plugin", "title": self.title,
                           "detail": self.detail or f"{seconds} s", "percent": self.percent, "phase": phase,
                           "cancelable": phase == "working"})
        except Exception:  # no window to show it in
            pass


def _cancel_file(key: str) -> Path:
    return Path(_api.local_dir("jobs")) / f"{key}.cancel"


def _work(key: str, title: str, same: Any, work: Callable[[_Job], dict[str, Any]], wait_s: float) -> dict[str, Any]:
    """Does ``work`` beside the call and waits ``wait_s`` for its answer. The same call again waits on, or
    gets the answer that nobody fetched."""
    with _jobs_lock:
        now = time.monotonic()
        for old in [k for k, j in _jobs.items() if j.done.is_set() and (now - j.end > KEEP_RESULT_S or (k == key and j.same != same))]:
            del _jobs[old]
        job = _jobs.get(key)
        if job is not None and job.same != same:
            raise ValueError(f"{job.title}: this still runs. Wait for it or cancel it first.")
        if job is None:
            job = _jobs[key] = _Job(key, title, same)
            _cancel_file(key).unlink(missing_ok=True)
            _api.keep_alive(title)
            threading.Thread(target=_do, args=(job, work), daemon=True, name=f"bob-{key}").start()
            threading.Thread(target=_watch, args=(job,), daemon=True, name=f"bob-{key}-row").start()
    if not job.done.wait(wait_s):
        return {"ok": True, "running": True, "job_id": job.id, "seconds": int(time.monotonic() - job.start),
                "hint": "Not done yet. Make the same call again: it waits for the result."}
    with _jobs_lock:
        if _jobs.get(key) is job:
            del _jobs[key]
    return job.result


def _do(job: _Job, work: Callable[[_Job], dict[str, Any]]) -> None:
    try:
        job.result = work(job)
    except Exception as exc:
        job.result = {"ok": False, "error": str(exc) or type(exc).__name__}
    finally:
        with _jobs_lock:
            job.end = time.monotonic()
            job.done.set()
            if all(j.done.is_set() for j in _jobs.values()):
                _api.release()


def _watch(job: _Job) -> None:
    """Keeps the job's row fresh and hears a Cancel that another process wrote down."""
    stop, shown = _cancel_file(job.key), 0.0
    while not job.done.wait(0.25):
        now = time.monotonic()
        if stop.exists():
            job.cancel.set()
        if now - job.start >= ROW_AFTER_S and now - shown >= 1.0:
            shown = now
            job.push("working")
    stop.unlink(missing_ok=True)
    ok = bool(job.result.get("ok"))
    if shown:
        job.detail, job.percent = "" if ok else str(job.result.get("error") or "")[:200], 100 if ok else None
        job.push("done" if ok else "error")
    if job.end - job.start >= ALERT_AFTER_S and not job.cancel.is_set():
        try:
            from backend.plugin_api import alert

            alert("Bob", "Done." if ok else "It didn't work.", level="ok" if ok else "error", detail=job.title)
        except Exception:
            pass


def cancel_job(job_id: str) -> dict[str, Any]:
    """The Cancel of a row in the activity list."""
    m = re.fullmatch(rf"plugin:{re.escape(_api.plugin_id)}:([a-z0-9-]{{1,80}})", str(job_id))
    if not m:
        raise ValueError("This is no job of Bob's.")
    with _jobs_lock:
        job = _jobs.get(m[1])
    if job is not None:
        job.cancel.set()
    else:  # an agent's process does it: it looks for this file
        _cancel_file(m[1]).touch()
    return {"ok": True}


def setup() -> dict[str, Any]:
    """Downloads Bob now. {ready, version}, or ``running`` when it takes longer."""
    now = engine.status()
    if now["ready"]:
        return {"ok": True, "ready": True, "version": now["version"]}
    if not now["supported"]:
        raise ValueError(now["detail"])

    def work(job: _Job) -> dict[str, Any]:
        engine.ensure(job.progress, job.cancel)
        return {"ok": True, "ready": True, "version": now["version"]}

    return _work("setup", "Setting up Bob", now["version"], work, PANEL_WAIT_S)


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
