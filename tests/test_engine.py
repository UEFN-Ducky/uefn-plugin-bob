"""The program is checked before it starts, and every run ends: by itself, by time, by memory or by cancel.

Python plays Bob here.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1] / "backend"


@pytest.fixture
def engine(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("bob_engine_under_test", HERE / "engine.py")
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, mod)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "_home", lambda: tmp_path / "tools" / "bob")
    yield mod
    mod.unload()


PROGRAM = b"the program"


@pytest.fixture
def packed(engine, monkeypatch, tmp_path):
    """A plugin that came with one program, in ``packed["file"]``."""
    entry = {"file": "bob.exe", "size": len(PROGRAM), "sha256": hashlib.sha256(PROGRAM).hexdigest()}
    config = {"version": "9.9", "root_option": False, "programs": {"windows-x64": entry}}
    file = tmp_path / "plugin" / "programs" / "bob.exe"
    file.parent.mkdir(parents=True)
    file.write_bytes(PROGRAM)
    monkeypatch.setattr(engine, "_config", lambda: config)
    monkeypatch.setattr(engine, "_platform", lambda: ("windows-x64", ""))
    monkeypatch.setattr(engine, "_packed", lambda entry: file)
    return {"file": file, "config": config}


def _python(engine, tmp_path, code: str, **more):
    more = {"stdin": "", "timeout_s": 60, "memory_mb": 2048, "stopped": lambda: False, **more}
    return engine._execute([sys._base_executable, "-I", "-c", code], tmp_path, **more)


# -- the program that comes with the plugin --------------------------------------------------


def test_the_plugin_comes_with_a_checked_bob_for_every_system(engine):
    rows = json.loads((HERE / "engine.json").read_text(encoding="utf-8"))["programs"].values()
    assert sorted(p.name for p in (HERE / "programs").iterdir()) == sorted(r["file"] for r in rows) and len(rows) == 5
    for row in rows:
        data = engine._packed(row).read_bytes()
        assert (len(data), hashlib.sha256(data).hexdigest()) == (row["size"], row["sha256"]), row["file"]


def test_the_first_start_takes_the_program_out_of_the_plugin(engine, packed, tmp_path):
    assert engine.status() == {"ready": True, "version": "9.9", "supported": True, "detail": ""}
    path = engine.ensure()
    assert path.read_bytes() == PROGRAM and path.is_relative_to(tmp_path / "tools")
    assert sys.platform == "win32" or path.stat().st_mode & 0o777 == 0o755
    packed["file"].unlink()
    assert engine.ensure() == path and engine.status()["ready"], "it is taken out once"


@pytest.mark.parametrize("data", [b"another one", PROGRAM + b"and more", b"cut", None])
def test_a_damaged_plugin_is_refused_and_leaves_nothing(engine, packed, tmp_path, data):
    packed["file"].unlink() if data is None else packed["file"].write_bytes(data)
    with pytest.raises(RuntimeError, match="Install the plugin again"):
        engine.ensure()
    assert not [p for p in (tmp_path / "tools").rglob("*") if p.is_file()]
    assert engine.status()["ready"] is (data == b"another one"), "its size alone can't tell"


def test_a_program_that_was_changed_on_the_disk_never_starts(engine, packed):
    path = engine.ensure()
    path.write_bytes(b"THE PROGRAM")  # as long as the right one
    assert engine.ensure().read_bytes() == PROGRAM


def test_an_update_removes_the_old_program(engine, packed):
    old = engine.ensure()
    packed["file"].write_bytes(b"newer")
    packed["config"]["programs"]["windows-x64"].update(size=5, sha256=hashlib.sha256(b"newer").hexdigest())
    assert engine.ensure().read_bytes() == b"newer" and not old.exists()


def test_another_process_that_was_first_is_no_error(engine, packed, monkeypatch):
    def taken(part, dest):  # Windows doesn't replace a program that runs
        Path(dest).write_bytes(PROGRAM)
        raise PermissionError("in use")

    monkeypatch.setattr(engine.os, "replace", taken)
    path = engine.ensure()
    assert [p.name for p in path.parent.iterdir()] == ["bob.exe"]


def test_a_run_that_was_cancelled_before_it_began(engine, packed, tmp_path):
    cancel = threading.Event()
    cancel.set()
    assert engine.run(["version"], tmp_path, cancel=cancel).stopped == "cancel"


@pytest.mark.parametrize(("system", "machine", "avx2", "key"), [
    ("win32", "AMD64", True, "windows-x64"), ("win32", "AMD64", False, "windows-noavx"),
    ("win32", "ARM64", True, "windows-noavx"), ("linux", "x86_64", True, "linux-x64"),
    ("linux", "aarch64", True, ""), ("darwin", "arm64", True, "macos-arm64"),
    ("darwin", "x86_64", True, "macos-x64"), ("darwin", "x86_64", False, ""),
])
def test_the_program_for_each_system(engine, monkeypatch, system, machine, avx2, key):
    monkeypatch.setattr(engine.sys, "platform", system)
    monkeypatch.setattr(engine.platform, "machine", lambda: machine)
    monkeypatch.setattr(engine, "_has_avx2", lambda: avx2)
    monkeypatch.setattr(engine, "_sysctl", lambda name: False)
    got, why = engine._platform()
    assert got == key and bool(why) != bool(key)
    assert not key or key in engine._config()["programs"]
    assert engine.status()["supported"] is bool(key)


# -- limits ----------------------------------------------------------------------------------


def test_a_run_gives_its_output(engine, tmp_path):
    r = _python(engine, tmp_path, "import os,sys; print(os.getcwd()); print(sys.stdin.read(), file=sys.stderr); sys.exit(3)",
                stdin="hällo")
    assert (r.code, r.stopped) == (3, "")
    assert Path(r.out.strip()).samefile(tmp_path) and r.err


def test_an_endless_script_is_stopped_by_time(engine, tmp_path):
    r = _python(engine, tmp_path, "while True: pass", timeout_s=1)
    assert (r.code, r.stopped) == (1, "time") and 1 <= r.seconds < 10


@pytest.mark.skipif(sys.platform == "darwin", reason="watched there, and Python ends by itself first")
def test_the_memory_cap_holds(engine, tmp_path):
    code = ("import os,sys\nkept=[]\ntry:\n  while True: kept.append(bytearray(8<<20))\n"
            "except MemoryError:\n  n=len(kept); del kept; print(n*8, flush=True)\n"
            "  os.write(2, b'memory allocation of 8388608 bytes failed'); os._exit(101)")
    r = _python(engine, tmp_path, code, memory_mb=300)
    assert (r.code, r.stopped) == (1, "memory")
    assert int(r.out) < 300


def test_an_error_in_a_script_is_not_called_a_memory_stop(engine, tmp_path):
    r = _python(engine, tmp_path, "import sys; sys.stderr.write('memory allocation of'); sys.exit(1)")
    assert (r.code, r.stopped) == (1, "")


def test_much_output_is_cut_and_does_not_block(engine, tmp_path):
    r = _python(engine, tmp_path, "import sys\nfor i in range(80): sys.stdout.write('x' * 100000)")
    assert r.code == 0 and len(r.out) == engine.OUTPUT_BYTES


@pytest.mark.parametrize("how", ["cancel", "unload"])
def test_cancel_and_unload_leave_no_process(engine, tmp_path, monkeypatch, how):
    started, real = [], subprocess.Popen

    def popen(*args, **kw):
        started.append(real(*args, **kw))
        return started[-1]

    monkeypatch.setattr(engine, "_config", lambda: {"root_option": False})
    monkeypatch.setattr(engine, "ensure", lambda: Path(sys._base_executable))
    monkeypatch.setattr(engine.subprocess, "Popen", popen)
    cancel, got = threading.Event(), []
    t = threading.Thread(target=lambda: got.append(
        engine.run(["-I", "-c", "while True: pass"], tmp_path, cancel=cancel)))
    t.start()
    deadline = time.monotonic() + 20
    while not started and time.monotonic() < deadline:
        time.sleep(0.01)
    cancel.set() if how == "cancel" else engine.unload()
    t.join(20)
    assert got[0].stopped == "cancel" and started[0].poll() is not None
    assert not engine._going


def test_two_renders_at_once(engine, tmp_path, monkeypatch):
    now, most, lock = 0, 0, threading.Lock()

    def execute(command, cwd, **kw):
        nonlocal now, most
        with lock:
            now += 1
            most = max(most, now)
        time.sleep(0.1)
        with lock:
            now -= 1
        return engine.Result(0, "", "", 0.1)

    monkeypatch.setattr(engine, "_config", lambda: {"root_option": False})
    monkeypatch.setattr(engine, "ensure", lambda: Path("bob"))
    monkeypatch.setattr(engine, "_execute", execute)
    for args, limit in ((["eval", "main.pipe", "--render", "out/a.PNG"], 2), (["eval", "main.pipe"], 5)):
        most = 0
        threads = [threading.Thread(target=engine.run, args=(args, tmp_path)) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert most == limit


# -- paths -----------------------------------------------------------------------------------


@pytest.mark.parametrize("script", [
    'load("C:/secret.stl")', 'load("/etc/x.stl")', "load('../x.stl')", 'load("a/../../x.stl")',
    'load("//localhost/x.stl")', r'load("\\localhost\x.stl")', r'load("\x.stl")', 'load("D:x.stl")',
    'a = "#"; load("../x.stl")', "a = \"it's\"; load('/x.stl')", 'a = "one\ntwo"; load("../x.stl")',
])
def test_paths_that_lead_out_are_refused(engine, script):
    with pytest.raises(engine.ScriptRefused, match="line [12]: "):
        engine.check_script(script)


@pytest.mark.parametrize("script", [
    'load("parts/bolt.stl")', '# see https://example.com/../x\npart("a", box(1,1,1))', "x = 1 # don't: \"//\"",
    'text3d("AC/DC 4:3")', "a = 6 // 2",
])
def test_ordinary_scripts_pass(engine, script):
    engine.check_script(script)


@pytest.mark.parametrize("root", [False, True])
def test_run_checks_the_script_wherever_it_comes_from(engine, tmp_path, monkeypatch, root):
    """Here, or by Bob itself when it knows ``--root``."""
    seen = []
    monkeypatch.setattr(engine, "_config", lambda: {"root_option": root})
    monkeypatch.setattr(engine, "ensure", lambda: Path("bob"))
    monkeypatch.setattr(engine, "_execute", lambda command, cwd, **kw: seen.append(command) or engine.Result(0, "", "", 0))
    bad = 'load("../x.stl")'
    (tmp_path / "main.pipe").write_text(bad, encoding="utf-8")
    (tmp_path / "wide.pipe").write_text(bad, encoding="utf-16")
    for args, stdin in ((["eval", "main.pipe"], ""), (["eval", "wide.pipe"], ""), (["eval", "-"], bad),
                        (["eval", "-", "--set", 'f="../x.stl"'], "f=1")):
        if root:
            engine.run(args, tmp_path, stdin=stdin)
            assert seen.pop()[-2:] == ["--root", "."]
        else:
            with pytest.raises(engine.ScriptRefused):
                engine.run(args, tmp_path, stdin=stdin)
    assert not seen


def test_with_root_bob_checks_and_whole_paths_become_relative(engine, tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(engine, "_config", lambda: {"root_option": True})
    monkeypatch.setattr(engine, "ensure", lambda: Path("bob"))
    monkeypatch.setattr(engine, "_execute", lambda command, cwd, **kw: seen.append(command) or engine.Result(0, "", "", 0))
    engine.run(["inspect", str(tmp_path / "out" / "a.glb")], tmp_path, stdin='load("../x.stl")')
    assert seen == [["bob", "inspect", "out/a.glb", "--root", "."]]
