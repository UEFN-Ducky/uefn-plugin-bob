"""Bob's tools with a fake engine: what an agent gets back, and what the view hears."""

from __future__ import annotations

import json
import sys
from types import SimpleNamespace

import pytest

from backend import engine, glb_feed, projects, tools, view
from backend.test_projects import FakeApi

MUG = "size = 2\nmug = cyl(size, 3) | shell(0.2)\n"
PART = {"faces": 96, "watertight": True, "genus": 1, "volume": 0.172, "bbox_min": [0, 0, 0], "bbox_max": [1, 1, 2]}


class FakeRun:
    made: list["FakeRun"] = []

    def __init__(self, base, *, script, agent=""):
        self.script, self.agent, self.glbs, self.over = script, agent, [], False
        FakeRun.made.append(self)

    def update(self, glb):
        if self.over == "for good":
            raise RuntimeError("over")
        self.glbs.append(glb)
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
    monkeypatch.setattr(view, "announce", lambda phase, *, chat, summary="", parts=None:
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


def test_edits_change_the_script_and_the_view_keeps_its_run(api):
    pid = api.tools["bob_build"](project="Mug", script=MUG)["project"]
    out = api.tools["bob_build"](project=pid, edits=[["size = 2", "size = 5"], ["0.2", "0.4"]])
    assert out["version"] == 2 and projects.get(pid)["script"] == "size = 5\nmug = cyl(size, 3) | shell(0.4)\n"
    assert len(FakeRun.made) == 1 and len(FakeRun.made[0].glbs) == 2
    FakeRun.made[0].over = "for good"
    assert api.tools["bob_build"](project=pid)["changed"] == ["mug"] and len(FakeRun.made) == 2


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


def test_leaks_and_loose_pieces_are_told(api):
    api.bob.answer["parts"] = {"a": {**PART, "watertight": False, "components": 3, "open_at": [1, 2, 3]}}
    part = api.tools["bob_build"](project="Mug", script=MUG)["parts"][0]
    assert (part["watertight"], part["pieces"], part["open_at"]) == (False, 3, [1, 2, 3])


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
