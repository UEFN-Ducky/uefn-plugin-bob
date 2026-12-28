"""The whole plugin on one host with the real Bob: build, change, draw, compare, go back, and a team in one view.

The program is the one that comes with the plugin, or the one that ``BOB_PROGRAM`` or ``BOB_EXE`` names.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import backend as plugin  # noqa: E402
from backend import engine, projects, view  # noqa: E402
from backend.test_projects import FakeApi  # noqa: E402

MUG = """width = 0.08
height = 0.1
mug = cyl(width / 2, height) | shell(0.004) | mat("ceramic")
"""


@pytest.fixture
def host(tmp_path, monkeypatch):
    named = os.environ.get("BOB_PROGRAM") or os.environ.get("BOB_EXE")
    if not named:
        key, why = engine._platform()
        if not key:
            pytest.skip(why)
        named = engine._packed(engine._config()["programs"][key])
    program = Path(named).resolve().read_bytes()
    entry = {"file": "bob.exe" if sys.platform == "win32" else "bob", "size": len(program),
             "sha256": hashlib.sha256(program).hexdigest()}
    place = tmp_path / "home" / entry["sha256"][:16] / entry["file"]
    place.parent.mkdir(parents=True)
    place.write_bytes(program)
    place.chmod(0o755)
    root = subprocess.run([str(place), "eval", "-", "--json", "--root", "."], cwd=tmp_path, input=b"a = box(1, 1, 1)",
                          capture_output=True).returncode == 0
    monkeypatch.setattr(engine, "_home", lambda: tmp_path / "home")
    monkeypatch.setattr(engine, "_config", lambda: {"version": "test", "release": "", "root_option": root,
                                                    "programs": {engine._platform()[0]: entry}})
    api = FakeApi(tmp_path / "plugin_local" / "bob")
    api.root_option, api.chat, api.events = root, "ana", []
    monkeypatch.setitem(sys.modules, "backend.plugin_api", SimpleNamespace(
        push_ui_event=api.events.append, is_plugin_enabled=lambda name: name == "blender",
        load_conversation_meta=lambda chat: SimpleNamespace(title=chat.title())))
    monkeypatch.setattr(view, "calling_chat", lambda: api.chat)
    monkeypatch.setattr(view.live_view, "sandbox_roots", lambda: [tmp_path / "boxes"])
    plugin.register(api)
    yield api
    plugin.unload()


def scene(api, chat):
    out = api.rpc["live_view"](chat=chat, lean=True)
    return {o["id"]: o["tool"] for o in out.get("objects", [])}


def tall(part):
    return part["max"][2] - part["min"][2]


def test_a_mug_from_the_first_build_to_the_undo(host):
    tools = host.tools
    assert tools["bob_status"]()["ready"]
    assert "cyl" in tools["bob_spec"]()["text"]

    out = tools["bob_build"](project="Mug", script=MUG, item="Kitchen")
    assert (out["ok"], out["version"], out["warnings"]) == (True, 1, [])
    (mug,) = out["parts"]
    assert mug["watertight"] and tall(mug) == pytest.approx(0.1, abs=1e-6)
    pid = out["project"]
    assert [v["name"] for v in host.rpc["values"](project=pid)] == ["width", "height"]

    out = tools["bob_build"](project=pid, edits=[["height = 0.1", "height = 0.12"]])
    assert out["version"] == 2 and tall(out["parts"][0]) == pytest.approx(0.12, abs=1e-6)

    broken = tools["bob_build"](project=pid, edits=[["shell(0.004)", "shel(0.004)"]])
    assert not broken["ok"] and broken["error"]["line"] == 3 and broken["error"]["text"]
    assert set(scene(host, "ana")) == {"mug"}, "the last good model stays"

    back = tools["bob_project_restore"](project=pid, version=2)
    assert back["version"] == 4 and "bob_build" in back["hint"], "the model is still the one before"
    drawn = host.rpc["render"](project=pid)
    assert drawn["ok"] and Path(drawn["path"]).read_bytes()[:4] == b"\x89PNG"

    batch = tools["bob_batch"](project=pid, sets=[{"width": 0.06}, {"width": 0.09, "height": 0.2}])
    assert batch["good"] == 2 and all(Path(m["file"]).is_file() for m in batch["models"])
    assert tall(batch["models"][1]["parts"][0]) == pytest.approx(0.2, abs=1e-6)

    for kind in ("glb", "stl"):
        done = tools["bob_export"](project=pid, format=kind)
        assert done["ok"] and next(Path(host.root).rglob(f"out/*.{kind}")).stat().st_size
    assert tools["bob_inspect"](file=pid)["parts"][0]["watertight"]

    tools["bob_project_restore"](project=pid, version=1)
    assert projects.get(pid)["script"] == MUG
    assert host.undo()["ok"] and "height = 0.12" in projects.get(pid)["script"]
    assert tools["bob_project_delete"](project=pid)["ok"] and not tools["bob_projects"]()["projects"]
    assert host.undo()["ok"] and "height = 0.12" in projects.get(pid)["script"]


def test_the_tab_and_an_agent_do_not_mix(host):
    host.tools["bob_build"](project="Mug", script=MUG)
    host.chat = ""  # the tab
    host.rpc["build"](project="Plate", script="plate = cyl(0.1, 0.01)\n")
    assert set(scene(host, "ana")) == {"mug"} and set(scene(host, "")) == {"plate"}


def test_two_agents_with_bob_and_one_with_blender_are_one_street(host, tmp_path):
    host.tools["bob_build"](project="Lamp", script="pole = cyl(0.05, 3)\n", item="Street corner")
    host.chat = "ben"
    host.tools["bob_build"](project="Bench", script="seat = box(1.5, 0.4, 0.05)\n", item="Street corner")
    # What Blender's watcher leaves in the chat's sandbox.
    box = tmp_path / "boxes" / "cleo"
    runs = box / "appdata" / "Local" / "UEFN-Ducky" / "blender_live" / "runs"
    runs.mkdir(parents=True)
    (box / ".last_used").write_text("0")
    at = time.time()
    (runs / f"{int(at * 1000)}-1.json").write_text(json.dumps({
        "rev": 1, "done": True, "script": "awning.py", "materials": {}, "view": {}, "at": at,
        "objects": [{"id": "awning", "mesh": "mesh:a", "materials": [], "wire": False,
                     "matrix": [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 2.5, 1]}]}))
    items = tmp_path / "plugin_local" / "blender" / "live_view"
    items.mkdir(parents=True)
    (items / "items.json").write_text(json.dumps({"cleo": "Street corner"}))
    view.crew.forget()
    want = {"pole": "Bob", "seat": "Bob", "awning": "Blender"}
    assert scene(host, "ana") == scene(host, "ben") == want
    agents = host.rpc["live_view"](chat="ana", lean=True)["agents"]
    assert {a["name"] for a in agents} == {"Ana", "Ben", "Cleo"}
    assert host.rpc["live_history"](chat="ana")["ok"]


@pytest.mark.parametrize("path", ["../x.stl", "/x.stl", "C:/x.stl", "//localhost/x.stl"])
def test_a_file_outside_the_project_is_refused(host, path):
    out = host.tools["bob_build"](project="Thief", script=f'a = load("{path}")\n')
    assert not out["ok"] and "outside the project folder" in out["error"]["text"]


def test_a_path_put_together_from_pieces_is_refused(host):
    if not host.root_option:
        pytest.skip("this Bob has no --root")
    out = host.tools["bob_build"](project="Thief", script='up = "."\na = load(up + up + "/" + "x.stl")\n')
    assert not out["ok"] and "outside the project folder" in out["error"]["text"]
