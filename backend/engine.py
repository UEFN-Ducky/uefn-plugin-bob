"""Bob's program: downloaded once, checked by SHA-256, and run with limits.

``engine.json`` names the version and, per platform, file, URL, size and SHA-256. Nothing else is
ever started. A script never gets more than its project folder, its time and its memory.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BUILD_S = 60
RENDER_S = 900
MEMORY_MB = 4096

OUTPUT_BYTES = 2 * 1024 * 1024  # kept of each stream; the rest is read and dropped
_PICTURE = re.compile(r"(?:.*\.)?(?:png|gif|y4m)", re.IGNORECASE | re.DOTALL)

_renders = threading.BoundedSemaphore(2)
_install = threading.Lock()
_going: set[threading.Event] = set()  # one per run or download; setting it ends that one
_going_lock = threading.Lock()


class Cancelled(RuntimeError):
    """The person cancelled the download."""


class ScriptRefused(RuntimeError):
    """The script names a file outside its project folder."""


@dataclass
class Result:
    code: int
    out: str
    err: str
    seconds: float
    stopped: str = ""  # "time", "memory" or "cancel" when Bob did not end by itself


# -- which program ---------------------------------------------------------------------------


def _config() -> dict[str, Any]:
    return json.loads(Path(__file__).with_name("engine.json").read_text(encoding="utf-8"))


def _home() -> Path:
    try:
        from backend.plugin_api import paths
    except ImportError:  # app older than backend.plugin_api
        from backend.sandbox import paths

    return paths.tools_root().parent / "bob"


def _has_avx2() -> bool:
    if sys.platform == "win32":
        import ctypes

        return bool(ctypes.WinDLL("kernel32").IsProcessorFeaturePresent(40))  # PF_AVX2_INSTRUCTIONS_AVAILABLE
    if sys.platform == "darwin":
        return _sysctl("hw.optional.avx2_0")
    return True  # Linux has one program, for every processor


def _sysctl(name: str) -> bool:
    try:
        return subprocess.run(["/usr/sbin/sysctl", "-n", name], capture_output=True, stdin=subprocess.DEVNULL,
                              timeout=10).stdout.strip() == b"1"
    except (OSError, subprocess.TimeoutExpired):
        return False


def _platform() -> tuple[str, str]:
    """(key in ``programs``, "") or ("", why there is none)."""
    arm = platform.machine().lower() in ("arm64", "aarch64")
    if sys.platform == "win32":
        return ("windows-noavx" if arm or not _has_avx2() else "windows-x64"), ""
    if sys.platform == "darwin":
        # A Python for Intel on Apple Silicon calls the machine x86_64.
        if arm or _sysctl("hw.optional.arm64"):
            return "macos-arm64", ""
        return ("macos-x64", "") if _has_avx2() else ("", "Bob needs a Mac with AVX2 (from 2013 on)")
    if sys.platform.startswith("linux"):
        return ("", "Bob isn't available for Linux on ARM") if arm else ("linux-x64", "")
    return "", "Bob isn't available for this system"


def _program(config: dict[str, Any]) -> tuple[dict[str, Any], Path]:
    key, why = _platform()
    if not key:
        raise RuntimeError(why)
    entry = config["programs"][key]
    # The hash is in the path, so an update never replaces a program that is running.
    return entry, _home() / entry["sha256"][:16] / entry["file"]


def status() -> dict[str, Any]:
    """{ready, version, supported, detail}. Cheap: never downloads, never starts Bob."""
    config = _config()
    row = {"ready": False, "version": config["version"], "supported": False, "detail": ""}
    try:
        entry, path = _program(config)
    except RuntimeError as exc:
        return {**row, "detail": str(exc)}
    try:
        ready = path.stat().st_size == entry["size"]
    except OSError:
        ready = False
    return {**row, "supported": True, "ready": ready, "detail": "" if ready else "Bob isn't downloaded yet"}


# -- download --------------------------------------------------------------------------------


@contextmanager
def _until(cancel: threading.Event | None) -> Iterator[Callable[[], bool]]:
    """Gives a check that is true once ``cancel`` is set or the plugin unloads."""
    mine = threading.Event()
    with _going_lock:
        _going.add(mine)
    try:
        yield lambda: mine.is_set() or (cancel is not None and cancel.is_set())
    finally:
        with _going_lock:
            _going.discard(mine)


def _is_program(path: Path, sha256: str) -> bool:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest() == sha256
    except OSError:
        return False


def _fetch(url: str, dest: Path, entry: dict[str, Any], progress: Callable[[str, float | None], None] | None,
           stopped: Callable[[], bool]) -> None:
    if not url.startswith("https://"):
        raise RuntimeError("Bob is only downloaded over https")
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(f"{dest.name}.{os.getpid()}.part")
    size, got, digest = entry["size"], 0, hashlib.sha256()
    try:
        with urllib.request.urlopen(url, timeout=60) as resp, open(part, "wb") as out:  # noqa: S310 - https only
            while got <= size:
                if stopped():
                    raise Cancelled("The download of Bob was cancelled")
                chunk = resp.read(64 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                digest.update(chunk)
                got += len(chunk)
                if progress:
                    progress("Downloading Bob", min(100.0, 100 * got / size))
        if got != size or digest.hexdigest() != entry["sha256"]:
            raise RuntimeError("The download of Bob didn't match its published SHA-256, so it was thrown away")
        part.chmod(0o755)
        os.replace(part, dest)
    finally:
        part.unlink(missing_ok=True)


def _ensure(progress: Callable[[str, float | None], None] | None, stopped: Callable[[], bool]) -> Path:
    config = _config()
    entry, path = _program(config)
    with _install:
        # A millisecond for 1.3 MB, so it is checked before every start and not only the first.
        if not _is_program(path, entry["sha256"]):
            _fetch(config["release"] + entry["file"], path, entry, progress, stopped)
            for old in path.parent.parent.iterdir():
                if old != path.parent:
                    shutil.rmtree(old, ignore_errors=True)
    return path


def ensure(progress: Callable[[str, float | None], None] | None = None, cancel: threading.Event | None = None) -> Path:
    """The checked program, downloaded first when it is missing."""
    with _until(cancel) as stopped:
        return _ensure(progress, stopped)


# -- what a script may name ------------------------------------------------------------------

# As Bob reads it (lex in lang.rt): no escapes, a string may hold line ends, # counts outside of one.
_TOKENS = re.compile(r"#[^\n]*|\"([^\"]*)\"|'([^']*)'")
_OUTSIDE = re.compile(r"^[/\\]|^[A-Za-z]:|\.\.|//|\\\\")


def check_script(text: str) -> None:
    """Refuses a script with a string that could lead out of the project folder.

    Only for a Bob without ``--root``: a path that a script puts together gets past this."""
    for m in _TOKENS.finditer(text):
        s = m[1] if m[1] is not None else m[2]
        if s is not None and _OUTSIDE.search(s):
            line = text.count("\n", 0, m.start()) + 1
            raise ScriptRefused(f"line {line}: {s[:200]!r} could lead outside the project folder. "
                                "Use the name of a file inside it, without '..', '//' or a drive")


def _decode(data: bytes) -> str:
    return data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", errors="replace")


def _check_args(args: list[str], cwd: Path, stdin: str) -> None:
    check_script(stdin)
    for before, a in zip(["", *args], args):
        if before in ("--set", "--variant"):
            check_script(a)
        elif a.lower().endswith(".pipe") and (cwd / a).is_file():
            check_script(_decode((cwd / a).read_bytes()))


# -- limits ----------------------------------------------------------------------------------

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class _Extended(ctypes.Structure):
        _fields_ = [("Basic", _Basic), ("IoInfo", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.CreateJobObjectW.restype = wintypes.HANDLE
    _k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    _k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    _k32.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                               ctypes.c_void_p]
    _k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _ntdll = ctypes.WinDLL("ntdll")
    _ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]

    # Suspended until it is in its job; below normal priority; no window.
    _FLAGS = 0x4 | subprocess.BELOW_NORMAL_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW

    class _Cage:
        """A job that holds the memory cap and dies with Ducky: Windows closes the handle then."""

        def __init__(self, proc: subprocess.Popen, memory_mb: int) -> None:
            self.limit = memory_mb * 1024 * 1024
            self.job = _k32.CreateJobObjectW(None, None)
            if not self.job:
                raise ctypes.WinError(ctypes.get_last_error())
            info = _Extended()
            # One process, a memory cap, no crash window, kill on close.
            info.Basic.LimitFlags = 0x8 | 0x100 | 0x400 | 0x2000
            info.Basic.ActiveProcessLimit = 1
            info.ProcessMemoryLimit = self.limit
            handle = int(proc._handle)  # type: ignore[attr-defined]
            if not (_k32.SetInformationJobObject(self.job, 9, ctypes.byref(info), ctypes.sizeof(info))
                    and _k32.AssignProcessToJobObject(self.job, handle)):
                error = ctypes.WinError(ctypes.get_last_error())
                self.close()
                raise error
            if _ntdll.NtResumeProcess(handle):
                self.close()
                raise OSError("Windows didn't let Bob start")

        def over(self) -> bool:
            return False  # Windows refuses the memory itself

        def full(self) -> bool:
            info = _Extended()
            _k32.QueryInformationJobObject(self.job, 9, ctypes.byref(info), ctypes.sizeof(info), None)
            return info.PeakProcessMemoryUsed >= 0.9 * self.limit

        def close(self) -> None:
            _k32.CloseHandle(self.job)

else:
    _FLAGS = 0

    class _Cage:
        """The memory cap: the system's on Linux; macOS has none that works, so it is watched there."""

        def __init__(self, proc: subprocess.Popen, memory_mb: int) -> None:
            self.pid, self.limit, self.next, self.hit = proc.pid, memory_mb * 1024 * 1024, 0.0, False
            try:
                os.setpriority(os.PRIO_PROCESS, proc.pid, 10)
                if sys.platform.startswith("linux"):
                    import resource

                    # From outside: preexec_fn can hang in a program with threads.
                    resource.prlimit(proc.pid, resource.RLIMIT_AS, (self.limit, self.limit))
            except ProcessLookupError:
                pass  # already done

        def over(self) -> bool:
            if sys.platform == "darwin" and time.monotonic() >= self.next:
                self.next = time.monotonic() + 0.3
                try:
                    kb = subprocess.run(["/bin/ps", "-o", "rss=", "-p", str(self.pid)], capture_output=True,
                                        stdin=subprocess.DEVNULL, timeout=5).stdout.strip()
                    self.hit = int(kb or 0) * 1024 > self.limit
                except (OSError, ValueError, subprocess.TimeoutExpired):
                    pass
            return self.hit

        def full(self) -> bool:
            return self.hit

        def close(self) -> None:
            pass


def _read(stream: Any, into: bytearray) -> None:
    """Keeps the start of what comes and reads on, so that Bob never waits at a full pipe."""
    with stream:
        while chunk := stream.read1(65536):
            into += chunk[:max(0, OUTPUT_BYTES - len(into))]


def _write(stream: Any, data: bytes) -> None:
    try:
        with stream:
            stream.write(data)
    except OSError:
        pass  # Bob ended before it had read all


def _execute(command: list[str], cwd: Path, *, stdin: str, timeout_s: float, memory_mb: int,
             stopped: Callable[[], bool]) -> Result:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("BOB_")}
    start = time.monotonic()
    proc = subprocess.Popen(command, cwd=str(cwd), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            stdin=subprocess.PIPE if stdin else subprocess.DEVNULL, creationflags=_FLAGS)
    try:
        cage = _Cage(proc, memory_mb)
    except BaseException:
        proc.kill()
        proc.communicate()
        raise
    out, err, why = bytearray(), bytearray(), ""
    threads = [threading.Thread(target=_read, args=(proc.stdout, out), daemon=True),
               threading.Thread(target=_read, args=(proc.stderr, err), daemon=True)]
    if stdin:
        threads.append(threading.Thread(target=_write, args=(proc.stdin, stdin.encode("utf-8")), daemon=True))
    try:
        for t in threads:
            t.start()
        while True:
            try:
                proc.wait(timeout=0.1)
                break
            except subprocess.TimeoutExpired:
                pass
            why = ("cancel" if stopped() else "time" if time.monotonic() - start >= timeout_s
                   else "memory" if cage.over() else "")
            if why:
                break
        if why:
            proc.kill()
            proc.wait()
        for t in threads:
            t.join(timeout=10)
        # Rust says so when it gets no memory, and ends with a crash code (1 is an error in the script).
        if not why and proc.returncode not in (0, 1) and (b"memory allocation of" in err or cage.full()):
            why = "memory"
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        cage.close()
    return Result(1 if why else proc.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace"),
                  round(time.monotonic() - start, 3), why)


def _inside(arg: str, cwd: Path) -> str:
    """A whole path into the project folder as one from it: with ``--root`` Bob reads no others."""
    if not os.path.isabs(arg):
        return arg
    try:
        return Path(arg).relative_to(cwd).as_posix()
    except ValueError:
        return arg


def run(args: list[str], cwd: Path, *, stdin: str = "", timeout_s: float = BUILD_S, memory_mb: int = MEMORY_MB,
        cancel: threading.Event | None = None) -> Result:
    """Runs Bob in ``cwd``, which is also the only folder its script may read (``--root``).

    Raises ``ScriptRefused`` for a script that names a file elsewhere, while Bob can't refuse it itself."""
    cwd = Path(cwd)
    args = [_inside(str(a), cwd) for a in args]
    if _config().get("root_option"):
        args += ["--root", "."]
    else:
        _check_args(args, cwd, stdin)
    draws = bool(args) and (args[0] == "render" or any(_PICTURE.fullmatch(a) for a in args))
    with _until(cancel) as stopped:
        try:
            program = _ensure(None, stopped)
        except Cancelled:
            return Result(1, "", "", 0.0, "cancel")
        while draws and not _renders.acquire(timeout=0.1):
            if stopped():
                return Result(1, "", "", 0.0, "cancel")
        try:
            if stopped():
                return Result(1, "", "", 0.0, "cancel")
            return _execute([str(program), *args], cwd, stdin=stdin, timeout_s=timeout_s, memory_mb=memory_mb,
                            stopped=stopped)
        finally:
            if draws:
                _renders.release()


def unload() -> None:
    """Ends every run that is still going."""
    with _going_lock:
        for event in _going:
            event.set()
    deadline = time.monotonic() + 5
    while _going and time.monotonic() < deadline:
        time.sleep(0.02)
