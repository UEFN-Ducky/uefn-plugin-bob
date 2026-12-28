"""Bob and Blender parts of one model in one scene, and a chat's own Bob projects side by side."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1] / "backend"
ONE = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
_count = iter(range(1, 10_000))


class Api:
    def __init__(self, folder: Path) -> None:
        self.folder, self.rpcs = folder, {}

    def tool(self, **_kw):
        return lambda fn: fn

    def register_panel_rpc(self, name: str, fn) -> None:
        self.rpcs[name] = fn

    def local_dir(self, name: str = "") -> str:
        path = self.folder / name
        path.mkdir(parents=True, exist_ok=True)
        return str(path)


@pytest.fixture()
def bob(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    for name in [n for n in sys.modules if n.startswith("bob_mix_test")]:
        del sys.modules[name]
    spec = importlib.util.spec_from_file_location("bob_mix_test", HERE / "__init__.py", submodule_search_locations=[str(HERE)])
    plugin = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, plugin)
    spec.loader.exec_module(plugin)
    host = type(sys)("backend.plugin_api")
    plugin.on, plugin.items = {"blender"}, {}
    host.push_ui_event = lambda event: None
    host.load_conversation_meta = lambda chat: type("Meta", (), {"title": f"Title {chat}"})()
    host.is_plugin_enabled = lambda name: name in plugin.on
    monkeypatch.setitem(sys.modules, "backend.plugin_api", host)
    monkeypatch.setattr(plugin.engine, "status", lambda: {"ready": True, "detail": ""})
    monkeypatch.setattr(plugin.projects, "get", lambda name: {"item": plugin.items[name]})
    monkeypatch.setattr(plugin.view.live_view, "sandbox_roots", lambda: [tmp_path / "boxes"])
    api = Api(tmp_path / "plugin_local" / "bob")
    plugin.view.register(api)
    plugin.rpc = api.rpcs
    yield plugin
    plugin.view.unload()


def write(base: Path, script: str, parts: dict[str, str], *, ago: float = 0.0, view: dict | None = None) -> Path:
    (base / "runs").mkdir(parents=True, exist_ok=True)
    objects = [{"id": n, "mesh": f"mesh:{m}", "materials": [], "matrix": ONE, "wire": False} for n, m in parts.items()]
    at = time.time() - ago
    path = base / "runs" / f"{int(at * 1000)}-{next(_count)}.json"
    path.write_text(json.dumps({"rev": 1, "done": True, "script": script, "objects": objects, "materials": {}, "view": view or {}, "at": at}))
    os.utime(path, (at, at))
    return path


def build(bob, chat: str, project: str, parts: dict[str, str], item: str = "", **more) -> None:
    """As ``tools._show`` does: the run is named after the project, the item is in its record."""
    bob.items[project] = item
    bob.view.announce("start", chat=chat, summary=project)
    write(bob.view.feed_base(chat), project, parts, **more)
    bob.view.announce("done", chat=chat, summary=project)
    bob.view.crew.forget()


def blender_builds(tmp_path: Path, chat: str, parts: dict[str, str], item: str = "", **more) -> None:
    box = tmp_path / "boxes" / chat
    box.mkdir(parents=True, exist_ok=True)
    (box / ".last_used").write_text("0")
    write(box / "appdata" / "Local" / "UEFN-Ducky" / "blender_live", "seat.py", parts, **more)
    records = tmp_path / "plugin_local" / "blender" / "live_view"
    records.mkdir(parents=True, exist_ok=True)
    rows = json.loads((records / "items.json").read_text()) if (records / "items.json").exists() else {}
    if item:
        rows[chat] = item
    (records / "items.json").write_text(json.dumps(rows))


def scene(bob, chat: str) -> dict[str, tuple[str, str]]:
    out = bob.rpc["live_view"](chat=chat, lean=True)
    return {o["id"]: (o["mesh"], o["tool"]) for o in out.get("objects", [])}


def test_a_body_by_bob_and_a_seat_by_blender_are_one_car(bob, tmp_path: Path) -> None:
    build(bob, "a", "body", {"body": "b", "bolt": "bob-bolt"}, item="Hypercar", view={"exposure": 1})
    blender_builds(tmp_path, "b", {"seat": "s", "bolt": "blender-bolt"}, item=" hypercar".strip(), view={"transform": "AgX"})
    bob.view.crew.forget()
    want = {"body": ("mesh:b", "Bob"), "seat": ("mesh:s", "Blender"),
            "bolt": ("mesh:bob-bolt", "Bob"), "bolt (2)": ("mesh:blender-bolt", "Blender")}
    assert scene(bob, "a") == want, "two parts of one name are both kept"
    assert scene(bob, "b") == want, "the Blender agent's chat shows the same scene"
    out = bob.rpc["live_view"](chat="a", lean=True)
    assert {a["name"]: a["tool"] for a in out["agents"]} == {"Title a": "Bob", "Title b": "Blender"}
    assert out["view"] == {"exposure": 1}, "Blender's color settings are not for Bob's viewer"
    events = bob.rpc["live_history"](chat="a")
    assert events["ok"]
    # Off or gone: as if Blender were never there.
    bob.on.clear()
    bob.view.crew.forget()
    assert set(scene(bob, "a")) == {"body", "bolt"} and scene(bob, "b") == {}


def test_without_blender_nothing_changes(bob) -> None:
    build(bob, "a", "body", {"body": "b"}, item="Hypercar")
    assert scene(bob, "a") == {"body": ("mesh:b", "Bob")}


def test_one_agent_with_both_tools(bob, tmp_path: Path) -> None:
    build(bob, "a", "body", {"body": "b"})
    blender_builds(tmp_path, "a", {"seat": "s"})
    bob.view.crew.forget()
    assert set(scene(bob, "a")) == {"body", "seat"}, "no item named, built at the same time"
    agents = bob.rpc["live_view"](chat="a", lean=True)["agents"]
    assert {(x["id"], x["name"], x["lead"]["name"]) for x in agents} == {("a#0", "body", "Title a"), ("a#1", "seat", "Title a")}


def test_another_model_of_the_same_chat_stays_out(bob, tmp_path: Path) -> None:
    build(bob, "a", "body", {"body": "b"}, item="Hypercar")
    blender_builds(tmp_path, "a", {"tree": "t"}, item="Forest")
    bob.view.crew.forget()
    assert set(scene(bob, "a")) == {"body"}
    # No item: only what was built around the same time.
    build(bob, "c", "mug", {"mug": "m"})
    blender_builds(tmp_path, "c", {"house": "h"}, ago=5 * 3600)
    bob.view.crew.forget()
    assert set(scene(bob, "c")) == {"mug"}


def test_a_chats_projects_of_one_item_show_together_and_others_alone(bob) -> None:
    build(bob, "a", "wheels", {"wheel": "w", "bolt": "small"}, item="Hypercar", ago=30)
    build(bob, "a", "body", {"body": "b1", "bolt": "big"}, item="Hypercar", ago=20)
    assert set(scene(bob, "a")) == {"wheel", "body", "bolt", "bolt (2)"}
    build(bob, "a", "body", {"body": "b2"}, item="Hypercar", ago=10)  # a new version from another process
    assert scene(bob, "a") == {"wheel": ("mesh:w", "Bob"), "bolt": ("mesh:small", "Bob"), "body": ("mesh:b2", "Bob")}
    (row,) = bob.rpc["studio"]()["runs"]
    assert (row["item"], row["parts"], row["agents"]) == ("Hypercar", 3, 1)
    # The person's own builds in the tab: each project alone, also after going back to the first.
    build(bob, "", "mug", {"mug": "m"}, ago=9)
    build(bob, "", "lamp", {"lamp": "l"}, ago=8)
    assert set(scene(bob, "")) == {"lamp"}
    build(bob, "", "mug", {"mug": "m2"}, ago=7)
    assert set(scene(bob, "")) == {"mug"}


def test_the_time_lapse_keeps_both_tools_parts(bob, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bob.view.history, "_blob", lambda bases, key: {"size": 1})
    build(bob, "a", "old", {"old": "o"}, item="Lamp", ago=50)
    build(bob, "a", "body", {"body": "b", "bolt": "x"}, item="Hypercar", ago=20)
    blender_builds(tmp_path, "b", {"seat": "s", "bolt": "y"}, item="Hypercar", ago=10)
    bob.view.crew.forget()
    events = bob.rpc["live_history"](chat="a")["events"]
    assert [[(o["id"], o["tool"]) for o in e["set"]] for e in events] == [
        [("body", "Bob"), ("bolt", "Bob")], [("seat", "Blender"), ("bolt (2)", "Blender")]]
