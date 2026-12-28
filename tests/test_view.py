"""The 3D view's calls: a feed on disk is served, only changes are sent, Stop reaches the build."""

from __future__ import annotations

import base64
import importlib.util
import json
import os
import struct
import sys
import threading
import time
import zlib
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1] / "backend"


class Api:
    def __init__(self, folder: Path) -> None:
        self.folder, self.tools, self.rpcs = folder, {}, {}

    def tool(self, name: str = "", **_kw):
        return lambda fn: self.tools.setdefault(name, fn)

    def register_panel_rpc(self, name: str, fn) -> None:
        self.rpcs[name] = fn

    def local_dir(self, name: str = "") -> str:
        path = self.folder / name
        path.mkdir(parents=True, exist_ok=True)
        return str(path)


@pytest.fixture()
def bob(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """The plugin with a window that keeps what it is told, and chats named after their id."""
    for name in [n for n in sys.modules if n.startswith("bob_view_test.")]:  # the test before had its own
        del sys.modules[name]
    spec = importlib.util.spec_from_file_location("bob_view_test", HERE / "__init__.py", submodule_search_locations=[str(HERE)])
    plugin = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, plugin)
    spec.loader.exec_module(plugin)
    host = type(sys)("backend.plugin_api")
    plugin.pushed, plugin.asking = [], ["chat-1"]
    host.push_ui_event, host._resolve_ask_user_conv_id = plugin.pushed.append, lambda: plugin.asking[0]
    host.load_conversation_meta = lambda chat: type("Meta", (), {"title": f"Title {chat}"})()
    monkeypatch.setitem(sys.modules, "backend.plugin_api", host)
    monkeypatch.setattr(plugin.engine, "status", lambda: {"ready": True, "detail": "Bob 1.3.3"})
    plugin.api = Api(tmp_path / "plugin_local" / "bob")
    before = threading.active_count()
    plugin.view.register(plugin.api)
    assert threading.active_count() == before, "nothing starts in register"
    yield plugin
    plugin.view.unload()


def write_run(base: Path, stem: str, parts: dict[str, str], *, at: float = 0.0, done: bool = False, rev: int = 1, script: str = "main.pipe",
              color: float = 0.5) -> Path:
    """A build as ``glb_feed`` leaves it: ``parts`` are name -> shape, each at its own place."""
    (base / "runs").mkdir(parents=True, exist_ok=True)
    (base / "blobs").mkdir(exist_ok=True)
    about = json.dumps({"verts": 1, "tris": 1, "layers": [], "groups": []}).encode()
    for mesh in parts.values():
        name = sys.modules["bob_view_test.live_view"]._blob_name(f"mesh:{mesh}")
        (base / "blobs" / name).write_bytes(struct.pack("<I", len(about)) + about + b"p" * 12 + b"n" * 8 + b"i" * 12)
    objects = [{"id": n, "mesh": f"mesh:{m}", "materials": ["Paint"], "matrix": [n], "wire": False} for n, m in parts.items()]
    path = base / "runs" / f"{stem}.json"
    path.write_text(json.dumps({"rev": rev, "done": done, "objects": objects, "script": script, "materials": {"Paint": {"color": [color] * 3}}}))
    os.utime(path, (at or time.time(),) * 2)
    return path


def stem(ago: float = 0.0, n: int = 1) -> str:
    return f"{int((time.time() - ago) * 1000)}-{n}"


def test_a_build_is_served_and_then_only_what_changed(bob) -> None:
    rpc, base = bob.api.rpcs, bob.view.feed_base("chat-1")
    assert rpc["live_view"](chat="chat-1")["ok"] is False, "an answer, no error"
    name = stem(5)
    write_run(base, name, {"body": "b1", "lid": "l", "jig": "j"})
    first = rpc["live_view"](chat="chat-1", lean=True, source="headless")
    assert first["lean"] and {o["id"] for o in first["objects"]} == {"body", "lid", "jig"} and first["running"]
    assert (first["name"], first["script"], first["agents"][0]["name"]) == ("Title chat-1", "main.pipe", "Title chat-1")
    assert rpc["live_view"](chat="chat-1", lean=True, since=first["rev"])["same"]
    write_run(base, name, {"body": "b2", "lid": "l"}, rev=2, done=True)
    then = rpc["live_view"](chat="chat-1", lean=True, since=first["rev"])
    assert (then["from"], [o["mesh"] for o in then["set"]], then["gone"], then["running"]) == (first["rev"], ["mesh:b2"], ["jig"], False)
    out = rpc["live_shapes"](keys=["mesh:b2", "mesh:nobody"], chat="chat-1")
    raw = zlib.decompress(base64.b64decode(out["pack"]))
    (row,) = out["rows"]
    assert raw[row["at"]["nor"][0]:sum(row["at"]["nor"])] == b"n" * 8 and out["gone"] == ["mesh:nobody"]
    assert base64.b64decode(rpc["live_piece"](key="mesh:b2", at=20, chat="chat-1")["data"]) == b"i" * 12
    events = rpc["live_history"](chat="chat-1")["events"]
    assert [o["id"] for o in events[0]["set"]] == ["body", "lid"]


def test_a_chat_name_never_leads_out_of_the_feeds(bob) -> None:
    root = bob.view.feed_base("chat-1").parent
    for name in ("../x", "..", "C:\\x", "a/b", "me", "", "x" * 300):
        assert bob.view.feed_base(name).parent == root, name
    assert bob.view.feed_base("").name == "me" != bob.view.feed_base("me").name
    write_run(root.parent / "x", stem(), {"secret": "s"})
    assert bob.api.rpcs["live_view"](chat="../x")["ok"] is False


def test_runs_name_chat_item_and_time(bob) -> None:
    now = time.time()
    write_run(bob.view.feed_base("chat-1"), stem(9), {"body": "b"}, at=now - 5, done=True)
    write_run(bob.view.feed_base("chat-2"), stem(5000), {"old": "o"}, at=now - 4000, done=True)
    bob.view.announce("look", chat="chat-1", item=" Coffee   mug ")
    (row,) = bob.api.rpcs["live_runs"]()["runs"]
    assert (row["chat"], row["item"], row["name"]) == ("chat-1", "Coffee mug", "Title chat-1") and abs(row["at"] / 1000 - now + 5) < 1
    event = bob.pushed[-1]
    assert (event["type"], event["plugin_id"], event["conv_id"], event["phase"], event["item"]) == ("bob_activity", "bob", "chat-1", "look", "Coffee mug")
    assert bob.api.rpcs["live_source"](chat="chat-1") == {"ok": True, "source": "headless", "name": "Title chat-1", "item": "Coffee mug"}


def test_old_feeds_are_tidied_away_and_nothing_else(bob) -> None:
    lv, root = sys.modules["bob_view_test.live_view"], bob.view.feed_base("").parent
    week = time.time() - lv._OLD_S - 60
    old = write_run(root / "chat-old", stem(), {"a": "a"}, at=week).parent
    write_run(root / "chat-new", stem(), {"a": "a"})
    (root / "notes").mkdir()
    (root / "items.json").write_text("{}")
    for path in (old, old.parent, root / "notes"):
        os.utime(path, (week, week))
    bob.api.rpcs["live_runs"]()
    assert sorted(p.name for p in root.iterdir()) == ["chat-new", "items.json", "notes"]


def test_what_was_read_is_forgotten(bob, monkeypatch: pytest.MonkeyPatch) -> None:
    seen = sys.modules["bob_view_test.live_view"]._Seen
    write_run(bob.view.feed_base("chat-1"), stem(), {"a": "a"})
    bob.api.rpcs["live_view"](chat="chat-1", lean=True)
    timer = seen.timer
    assert seen.heads and seen.scenes and timer
    bob.view.unload()
    timer.join(2)
    assert not (seen.heads or seen.scenes or seen.timer or timer.is_alive())


def test_stop_reaches_the_build(bob) -> None:
    rpc, cancel = bob.api.rpcs, threading.Event()
    write_run(bob.view.feed_base("chat-1"), stem(), {"a": "a"}, done=True)
    assert rpc["studio_stop"](chat="chat-1", pid=1)["ok"] is False, "nothing to stop"
    bob.view.announce("start", chat="chat-1", cancel=cancel)
    assert rpc["studio"]()["runs"][0]["running"]
    assert rpc["studio_stop"](chat="chat-1", pid=1)["ok"] and cancel.wait(5)
    bob.view.announce("error", chat="chat-1", summary="Stopped")
    assert not rpc["studio"]()["runs"][0]["running"] and rpc["studio_stop"](chat="chat-1")["ok"] is False
    # The next build does not see the old Stop.
    again = threading.Event()
    bob.view.announce("start", chat="chat-1", cancel=again)
    assert not again.wait(0.8)
    bob.view.announce("done", chat="chat-1")
    assert [e["phase"] for e in bob.pushed] == ["start", "error", "start", "done"]


def test_only_a_projects_own_models_are_listed_and_shown(bob, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    started: list = []
    monkeypatch.setattr(sys.modules["bob_view_test.studio"].subprocess, "Popen", lambda args, **_kw: started.append(args))
    out = Path(bob.api.local_dir("projects")) / "p1" / "out"
    out.mkdir(parents=True)
    for name in ("model.glb", "render.png", "model.stl"):
        (out / name).write_bytes(b"x")
    secret = tmp_path / "secret.glb"
    secret.write_bytes(b"x")
    assert {(f["name"], f["project"]) for f in bob.api.rpcs["studio"]()["files"]} == {("model.glb", "p1"), ("model.stl", "p1")}
    assert not bob.api.rpcs["studio_show_file"](path=str(secret))["ok"] and not started
    assert bob.api.rpcs["studio_show_file"](path=str(out / "model.glb"))["ok"] and len(started) == 1


def test_the_look_is_a_bonus(bob, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "bob_view_test.look", None)
    monkeypatch.delattr(bob, "look", raising=False)
    assert bob.api.rpcs["live_look"]()["ok"] is False
    look = type(sys)("bob_view_test.look")
    look.look = lambda view: {"ok": True, "seen": view}
    monkeypatch.setitem(sys.modules, "bob_view_test.look", look)
    monkeypatch.setattr(bob, "look", look, raising=False)
    assert bob.api.rpcs["live_look"](view={"exposure": 1}) == {"ok": True, "seen": {"exposure": 1}}


def test_the_agents_tool_names_the_item_and_brings_the_button_back(bob) -> None:
    told = json.loads(bob.api.tools["bob_live_view"](item="Hypercar"))
    assert told["item"] == "Hypercar" and not bob.pushed[-1]["show"] and bob.pushed[-1]["live"] is False
    bob.asking[0] = "chat-2"
    write_run(bob.view.feed_base("chat-2"), stem(), {"a": "a"})
    told = json.loads(bob.api.tools["bob_live_view"](item="hypercar", show=True))
    assert told["same_item_agents"] == ["Title chat-1"] and bob.pushed[-1]["show"] and bob.pushed[-1]["live"]
