"""Bob projects on a fake host: versions, undo, locks and a teammate's change."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend import projects

LAMP = "lamp = cyl(0.1, 2)\n"


class FakeData:
    def __init__(self) -> None:
        self.docs, self.blobs, self.locked, self.space = {}, {}, "", "s1"
        self.puts = []
        self.changed = lambda keys: None

    def _check(self) -> None:
        if self.locked:
            raise PermissionError(self.locked)

    def get(self, key, default=None):
        return copy.deepcopy(self.docs.get(key, default))

    def put(self, key, value):
        self._check()
        self.docs[key] = json.loads(json.dumps(value))

    def items(self, prefix=""):
        return {k: copy.deepcopy(v) for k, v in self.docs.items() if k.startswith(prefix)}

    def delete(self, key):
        self._check()
        return self.docs.pop(key, None) is not None

    def put_file(self, path, data):
        self._check()
        assert re.fullmatch(r"[a-z0-9._/-]{1,256}", path) and ".." not in path  # as the host
        self.puts.append(path)
        self.blobs[path] = data

    def files(self, prefix=""):
        return [{"path": p, "size": len(b), "sha256": hashlib.sha256(b).hexdigest()}
                for p, b in sorted(self.blobs.items()) if p.startswith(prefix)]

    def get_file(self, path):
        return self.blobs.get(path)

    def delete_file(self, path):
        self._check()
        return self.blobs.pop(path, None) is not None

    def scope(self):
        return {"kind": "shared", "spaceId": self.space}

    def on_change(self, fn):
        self.changed = fn


class FakeApi:
    """The parts of the host these modules use; an action answers expected problems as the host does."""

    plugin_id = "bob"

    def __init__(self, root: Path) -> None:
        self.root, self.data = root, FakeData()
        self.tools, self.rpc, self.ledger, self.index = {}, {}, [], {}
        self.changeset = SimpleNamespace(record=lambda **row: self.ledger.append(row))
        self.search = SimpleNamespace(upsert=lambda rid, title, text, meta=None: self.index.__setitem__(rid, (title, text)),
                                      delete=lambda rid: self.index.pop(rid, None))
        self.held, self.nodes = [], {}

    def local_dir(self, name=""):
        path = self.root / name
        path.mkdir(parents=True, exist_ok=True)
        return str(path)

    def action(self, *, name, rpc=True, **_options):
        def keep(fn):
            def run(**params):
                try:
                    return fn(**params)
                except (ValueError, PermissionError, FileNotFoundError, ConnectionError, TimeoutError) as exc:
                    return {"ok": False, "error": str(exc)}

            self.tools["bob_" + name] = run
            if rpc:
                self.rpc[name] = run
            return fn

        return keep

    def tool(self, *, name, **_options):
        return lambda fn: self.tools.__setitem__(name, fn) or fn

    def register_panel_rpc(self, name, fn):
        self.rpc[name] = fn

    def register_pipeline_node(self, name, fn):
        self.nodes[name] = fn

    def keep_alive(self, reason):
        self.held.append(reason)

    def release(self):
        self.held.clear()

    def log(self, message):
        pass

    def undo(self):
        step = self.ledger[-1]["inverse"][0]
        return self.tools[step["command"]](**step["params"])


@pytest.fixture
def api(tmp_path):
    fake = FakeApi(tmp_path)
    projects.register(fake)
    return fake


def test_a_new_script_makes_a_project_and_a_changed_one_a_version(api):
    first = projects.save_script("Street lamp", LAMP, "start", item="Old town")
    pid = first["id"]
    assert pid.startswith("street-lamp-") and api.data.docs["project." + pid]["name"] == "Street lamp"
    for height in (3, 4, 5):
        last = projects.save_script("street LAMP", LAMP.replace("2", str(height)))
    assert last["id"] == pid and projects.current_version(last) == 4
    assert projects.save_script(pid, last["script"])["versions"] == last["versions"]  # the same script again
    assert projects.listing() == [{"id": pid, "name": "Street lamp", "item": "Old town", "picture": "",
                                   "updated": last["updated"], "versions": 4}]
    assert (projects.folder(pid) / "main.pipe").read_text() == last["script"]
    assert api.index["project." + pid][1] == "Street lamp\nOld town\n" + last["script"]


def test_only_the_newest_50_versions_stay_and_numbers_go_on(api):
    for i in range(55):
        record = projects.save_script("Mug", f"mug = cyl(1, {i + 1})\n")
    assert [v["n"] for v in record["versions"]] == list(range(6, 56))


def test_big_scripts_push_out_old_versions_before_the_record_is_too_big(api):
    for i in range(8):
        record = projects.save_script("Big", f"# {i}\n" + "x" * 190_000)
    assert 1 < len(record["versions"]) < 8 and record["versions"][-1]["n"] == 8
    assert len(json.dumps(api.data.docs["project." + record["id"]])) <= projects.MAX_RECORD


def test_restore_by_number_and_undo_it(api):
    pid = projects.save_script("Mug", "a = box(1)")["id"]
    projects.save_script(pid, "a = box(2)")
    out = api.tools["bob_project_restore"](project="Mug", version=1)
    assert out["ok"] and (out["version"], out["restored"]) == (3, 1)
    assert (projects.folder(pid) / "main.pipe").read_text() == "a = box(1)"
    assert api.undo()["ok"] and projects.get(pid)["script"] == "a = box(2)"
    assert "no version '9'" in api.tools["bob_project_restore"](project=pid, version=9)["error"]


def test_undo_of_a_build_goes_back_and_undo_of_the_first_one_deletes(api):
    pid = projects.save_script("Mug", "a = box(1)")["id"]
    first = api.ledger[-1]["inverse"][0]
    assert first == {"command": "bob_project_delete", "params": {"project": pid}}
    projects.save_script(pid, "a = box(2)")
    api.undo()
    assert projects.get(pid)["script"] == "a = box(1)"


def test_rename_and_undo(api):
    pid = projects.save_script("Mug", "a = box(1)")["id"]
    assert api.tools["bob_project_rename"](project=pid, name=" Tea\n mug ")["name"] == "Tea mug"
    assert api.index["project." + pid][0] == "Tea mug"
    api.undo()
    assert projects.get("mug")["id"] == pid
    assert api.tools["bob_project_rename"](project=pid, name=" ")["ok"] is False


def test_delete_and_undo_bring_everything_back(api):
    pid = projects.save_script("Mug", "a = box(1)")["id"]
    projects.set_picture(pid, b"png")
    (projects.folder(pid) / "wood.png").write_bytes(b"wood")
    before = projects.get(pid)
    assert api.tools["bob_project_delete"](project=pid)["ok"]
    assert not api.data.docs and not api.data.blobs and not api.index
    assert api.undo()["ok"] and projects.get(pid) == before
    assert api.data.blobs == {f"pictures/{pid}.png": b"png"}
    assert (projects.folder(pid) / "wood.png").read_bytes() == b"wood"


def test_a_deleted_project_comes_back_only_where_it_was(api):
    pid = projects.save_script("Mug", "a = box(1)")["id"]
    projects.delete(pid)
    api.data.space = "s2"
    assert "another copy" in api.tools["bob_project_restore"](project=pid)["error"]
    assert not api.data.docs


def test_old_deleted_projects_and_their_folders_go(api, monkeypatch):
    monkeypatch.setattr(projects, "KEEP_DELETED", 0)
    pid = projects.save_script("Mug", "a = box(1)")["id"]
    path = projects.folder(pid)
    projects.delete(pid)
    assert not path.exists() and "kept" in api.tools["bob_project_restore"](project=pid)["error"]


def test_duplicate_copies_script_picture_and_files(api):
    pid = projects.save_script("Mug", "a = box(1)", item="Kitchen")["id"]
    projects.set_picture(pid, b"png")
    (projects.folder(pid) / "wood.png").write_bytes(b"wood")
    (projects.folder(pid) / "out" / "model.glb").write_bytes(b"glb")
    out = api.tools["bob_project_duplicate"](project="Mug")
    copied, at = projects.get(out["project"]), projects.folder(out["project"])
    assert (copied["name"], copied["item"], len(copied["versions"])) == ("Mug copy", "Kitchen", 1)
    assert api.data.blobs[copied["picture"]] == b"png" and copied["picture"] != projects.get(pid)["picture"]
    assert (at / "wood.png").read_bytes() == b"wood" and not (at / "out" / "model.glb").exists()
    api.undo()
    assert [p["id"] for p in projects.listing()] == [pid]


def test_a_teammates_change_reaches_the_folder_and_the_search(api):
    pid = projects.save_script("Mug", "a = box(1)")["id"]
    doc = api.data.docs["project." + pid]
    doc["script"] = "a = box(7)"
    # Merged by id: both PCs made a version 2, and the older one comes last.
    doc["versions"] += [{"id": "bb", "n": 2, "at": doc["updated"] + 9, "note": "", "script": "a = box(7)"},
                        {"id": "aa", "n": 2, "at": doc["updated"] + 5, "note": "", "script": "a = box(6)"}]
    api.data.changed(["project." + pid, "pictures/x.png"])
    assert (projects.folder(pid) / "main.pipe").read_text() == "a = box(7)"
    assert api.index["project." + pid][1].endswith("a = box(7)")
    assert projects.get(pid)["versions"][-1]["id"] == "bb"
    assert projects.save_script(pid, "a = box(8)")["versions"][-1]["n"] == 3
    del api.data.docs["project." + pid]
    api.data.changed(["project." + pid])
    assert not api.index


SIGN = 'sign = box(1) | mat("m", texture="parts/logo.png")\n'


@pytest.fixture
def pcs(tmp_path):
    """Two PCs of one team. ``on(pc)`` works there, ``sync(a, b)`` brings all of a's data to b."""
    a, b = FakeApi(tmp_path / "a"), FakeApi(tmp_path / "b")

    def on(pc):
        projects.register(pc)
        return pc

    def sync(here, there):
        there.data.docs, there.data.blobs = copy.deepcopy(here.data.docs), dict(here.data.blobs)

    return SimpleNamespace(a=a, b=b, on=on, sync=sync)


def put(folder, name, data, at=None):
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    if at:
        os.utime(path, (at, at))
    return path


def test_a_teammates_build_finds_the_files_the_script_names(pcs):
    pcs.on(pcs.a)
    script = SIGN + 'b = load("Big Räder_-1.GLTF")\nc = load(\'./x_y.stl\') # "note.png"\nd = "gone.png"\n'
    pid = projects.save_script("Old sign", script)["id"]
    here = projects.folder(pid)
    files = {"parts/logo.png": b"logo", "x_y.stl": b"stl", "wheel 1.bin": b"bin",
             "Big Räder_-1.GLTF": json.dumps({"buffers": [{"uri": "wheel%201.bin"}, {"uri": "data:,x"}, {"uri": "../a.bin"}]}).encode()}
    for name, data in {**files, "note.png": b"not named", "other.png": b"not named"}.items():
        put(here, name, data)
    assert projects.prepare(pid) == (here, [])
    assert pcs.a.data.blobs[f"files/{pid}/parts/logo.png"] == b"logo" and len(pcs.a.data.blobs) == 4
    done = len(pcs.a.data.puts)
    projects.prepare(pid)
    assert len(pcs.a.data.puts) == done  # nothing changed, nothing sent

    pcs.sync(pcs.a, pcs.b)
    pcs.on(pcs.b)
    there = projects.folder(pid)
    assert there != here and {n: (there / n).read_bytes() for n in files} == files
    assert projects.prepare(pid)[1] == [] and pcs.b.data.puts == []
    # Changed there, and back: the older one here is replaced, nothing else appears.
    put(there, "parts/logo.png", b"new logo")
    projects.prepare(pid)
    pcs.sync(pcs.b, pcs.a)
    pcs.on(pcs.a)
    assert (projects.folder(pid) / "parts/logo.png").read_bytes() == b"new logo"
    assert [p.name for p in (here / "parts").iterdir()] == ["logo.png"]


@pytest.mark.parametrize("mine_is_newer", [True, False])
def test_a_file_changed_on_both_pcs_keeps_both(pcs, mine_is_newer):
    pcs.on(pcs.a)
    pid = projects.save_script("Old sign", SIGN)["id"]
    put(projects.folder(pid), "parts/logo.png", b"first")
    projects.prepare(pid)
    pcs.sync(pcs.a, pcs.b)
    pcs.on(pcs.b)
    put(projects.folder(pid), "parts/logo.png", b"theirs")
    projects.prepare(pid)
    times = pcs.b.data.docs["project." + pid]["files"]
    times[0]["at"] += -10_000_000 if mine_is_newer else 10_000_000
    pcs.on(pcs.a)
    here = put(projects.folder(pid), "parts/logo.png", b"mine")
    pcs.sync(pcs.b, pcs.a)
    notes = projects.prepare(pid)[1]
    winner, loser = (b"mine", b"theirs") if mine_is_newer else (b"theirs", b"mine")
    other = next(here.parent.glob("logo.other-*.png"))
    assert here.read_bytes() == winner and other.read_bytes() == loser
    assert len(notes) == 1 and other.name in notes[0]
    assert pcs.a.data.blobs == {f"files/{pid}/parts/logo.png": winner}
    assert projects.prepare(pid)[1] == [] and len(list(here.parent.iterdir())) == 2


def test_bad_paths_from_a_teammate_write_nothing(pcs, tmp_path):
    pcs.on(pcs.a)
    pid = projects.save_script("Old sign", SIGN)["id"]
    root = projects.folder(pid)
    before = sorted(p for p in tmp_path.rglob("*"))
    for bad in ("../evil.png", "a/../../evil.png", "/evil.png", "C:/evil.png", "c:evil.png", "\\\\server\\x.png", "a\\..\\evil.png",
                "out/model.glb", "OUT/model.glb", "out./model.glb", "main.pipe", "run.exe", "a//b.png", "nul.png", "x.png:y.png",
                "x.png ", "out~1/a.png", ".git/a.png", "a\0.png"):
        key = "".join(c if re.fullmatch(r"[a-z0-9]", c) else f"_-{ord(c):02x}" for c in bad)
        pcs.a.data.blobs[f"files/{pid}/{key}"] = b"evil"
        assert projects._from_key(key) == bad and projects._local(root, bad) is None
    assert projects.folder(pid) == root and sorted(tmp_path.rglob("*")) == before
    assert projects.delete(pid)["ok"] and pcs.a.undo()["ok"]
    assert not pcs.a.data.blobs and not list(tmp_path.rglob("evil*"))


def test_a_script_never_shares_what_is_outside_or_made(pcs, tmp_path):
    pcs.on(pcs.a)
    put(tmp_path, "secret.png", b"secret")
    script = f'a = "{(tmp_path / "secret.png").as_posix()}"\nb = "../../../secret.png"\nc = "out/model.glb"\nd = "main.pipe"\n'
    pid = projects.save_script("Old sign", script)["id"]
    put(projects.folder(pid), "out/model.glb", b"glb")
    assert projects.prepare(pid)[1] == [] and not pcs.a.data.blobs


def test_a_link_out_of_the_folder_is_not_followed(pcs, tmp_path):
    pcs.on(pcs.a)
    put(tmp_path, "secret/logo.png", b"secret")
    pid = projects.save_script("Old sign", SIGN)["id"]
    try:
        (projects.folder(pid) / "parts").symlink_to(tmp_path / "secret", target_is_directory=True)
    except OSError:
        pytest.skip("this account can't make links")
    assert projects.prepare(pid)[1] == [] and not pcs.a.data.blobs


def test_too_big_locked_and_late_files_are_told(pcs, monkeypatch):
    pcs.on(pcs.a)
    pid = projects.save_script("Old sign", SIGN + 'b = load("b.stl")\n')["id"]
    root = projects.folder(pid)
    put(root, "parts/logo.png", b"x" * 50)
    put(root, "b.stl", b"b")
    monkeypatch.setattr(projects, "MAX_FILE", 40)
    notes = projects.prepare(pid)[1]
    assert len(notes) == 1 and notes[0].startswith("Teammates won't have parts/logo.png: it is over")
    assert list(pcs.a.data.blobs) == [f"files/{pid}/b.stl"]
    put(root, "b.stl", b"changed")
    pcs.a.data.locked = "b.stl is locked by Ana."
    assert "Teammates won't have b.stl: b.stl is locked by Ana." in projects.prepare(pid)[1]
    pcs.a.data.locked = ""
    pcs.sync(pcs.a, pcs.b)
    pcs.on(pcs.b)
    monkeypatch.setattr(pcs.b.data, "get_file", lambda path: None)
    assert projects.prepare(pid)[1] == ["b.stl hasn't arrived from the team yet."]


def test_duplicate_delete_and_undo_take_the_shared_files_along(pcs):
    pcs.on(pcs.a)
    pid = projects.save_script("Old sign", SIGN)["id"]
    put(projects.folder(pid), "parts/logo.png", b"logo")
    projects.prepare(pid)
    pcs.sync(pcs.a, pcs.b)
    pcs.on(pcs.b)  # never built here, so its folder is empty
    copied = projects.duplicate(pid)["project"]
    assert pcs.b.data.blobs[f"files/{copied}/parts/logo.png"] == b"logo"
    projects.delete(copied)
    before, blobs = projects.get(pid), dict(pcs.b.data.blobs)
    projects.delete(pid)
    assert not pcs.b.data.blobs and not pcs.b.data.docs
    pcs.b.undo()
    assert projects.get(pid) == before and pcs.b.data.blobs == blobs


def test_a_locked_project_says_so_and_stays(api):
    pid = projects.save_script("Mug", "a = box(1)")["id"]
    api.data.locked = "Mug is locked by Ana."
    for name, params in (("rename", {"name": "Cup"}), ("duplicate", {}), ("delete", {})):
        assert api.tools["bob_project_" + name](project=pid, **params) == {"ok": False, "error": "Mug is locked by Ana."}
    api.data.locked = ""
    assert projects.get(pid)["name"] == "Mug" and len(projects.listing()) == 1
    assert "kept" in api.tools["bob_project_restore"](project="other-1")["error"]


def test_ids_are_never_paths(api, tmp_path):
    outside = tmp_path / "secret"
    outside.mkdir()
    for bad in ("../secret", "..", "/etc", "C:\\x", "", "a/b"):
        with pytest.raises(ValueError):
            projects.folder(bad)
        assert api.tools["bob_project_restore"](project=bad)["ok"] is False
    api.data.docs["project.x"] = {"name": "X", "script": "a = box(1)", "picture": "../../secret.png"}
    assert projects.get("x")["picture"] == "" and projects.folder("x").parent == tmp_path / "projects"


def test_two_projects_with_one_name_ask_for_the_id(api):
    projects.save_script("Mug", "a = box(1)")
    api.tools["bob_project_duplicate"](project="Mug", name="mug")
    assert "Give the id" in api.tools["bob_project"](project="MUG")["error"]


def test_agents_get_versions_without_scripts_and_the_panel_with(api):
    pid = projects.save_script("Mug", "a = box(1)")["id"]
    out = api.tools["bob_project"](project=pid)
    assert "script" not in out["project"]["versions"][0] and out["folder"].endswith(pid)
    assert api.tools["bob_project"](project=pid, version="1")["version"]["script"] == "a = box(1)"
    assert api.rpc["project"](project=pid)["project"]["versions"][0]["script"] == "a = box(1)"
    assert api.rpc["project"](project="nope")["ok"] is False
