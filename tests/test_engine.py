"""The program is checked before it starts, and every run ends: by itself, by time, by memory or by cancel.

Python plays Bob here, so nothing is downloaded.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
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
def store(engine, monkeypatch):
    """A release with one program; ``store["data"]`` is what the server sends."""
    entry = {"file": "bob.exe", "size": len(PROGRAM), "sha256": hashlib.sha256(PROGRAM).hexdigest()}
    config = {"version": "9.9", "release": "https://example.invalid/", "root_option": False,
              "programs": {"windows-x64": entry}}
    served = {"data": PROGRAM, "asked": 0, "config": config}

    def urlopen(url, timeout):
        served["asked"] += 1
        assert url == "https://example.invalid/bob.exe"
        return io.BytesIO(served["data"])

    monkeypatch.setattr(engine, "_config", lambda: config)
    monkeypatch.setattr(engine, "_platform", lambda: ("windows-x64", ""))
    monkeypatch.setattr(engine.urllib.request, "urlopen", urlopen)
    return served


def _python(engine, tmp_path, code: str, **more):
    more = {"stdin": "", "timeout_s": 60, "memory_mb": 2048, "stopped": lambda: False, **more}
    return engine._execute([sys._base_executable, "-I", "-c", code], tmp_path, **more)


# -- download --------------------------------------------------------------------------------


def test_downloads_once_and_reports(engine, store):
    assert engine.status() == {"ready": False, "version": "9.9", "supported": True, "detail": "Bob isn't downloaded yet"}
    heard = []
    path = engine.ensure(lambda text, pct: heard.append(pct))
    assert path.read_bytes() == PROGRAM and heard[-1] == 100
    assert engine.ensure() == path and store["asked"] == 1
    assert engine.status()["ready"] is True


@pytest.mark.parametrize("data", [b"another one", PROGRAM + b"and more", b"cut"])
def test_a_wrong_download_is_refused_and_leaves_nothing(engine, store, tmp_path, data):
    store["data"] = data
    with pytest.raises(RuntimeError, match="SHA-256"):
        engine.ensure()
    assert not [p for p in tmp_path.rglob("*") if p.is_file()]


def test_a_program_that_was_changed_on_the_disk_never_starts(engine, store):
    path = engine.ensure()
    path.write_bytes(b"THE PROGRAM")  # as long as the right one
    assert engine.ensure().read_bytes() == PROGRAM and store["asked"] == 2


def test_an_update_removes_the_old_program(engine, store):
    old = engine.ensure()
    store["data"] = b"newer"
    store["config"]["programs"]["windows-x64"].update(size=5, sha256=hashlib.sha256(b"newer").hexdigest())
    assert engine.ensure().read_bytes() == b"newer" and not old.exists()


def test_a_cancelled_download_leaves_nothing(engine, store, tmp_path):
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(engine.Cancelled):
        engine.ensure(cancel=cancel)
    assert engine.run(["version"], tmp_path, cancel=cancel).stopped == "cancel"
    assert not [p for p in tmp_path.rglob("*") if p.is_file()]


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
    monkeypatch.setattr(engine, "_ensure", lambda progress, stopped: Path(sys._base_executable))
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
    monkeypatch.setattr(engine, "_ensure", lambda progress, stopped: Path("bob"))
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
    monkeypatch.setattr(engine, "_ensure", lambda progress, stopped: Path("bob"))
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
    monkeypatch.setattr(engine, "_ensure", lambda progress, stopped: Path("bob"))
    monkeypatch.setattr(engine, "_execute", lambda command, cwd, **kw: seen.append(command) or engine.Result(0, "", "", 0))
    engine.run(["inspect", str(tmp_path / "out" / "a.glb")], tmp_path, stdin='load("../x.stl")')
    assert seen == [["bob", "inspect", "out/a.glb", "--root", "."]]
