"""Bob's tools with a fake engine: what an agent gets back, and what the view hears."""

from __future__ import annotations

import json
import struct
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend import engine, glb_feed, live_view, projects, tools, view
from backend.test_projects import FakeApi

REAL_RUN = glb_feed.Run

MUG = "size = 2\nmug = cyl(size, 3) | shell(0.2)\n"
PART = {"faces": 96, "watertight": True, "genus": 1, "volume": 0.172, "bbox_min": [0, 0, 0], "bbox_max": [1, 1, 2]}


class FakeRun:
    made: list["FakeRun"] = []

    def __init__(self, base, *, script, agent=""):
        self.script, self.agent, self.glbs, self.over = script, agent, [], False
        FakeRun.made.append(self)

    def update(self, glb, source=""):
        self.glbs.append(glb)
        self.source = source
        return {"parts": ["mug"], "changed": ["mug"], "gone": []}

    def finish(self):
        self.over = True


class FakeBob:
    """Answers like Bob: one JSON line, and the files its options name."""

    def __init__(self) -> None:
        self.calls, self.answer, self.raises = [], {"ok": True, "parts": {"mug": PART}}, None
        self.result = None

    def __call__(self, args, cwd, *, stdin="", timeout_s=engine.BUILD_S, memory_mb=0, cancel=None):
        self.calls.append((args, cwd, timeout_s))
        if self.raises:
            raise self.raises
        if self.result:
            return self.result(args, cwd, cancel) if callable(self.result) else self.result
        if self.answer["ok"]:
            for option in ("--out", "--render"):
                if option in args:
                    (cwd / args[args.index(option) + 1]).write_bytes(b"made by bob")
        return engine.Result(0 if self.answer["ok"] else 1, json.dumps(self.answer) + "\n", "", 0.01)


@pytest.fixture
def api(tmp_path, monkeypatch):
    fake = FakeApi(tmp_path)
    fake.bob, fake.said = FakeBob(), []
    FakeRun.made = []
    monkeypatch.setattr(engine, "run", fake.bob)
    monkeypatch.setattr(engine, "status", lambda: {"ready": True, "version": "1.3.3", "supported": True, "detail": ""})
    monkeypatch.setattr(glb_feed, "Run", FakeRun)
    monkeypatch.setattr(view, "calling_chat", lambda: "chat1")
    monkeypatch.setattr(view, "feed_base", lambda chat: tmp_path / "feed")
    monkeypatch.setattr(view, "announce", lambda phase, *, chat, summary="", parts=None, item="", cancel=None:
                        fake.said.append((phase, chat, summary, parts or [])))
    projects.register(fake)
    tools.register(fake)
    yield fake
    tools.unload()


def test_build_saves_a_version_shows_it_and_reports_the_parts(api):
    api.bob.answer["warnings"] = ["mug: 'handle' touches along an edge only"]
    out = api.tools["bob_build"](project="Mug", script=MUG, item="Kitchen")
    assert out["ok"] and out["version"] == 1 and out["changed"] == ["mug"]
    assert out["parts"] == [{"name": "mug", "faces": 96, "watertight": True, "holes": 1, "volume": 0.172,
                             "min": [0, 0, 0], "max": [1, 1, 2]}]
    assert out["warnings"] == ["mug: 'handle' touches along an edge only"]
    args, cwd, _ = api.bob.calls[0]
    assert args == ["eval", "--json", "--scene", "--out", "out/model.glb", "main.pipe"]
    assert cwd == projects.folder(out["project"])
    assert FakeRun.made[0].glbs == [b"made by bob"] and FakeRun.made[0].over
    assert api.said == [("start", "chat1", "Kitchen", []), ("done", "chat1", "Kitchen", ["mug"])]


def test_the_view_names_the_cursor_after_the_chat_not_its_id(api, monkeypatch):
    doc = json.dumps({"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": []}], "nodes": []}).encode()
    doc += b" " * (-len(doc) % 4)
    glb = b"glTF" + struct.pack("<II", 2, 20 + len(doc)) + struct.pack("<I", len(doc)) + b"JSON" + doc
    monkeypatch.setattr(glb_feed, "Run", REAL_RUN)
    tools._show("chat1", {"id": "wheel-1", "name": "Wheel", "script": ""}, glb)
    base = view.feed_base("chat1")
    head = json.loads(next((base / "runs").glob("*.json")).read_text(encoding="utf-8"))
    assert (head["agent"], head["script"], head["done"]) == ("chat1", "Wheel", True)
    seen = live_view.together([{"chat": "chat1", "name": "Wheels", "base": base}], None, "")
    live_view._Seen.forget(now=True)
    assert [a["name"] for a in seen["agents"]] == ["Wheels"]


def test_edits_change_the_script_and_the_view_keeps_its_run(api):
    pid = api.tools["bob_build"](project="Mug", script=MUG)["project"]
    out = api.tools["bob_build"](project=pid, edits=[["size = 2", "size = 5"], ["0.2", "0.4"]])
    assert out["version"] == 2 and projects.get(pid)["script"] == "size = 5\nmug = cyl(size, 3) | shell(0.4)\n"
    assert len(FakeRun.made) == 1 and len(FakeRun.made[0].glbs) == 2
    assert FakeRun.made[0].source == projects.get(pid)["script"]
    # Another project and back: new runs, or the view would show both models in one place.
    api.tools["bob_build"](project="Cup", script=MUG)
    assert api.tools["bob_build"](project=pid)["version"] == 2 and len(FakeRun.made) == 3


@pytest.mark.parametrize(("edits", "says"), [
    ([["size", "s"]], "Edit 1: 'size' is in the script 2 times"),
    ([["size = 2", "size = 3"], ["box", "b"]], "Edit 2: 'box' is in the script 0 times"),
    ([["size"]], "Edit 1: give"), (["size = 2"], "Edit 1: give"), ([["", "x"]], "Edit 1: give")])
def test_a_wrong_edit_changes_nothing(api, edits, says):
    pid = projects.save_script("Mug", MUG)["id"]
    out = api.tools["bob_build"](project=pid, edits=edits)
    assert out["ok"] is False and says in out["error"]
    assert len(projects.get(pid)["versions"]) == 1 and not api.bob.calls


def test_an_error_names_its_line_and_the_last_model_stays(api):
    pid = api.tools["bob_build"](project="Mug", script=MUG)["project"]
    api.bob.answer = {"ok": False, "error": "line 2 col 7: unknown name 'cyll' (did you mean 'cyl'?)"}
    out = api.tools["bob_build"](project=pid, edits=[["cyl(", "cyll("]])
    assert out["ok"] is False and out["version"] == 2 and out["parts"] == []
    assert out["error"] == {"line": 2, "column": 7, "text": "unknown name 'cyll' (did you mean 'cyl'?)"}
    assert len(FakeRun.made[0].glbs) == 1 and api.said[-1][0] == "error"
    assert (projects.folder(pid) / projects.MODEL).read_bytes() == b"made by bob"


@pytest.mark.parametrize(("raised", "error"), [
    (RuntimeError("Bob isn't available for Linux on ARM"), {"line": 0, "column": 0, "text": "Bob isn't available for Linux on ARM"}),
    (OSError("no network"), {"line": 0, "column": 0, "text": "no network"}),
    (engine.ScriptRefused("line 3: '../x' could lead outside"), {"line": 3, "column": 0, "text": "'../x' could lead outside"})])
def test_a_missing_engine_is_an_answer_and_the_script_is_kept(api, raised, error):
    api.bob.raises = raised
    out = api.tools["bob_build"](project="Mug", script=MUG)
    assert out["ok"] is False and out["error"] == error
    assert projects.get("Mug")["script"] == MUG and api.said[-1][0] == "error"


@pytest.mark.parametrize(("result", "says"), [
    (engine.Result(1, "", "", 60, "time"), "stopped after 60 seconds"),
    (engine.Result(1, "", "", 3, "memory"), "too much memory"),
    (engine.Result(3, "", "error: it broke\n", 1), "it broke"),
    (engine.Result(0, '{"ok":true,"parts":{"a":', "", 1), "code 0")])
def test_bob_that_does_not_answer(api, result, says):
    api.bob.result = result
    assert says in api.tools["bob_build"](project="Mug", script=MUG)["error"]["text"]


def test_a_broken_view_never_fails_a_build(api, monkeypatch):
    monkeypatch.setattr(view, "feed_base", lambda chat: 1 / 0)
    out = api.tools["bob_build"](project="Mug", script=MUG)
    assert out["ok"] and out["changed"] == []


def test_a_build_shares_its_files_and_goes_on_without_a_big_one(api, monkeypatch):
    script = MUG + 'sign = box(1) | mat("m", texture="logo.png")\n'
    pid = projects.save_script("Mug", script)["id"]
    (projects.folder(pid) / "logo.png").write_bytes(b"logo")
    assert "notes" not in api.tools["bob_build"](project=pid) and api.data.blobs == {f"files/{pid}/logo.png": b"logo"}
    monkeypatch.setattr(projects, "MAX_FILE", 5)
    (projects.folder(pid) / "logo.png").write_bytes(b"bigger logo")
    out = api.tools["bob_build"](project=pid)
    assert out["ok"] and "won't have logo.png" in out["notes"][0]


def test_leaks_and_loose_pieces_are_told(api):
    api.bob.answer["parts"] = {"a": {**PART, "watertight": False, "components": 3, "open_at": [1, 2, 3]}}
    part = api.tools["bob_build"](project="Mug", script=MUG)["parts"][0]
    assert (part["watertight"], part["pieces"], part["open_at"]) == (False, 3, [1, 2, 3])


def test_a_preview_goes_into_the_project_and_to_the_agent(api, monkeypatch, tmp_path):
    pid = projects.save_script("Mug", MUG)["id"]
    out = api.rpc["render"](project="Mug")
    args, cwd, limit = api.bob.calls[-1]
    assert args == ["eval", "--json", "--render", "out/render.png", "--frames", "1", "--preview", "main.pipe"]
    assert limit == engine.RENDER_S and out["path"] == str(cwd / "out" / "render.png")
    assert api.data.blobs == {f"pictures/{pid}.png": b"made by bob"} and projects.get(pid)["picture"]
    assert not api.held
    monkeypatch.setitem(sys.modules, "backend.plugin_api", SimpleNamespace(
        save_capture_for_agents=lambda raw, prefix: {"ok": True, "path": "kept.png", "media_url": "u"}))
    monkeypatch.setitem(sys.modules, "mcp.server.fastmcp", SimpleNamespace(Image=lambda data, format: (data, format)))
    for name in ("mcp", "mcp.server"):
        monkeypatch.setitem(sys.modules, name, SimpleNamespace())
    text, image = api.tools["bob_render"](project="Mug")
    assert json.loads(text)["path"] == "kept.png" and image == (b"made by bob", "png")


def test_a_full_render_a_size_and_an_animation(api):
    projects.save_script("Mug", MUG)
    api.rpc["render"](project="Mug", preview=False, width=1600)
    assert api.bob.calls[-1][0][5:] == ["1", "--size", "1600x1200", "main.pipe"]
    before = dict(api.data.blobs)
    out = api.tools["bob_render"](project="Mug", frames=24)
    assert api.bob.calls[-1][0][2:6] == ["--render", "out/render.gif", "--frames", "24"]
    assert out["chat_view"]["media"] == [out["path"]] and out["path"].endswith("render.gif") and api.data.blobs == before
    for bad in ({"width": 5}, {"height": 9000}, {"frames": 999}, {"frames": -1}):
        assert api.rpc["render"](project="Mug", **bad)["ok"] is False


def test_a_locked_project_still_gives_the_picture(api):
    projects.save_script("Mug", MUG)
    api.data.locked = "Mug is locked by Ana."
    out = api.rpc["render"](project="Mug")
    assert out["ok"] and "locked by Ana" in out["note"]


def test_a_render_that_takes_too_long(api):
    pid = projects.save_script("Mug", MUG)["id"]
    api.bob.result = engine.Result(1, "", "", 900, "time")
    out = api.rpc["render"](project="Mug", preview=False)
    assert out["ok"] is False and "stopped after 900 seconds" in out["error"]
    assert not api.data.blobs and not projects.get(pid)["picture"] and not api.held


@pytest.fixture
def slow(api, monkeypatch):
    """A Bob that works until ``go`` or a cancel, and what the activity list hears."""
    api.go, api.rows = threading.Event(), []

    def draw(args, cwd, cancel):
        while not api.go.wait(0.01):
            if cancel.is_set():
                return engine.Result(1, "", "", 1, "cancel")
        (cwd / "out" / "render.png").write_bytes(b"slow")
        return engine.Result(0, json.dumps(api.bob.answer), "", 1)

    api.bob.result = draw
    monkeypatch.setattr(tools, "PANEL_WAIT_S", 0.05)
    monkeypatch.setattr(tools, "ROW_AFTER_S", 0.0)
    monkeypatch.setitem(sys.modules, "backend.plugin_api", SimpleNamespace(push_ui_event=api.rows.append))
    projects.save_script("Mug", MUG)
    yield api
    api.go.set()


def row(api, *phases):
    """The newest row, once it is in one of ``phases``."""
    until = time.monotonic() + 10
    while time.monotonic() < until:
        if api.rows and api.rows[-1]["phase"] in phases:
            return api.rows[-1]
        time.sleep(0.01)
    raise AssertionError(f"no row {phases}: {api.rows}")


def test_a_long_render_goes_on_and_the_same_call_gets_it(slow):
    out = slow.rpc["render"](project="Mug", preview=False, wait_s=0.05)
    assert out["running"] and out["job_id"].startswith("plugin:bob:render-mug-") and slow.held
    assert "still runs" in slow.rpc["render"](project="Mug", width=64, wait_s=0.05)["error"]
    assert slow.rpc["render"](project="Mug", preview=False, wait_s=0.05)["running"] and len(slow.bob.calls) == 1
    assert row(slow, "working")["cancelable"]
    slow.go.set()
    last = row(slow, "done", "error")
    assert (last["type"], last["id"], last["phase"], last["cancelable"]) == ("background_job", out["job_id"], "done", False)
    assert slow.rpc["render"](project="Mug", preview=False)["path"] and len(slow.bob.calls) == 1
    assert not slow.held and not tools._jobs


@pytest.mark.parametrize("elsewhere", [False, True])
def test_cancel_ends_a_render(slow, elsewhere):
    job = slow.rpc["render"](project="Mug", preview=False, wait_s=0.05)["job_id"]
    row(slow, "working")
    if elsewhere:  # the row's Cancel reaches another process than the agent's
        kept = dict(tools._jobs)
        tools._jobs.clear()
        assert slow.rpc["cancel_job"](job_id=job) == {"ok": True}
        tools._jobs.update(kept)
    else:
        assert slow.rpc["cancel_job"](job_id=job) == {"ok": True}
    row(slow, "error")
    out = slow.rpc["render"](project="Mug", preview=False)
    assert out["ok"] is False and out["error"] == "Cancelled." and not slow.data.blobs
    assert not list(Path(slow.local_dir("jobs")).iterdir())
    for bad in ("plugin:other:x", "plugin:bob:../../x", ""):
        assert slow.rpc["cancel_job"](job_id=bad)["ok"] is False


def test_unload_cancels(slow):
    slow.rpc["render"](project="Mug", preview=False, wait_s=0.05)
    row(slow, "working")
    tools.unload()
    assert row(slow, "error")["detail"] == "Cancelled."


def test_20_variants_in_one_run(api):
    pid = projects.save_script("Mug", MUG)["id"]
    lines = [{"script": "x", "set": "x", "ok": True, "parts": {"mug": PART}} for _ in range(19)]
    lines.append({"script": "x", "ok": False, "error": "line 2 col 3: too thin"})
    api.bob.result = engine.Result(1, "\n".join(json.dumps(row) for row in lines), "", 1)
    out = api.tools["bob_batch"](project="Mug", sets=[{"size": 1 + i / 10} for i in range(20)])
    assert (out["ok"], out["good"], out["failed"], len(api.bob.calls)) == (True, 19, 1, 1)
    args, cwd, _ = api.bob.calls[0]
    assert args[:9] == ["eval", "--json", "--scene", "--out-dir", "out/batch", "--ext", "glb", "--variant", "size=1.0"]
    assert args.count("--variant") == 20 and args[-1] == "out/batch/mug.pipe"
    assert (cwd / args[-1]).read_text() == MUG
    assert out["models"][3]["set"] == "size=1.3" and out["models"][3]["file"] == str(cwd / "out/batch/mug_3.glb")
    assert out["models"][19]["error"] == {"line": 2, "column": 3, "text": "too thin"}
    assert len(projects.get(pid)["versions"]) == 1


def test_batch_of_scripts_and_what_it_refuses(api):
    projects.save_script("Mug", MUG)
    api.bob.result = engine.Result(1, json.dumps({"ok": True, "parts": {}}), "", 100, "time")
    out = api.tools["bob_batch"](project="Mug", scripts=[{"name": "../Round_1", "script": "a = box(1)"},
                                                        {"name": "round 1", "script": "a = box(2)"}, "a = box(3)"])
    assert api.bob.calls[-1][0][-3:] == ["out/batch/round-1.pipe", "out/batch/round-1--2.pipe", "out/batch/script-3.pipe"]
    assert out["ok"] and out["failed"] == 2 and "stopped after 100 seconds" in out["error"]
    ran = len(api.bob.calls)
    for bad in ({}, {"sets": [{"size": i} for i in range(41)]}, {"sets": [{"a b": 1}]}, {"sets": [{"a": None}]},
                {"sets": [3]}, {"scripts": [{"name": "x"}]}):
        assert api.tools["bob_batch"](project="Mug", **bad)["ok"] is False
    assert len(api.bob.calls) == ran


def test_values_of_a_set_as_bob_writes_them():
    assert tools._set({"w": 2, "on": True, "look": 'a "b";c', "at": [1, 2.5], "way": [[0, 0], [1, 1]]}) == \
        "w=2;on=true;look='a \"b\";c';at=(1,2.5);way=[(0,0),(1,1)]"


def test_setup_downloads_once_and_tells_why_not(api, monkeypatch):
    assert api.rpc["setup"]() == {"ok": True, "ready": True, "version": "1.3.3"}
    now = {"ready": False, "version": "1.3.3", "supported": True, "detail": ""}
    monkeypatch.setattr(engine, "status", lambda: now)
    asked = []

    def ensure(progress, cancel):
        progress("Downloading Bob", 40.0)
        asked.append(cancel)
        if len(asked) == 1:
            raise RuntimeError("no network")

    monkeypatch.setattr(engine, "ensure", ensure)
    assert api.rpc["setup"]() == {"ok": False, "error": "no network"}
    assert api.rpc["setup"]()["ready"] and len(asked) == 2
    now.update(supported=False, detail="Bob isn't available for Linux on ARM")
    assert api.rpc["setup"]() == {"ok": False, "error": "Bob isn't available for Linux on ARM"}


def test_the_workflow_nodes_fill_their_pins(api):
    nodes = json.loads((Path(tools.__file__).parent.parent / "plugin.json").read_text(encoding="utf-8"))["contributes"]["automations"]["nodes"]
    pins = {n["id"]: {p["id"] for p in n["outputs"]} for n in nodes}

    def run(name, **inputs):
        # The host calls a node as fn(ctx).
        out = api.nodes[name]({"inputs": inputs, "config": {"preview": "true"}})
        assert not out["ok"] or pins[name] <= set(out)
        return out

    built = run("bob.build", script=f"Here it is:\n```bob\n{MUG}```\n")
    assert built["text"] == "mug: watertight, 1 hole, volume 0.172" and projects.get(built["project"])["script"] == MUG
    drawn = run("bob.render", project=built["project"], width="320")
    assert drawn["image"] == {"kind": "image", "path": drawn["path"], "name": "render.png"} and "--preview" in api.bob.calls[-1][0]
    many = run("bob.batch", project=built["project"], sets='["size=3"]')
    assert many["results"][0]["set"] == "size=3" and many["text"].startswith("1 built, 0 failed")
    assert "no script" in run("bob.build")["error"] and run("bob.batch", project="Mug", sets="[")["ok"] is False
    api.bob.answer = {"ok": False, "error": "line 2 col 7: unknown name"}
    assert run("bob.build", script=MUG, project="Mug")["error"] == "Line 2: unknown name"


def test_values_are_the_top_level_numbers(api):
    script = "size = 2\nr=0.5 # radius\n_n = -3\nmug = cyl(size, 3)\n  | cut(box(1))\nsize = 9\ne = 1e-3\ntwo = 1; b = 2\n w = 4\ns = .5\n"
    pid = projects.save_script("Mug", script)["id"]
    assert api.rpc["values"](project=pid) == [
        {"name": "size", "value": 2, "line": 1}, {"name": "r", "value": 0.5, "line": 2}, {"name": "_n", "value": -3, "line": 3},
        {"name": "e", "value": 0.001, "line": 7}, {"name": "s", "value": 0.5, "line": 10}]
    assert api.rpc["values"](project="nope")["ok"] is False


def test_spec_is_the_text_of_the_program(api):
    api.bob.result = engine.Result(0, "Bob-Pipe\nboxes\n", "", 0.01)
    assert api.tools["bob_spec"](topic="gear")["text"] == "Bob-Pipe\nboxes" and api.bob.calls[-1][0] == ["spec", "gear"]
    assert api.tools["bob_spec"]()["ok"] and api.bob.calls[-1][0] == ["spec"]
    assert api.tools["bob_spec"](topic="--out x")["ok"] is False and len(api.bob.calls) == 2
    api.bob.result = engine.Result(1, "", "error: no spec topic 'x' (see `bob spec`)\n", 0.01)
    assert api.tools["bob_spec"](topic="x") == {"ok": False, "error": "no spec topic 'x' (see `bob spec`)"}


def test_inspect_a_file_or_a_project(api, tmp_path):
    chair = tmp_path / "--chair.stl"
    chair.write_bytes(b"solid")
    api.bob.answer = {"ok": True, "parts": {"./--chair.stl": PART}}
    out = api.tools["bob_inspect"](file=str(chair))
    assert out["ok"] and out["parts"][0]["name"] == "--chair" and out["parts"][0]["holes"] == 1
    assert api.bob.calls[-1][:2] == (["inspect", "--json", "./--chair.stl"], tmp_path)
    pid = projects.save_script("Mug", MUG)["id"]
    assert "no model yet" in api.tools["bob_inspect"](file="Mug")["error"]
    (projects.folder(pid) / projects.MODEL).write_bytes(b"glb")
    assert api.tools["bob_inspect"](file=pid)["ok"]
    before = len(api.bob.calls)
    for bad in ("//server/share/a.stl", "\\\\server\\a.stl", str(tmp_path / "a.txt"), str(tmp_path / "gone.stl"), "nope"):
        assert api.tools["bob_inspect"](file=bad)["ok"] is False
    assert len(api.bob.calls) == before


def test_status_tells_the_choice_and_blender(api, monkeypatch):
    out = api.tools["bob_status"]()
    assert (out["ready"], out["version"], out["tool_choice"], out["blender"]) == (True, "1.3.3", "ask", False)
    monkeypatch.setitem(sys.modules, "backend.plugin_api", SimpleNamespace(
        prefs_plugin_get=lambda pid: {"tool_choice": "best"}, is_plugin_enabled=lambda pid: pid == "blender"))
    out = api.tools["bob_status"]()
    assert (out["tool_choice"], out["blender"]) == ("best", True)
