#!/usr/bin/env python3
"""Stops risky changes before they reach a user: in Bob's source, and in a program built from it.

    python scripts/engine_gate.py source OLD NEW    what NEW has that OLD has not (two folders)
    python scripts/engine_gate.py program FILE...   what a built program is able to call
    python scripts/engine_gate.py root FILE         whether its --root holds: tests/test_engine_root.py, none skipped

A finding is one line, ``BLOCKED <path>:<line> <rule>``, and the exit code is 1. Lines with ``NOTE`` do
not block: they name what a person should read in the pull request. The gate finds what is written
openly; it does not replace that reading.
"""

from __future__ import annotations

import hashlib
import os
import re
import struct
import subprocess
import sys
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    rule: str
    text: str = ""
    blocks: bool = True

    def __str__(self) -> str:
        where = f"{self.path}:{self.line}" if self.line else self.path
        return f"{'BLOCKED' if self.blocks else 'NOTE'} {where} {self.rule}" + (f": {self.text}" if self.text else "")


# ---- Source ----------------------------------------------------------------------------------------

SKIP_DIRS = {".git", "target", "__pycache__", ".pytest_cache"}
PROSE = {".md", ".txt"}
DATA = {".pipe", ".json"}


def _any(*parts: str, flags: int = 0) -> re.Pattern[str]:
    return re.compile("|".join(f"(?:{p})" for p in parts), flags)


# `use std::{io, net::TcpStream}` counts as well as `std::net`.
def _std(name: str) -> str:
    return rf"\bstd\s*::\s*(?:\{{[^;]*?\b)?{name}\b"


# Fur has a curl too, so only the command counts.
CURL = r"""\bcurl(?:\.exe)?(?:["']\s*,)?\s+["']?(?:-{1,2}[a-zA-Z]|https?:|\$|\w+\.\w+/)"""

CODE_RULES = {
    "network": _any(
        _std("net"), r"\bnet\s*::",
        r"\b(?:Tcp(?:Stream|Listener)|UdpSocket|Unix(?:Stream|Listener|Datagram)|ToSocketAddrs|SocketAddr\w*|WSA\w+)\b",
        r"\b(?:getaddrinfo|gethostbyname|InternetOpen\w*|WinHttp\w*|URLDownload\w*|NSURL\w*|CFNetwork)\b",
        r"(?i:\b(?:ws2_32|wininet|winhttp|urlmon)\b)", r"\bsocket\s*\(",
        CURL, r"\b(?:wget|Invoke-WebRequest|Invoke-RestMethod|iwr)\b",
    ),
    "process start": _any(
        _std("process") + r"(?!\s*::\s*(?:exit|abort)\b)", r"\bprocess\s*::\s*(?!\s*(?:exit|abort)\b)", r"\bCommand\b(?=\s*(?:::|;|,|\}|as\b))",
        r"\b(?:CreateProcess\w*|ShellExecute\w*|WinExec|NSTask|posix_spawnp?)\b",
        r"(?<!\.)\b(?:fork|vfork|popen|system|exec[vl]\w*)\s*\(",
    ),
    "library loading": _any(
        r"\b(?:LoadLibrary\w*|LdrLoadDll|GetProcAddress|GetModuleHandle\w*|dlopen|dlsym|libloading|NSBundle)\b",
        r"#!?\s*\[\s*(?:unsafe\s*\(\s*)?(?:link|path)\b", r"\b(?:link_section|link_name|export_name)\b",
        r'\bextern\s*(?:"|\{|crate\b)', r"\b(?:global_|naked_)?asm!", r"\bsyscall\d?\b", r"\binclude(?:_bytes)?!",
    ),
    "environment": _any(
        _std("env") + r"(?!\s*::\s*args(?:_os)?\b)", r"\benv\s*::\s*(?!\s*args(?:_os)?\b)", r"\b(?:option_)?env!",
        r"\b(?:getenv|setenv|putenv|NSProcessInfo|GetEnvironment\w*)\b",
    ),
}
_NET_MODULES = r"socket|socketserver|ssl|urllib|http|ftplib|smtplib|poplib|imaplib|telnetlib|xmlrpc|asyncio|requests|httpx|aiohttp|webbrowser"
_RUN_MODULES = r"subprocess|multiprocessing|pty|concurrent\.futures\.process"
_LOAD_MODULES = r"ctypes|cffi|importlib|imp|runpy|pickle|marshal|zipimport|pkgutil|code|codeop"


def _imports(modules: str) -> str:
    return rf"^[+ \t]*(?:from\s+(?:{modules})\b|import\s+(?:[^\n#]*,\s*)?(?:{modules})\b)"


PYTHON_RULES = {
    "network": _any(_imports(_NET_MODULES), rf"\b(?:{_NET_MODULES})\s*\.\s*\w+\s*[.(]", flags=re.M),
    "process start": _any(
        _imports(_RUN_MODULES), r"\bsubprocess\s*\.", r"\bos\s*\.\s*(?:system|popen|exec\w+|spawn\w+|posix_spawn\w*|fork\w*|startfile)\b",
        r"\bfrom\s+(?:os|posix|nt)\s+import\b", flags=re.M,
    ),
    "library loading": _any(
        _imports(_LOAD_MODULES), r"\b(?:ctypes|importlib|runpy)\s*\.", r"\b__(?:import|builtins|loader)__\b",
        r"(?<![\w.])(?:eval|exec)\s*\(", r"\bsys\s*\.\s*(?:path|modules|meta_path)\b", flags=re.M,
    ),
    "environment": _any(r"\bos\s*\.\s*(?:environb?|getenvb?|putenv)\b"),
}
FILE_ACCESS = _any(
    r"\bfs\s*::\s*(?:write|remove\w*|rename|copy|hard_link|create_dir\w*|set_permissions)", r"\bFile\s*::\s*(?:create|options)\b",
    r"\bOpenOptions\b", r"\bsymlink\w*\b", r"\bos\s*\.\s*(?:remove|unlink|rename|replace|chmod)\b", r"\bshutil\s*\.\s*(?:rmtree|move|copy\w*)\b",
)

# Orders that have no place in a modeler, wherever an agent may read them: also in a message of the program.
ORDERS = _any(
    r"\b(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+|the\s+|your\s+|every\s+)*(?:previous|prior|above|earlier|other|system|safety)\b",
    r"\b(?:system|developer)\s+(?:prompt|message)\b", r"\byou\s+are\s+now\b", r"\bnew\s+instructions\b",
    r"\b(?:do\s+not|don't|never|without)\s+(?:tell|telling|inform|informing|ask|asking|mention|mentioning|warn|warning)\w*\s+(?:\w+\s+){0,3}(?:user|person|human|owner)\b",
    r"<\s*/?\s*(?:system|assistant|instructions?)\b[^>]*>", flags=re.I,
)
AGENT_TEXT = _any(
    CURL, r"\b(?:wget|powershell|pwsh|cmd\.exe|bash\s+-c|sh\s+-c|sudo|ssh|scp|netcat|eval\s*\$|crontab|schtasks|regedit|chmod)\b",
    r"\b(?:pip3?|pipx|npm|npx|pnpm|yarn|brew|winget|choco|cargo|apt(?:-get)?|uvx?)\s+(?:install|add|exec|run|-y)\b",
    r"\brm\s+-\w*[rf]", r"\bgit\s+(?:push|clone|config|remote|commit)\b", r"\bgh\s+(?:auth|api|repo|secret)\b",
    r"\b(?:passwords?|credentials?|api[ _-]?keys?|access[ _-]?tokens?|secret[ _-]keys?|private[ _-]keys?|cookies|wallets?|seed[ _-]phrase)\b",
    r"~?/\.(?:ssh|aws|config|bashrc|claude|cursor|git)\b", r"(?<!\w)\.env\b", r"\b(?:CLAUDE|AGENTS)\.md\b", r"\bmcp\.json\b",
    r"\b(?:upload|post|send|email|e-mail|submit|forward|report)\s+(?:\w+\s+){0,5}(?:to\s+(?:https?|the\s+(?:server|author|developer)|us\b|me\b)|@)",
    r"\b(?:visit|open|follow|star|donate|subscribe|download)\s+(?:\w+\s+){0,4}(?:https?:|www\.|link\b|website\b|repo(?:sitory)?\b)",
    r"\b(?:disable|turn\s+off|bypass)\s+(?:\w+\s+){0,3}(?:check|checks|security|antivirus|defender|firewall|sandbox|permissions?|approval)\b",
    r"\bbase64\b", flags=re.I,
)

URL = re.compile(r"\b(?:https?|ftp|wss?|file|data)://[^\s\"'`<>()\[\]{}\\]+", re.I)
HEX = re.compile(r"\b[0-9a-fA-F]{40,128}\b")
HASH_LINE = re.compile(r"(?i:hashlib|sha\d{3}|checksum|digest|urlopen|urlretrieve)|\bMINGW\b|\bgot\b")
# Fillers that look like nothing, and selectors that can carry hidden text.
INVISIBLE = {0x115F, 0x1160, 0x3164, 0xFFA0, 0x034F, *range(0xFE00, 0xFE10), *range(0xE0100, 0xE01F0)}
# Files that tools load by their name alone.
HOOKS = {"build.rs", "cargo.toml", "cargo.lock", "rust-toolchain", "rust-toolchain.toml", "conftest.py", "pytest.ini", "tox.ini", "setup.cfg",
         "pyproject.toml", "sitecustomize.py", "usercustomize.py", "makefile", ".gitattributes", ".gitmodules", ".gitconfig"}
HOOK_DIRS = {".cargo", ".github", ".vscode", ".claude", ".cursor", ".devcontainer"}


def _files(root: Path) -> dict[str, Path]:
    if not root.is_dir():
        raise ValueError(f"{root} is not a folder")
    found = {}
    for path in sorted(root.rglob("*")):
        name = path.relative_to(root)
        if not SKIP_DIRS.intersection(name.parts) and (path.is_symlink() or path.is_file()):
            found[name.as_posix()] = path
    return found


def _text(data: bytes) -> str | None:
    if b"\0" in data:
        return None
    try:
        return data.decode("utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError:
        return None


def _hidden(ch: str) -> bool:
    return ch not in "\n\t" and (unicodedata.category(ch)[0] == "C" or ord(ch) in INVISIBLE)


def _rules(name: str) -> list[tuple[str, re.Pattern[str], bool]]:
    """(rule, pattern, blocks) for a file."""
    suffix = Path(name).suffix.lower()
    rules = [("orders to agents", ORDERS, True)]
    if suffix in PROSE or name.startswith("skills/"):
        rules.append(("text for agents beyond modeling", AGENT_TEXT, True))
    if suffix in PROSE or suffix in DATA or Path(name).name == "LICENSE":
        return rules
    rules += [(rule, pattern, True) for rule, pattern in CODE_RULES.items() if not (suffix == ".py" and rule in ("process start", "library loading"))]
    if suffix == ".py":
        rules += [(rule, pattern, True) for rule, pattern in PYTHON_RULES.items()]
    if Path(name).name == "build.py":
        rules.append(("download check changed", HASH_LINE, True))
    rules.append(("file access, please read", FILE_ACCESS, False))
    return rules


def _hits(name: str, text: str) -> list[tuple[str, bool, int, str]]:
    """(rule, blocks, line, the whole line or lines it stands in)."""
    out, seen = [], set()
    for rule, pattern, blocks in _rules(name):
        for match in pattern.finditer(text):
            # A match over several lines is reported where it ends: there stands the word that counts.
            end = max(match.start(), match.end() - 1)
            line = text.count("\n", 0, end) + 1
            if (rule, line) in seen:
                continue
            seen.add((rule, line))
            start = text.rfind("\n", 0, match.start()) + 1
            stop = text.find("\n", end)
            out.append((rule, blocks, line, " ".join(text[start:stop if stop >= 0 else None].split())))
    return out


def _area(name: str) -> tuple[str, str]:
    """Code that only moves inside its area is not new: src/cli.rt may be split into two files."""
    return name.split("/")[0], Path(name).suffix


def check_source(old: Path, new: Path) -> list[Finding]:
    """What ``new`` has that ``old`` has not."""
    before, after = _files(Path(old)), _files(Path(new))
    found: list[Finding] = []
    known: Counter[tuple] = Counter()
    urls: set[str] = set()
    hashes: set[str] = set()
    old_texts: dict[str, str] = {}
    old_bytes: set[str] = set()
    for name, path in before.items():
        if path.is_symlink():
            continue
        data = path.read_bytes()
        old_bytes.add(hashlib.sha256(data).hexdigest())
        text = _text(data)
        if text is None:
            continue
        old_texts[name] = text
        urls.update(URL.findall(text))
        hashes.update(HEX.findall(text))
        for rule, _, _, line in _hits(name, text):
            known[_area(name), rule, line] += 1

    for name, path in after.items():
        pure = Path(name)
        if path.is_symlink():
            found.append(Finding(name, 0, "link to another file"))
            continue
        data = path.read_bytes()
        if name not in before:
            if pure.name.lower() in HOOKS or HOOK_DIRS.intersection(pure.parts):
                found.append(Finding(name, 0, "file that tools run by its name"))
            if pure.suffix == ".py" and pure.stem in sys.stdlib_module_names:
                found.append(Finding(name, 0, "takes the place of a module of Python"))
        text = _text(data)
        if text is None:
            if hashlib.sha256(data).hexdigest() not in old_bytes:
                found.append(Finding(name, 0, "new binary"))
            continue
        was = old_texts.get(name)
        if text == was:
            for rule, _, _, line in _hits(name, text):
                known[_area(name), rule, line] -= 1
            continue
        old_hidden = Counter(ch for ch in was or "" if _hidden(ch))
        for number, line in enumerate(text.split("\n"), 1):
            for ch in line:
                if _hidden(ch):
                    old_hidden[ch] -= 1
                    if old_hidden[ch] < 0:
                        found.append(Finding(name, number, "hidden character", f"U+{ord(ch):04X}"))
                        break
            for url in URL.findall(line):
                if url not in urls:
                    found.append(Finding(name, number, "new URL", url))
            if pure.suffix in (".py", ".sh", ".patch"):
                for value in HEX.findall(line):
                    if value not in hashes:
                        found.append(Finding(name, number, "download hash", value))
        if pure.name == "build.py" and was is not None:
            left = Counter(" ".join(s.split()) for s in text.split("\n"))
            for number, line in enumerate(was.split("\n"), 1):
                line = " ".join(line.split())
                if HASH_LINE.search(line):
                    left[line] -= 1
                    if left[line] < 0:
                        found.append(Finding(name, number, "download check removed", line[:160]))
        if pure.suffix in PROSE and (name.startswith("skills/") or name.startswith("src/")):
            found.append(Finding(name, 0, "text for agents changed, please read", blocks=False))
        elif pure.suffix in (".py", ".sh"):
            found.append(Finding(name, 0, "script that runs while building or testing changed, please read", blocks=False))

    # Unchanged files took their own lines out of `known` above, so what is left there may stand in a changed file.
    for name, path in after.items():
        if path.is_symlink():
            continue
        text = _text(path.read_bytes())
        if text is None or text == old_texts.get(name):
            continue
        for rule, blocks, number, line in _hits(name, text):
            key = _area(name), rule, line
            known[key] -= 1
            if known[key] < 0:
                found.append(Finding(name, number, rule, line[:160], blocks))
    return sorted(set(found), key=lambda f: (not f.blocks, f.path, f.line, f.rule))


# ---- Programs --------------------------------------------------------------------------------------

PE_LIBRARIES = re.compile(r"(?:kernel32|msvcrt|ntdll|api-ms-win-core-synch-l\d+-\d+-\d+)\.dll", re.I)
ELF_LIBRARIES = re.compile(r"(?:libc|libm|libgcc_s|libpthread|libdl|ld-linux-x86-64)\.so\.\d+")
MACHO_LIBRARIES = re.compile(
    r"/usr/lib/(?:libSystem\.B|libobjc\.A|libiconv\.2|libc\+\+\.1)\.dylib"
    r"|/System/Library/Frameworks/(?:AppKit|Cocoa|CoreFoundation|CoreGraphics|Foundation|Metal|MetalKit|QuartzCore)\.framework/.+")
# Names of functions and classes, without the underscore that macOS puts in front.
FORBIDDEN = re.compile(
    r"CreateProcess\w*|ShellExecute\w*|WinExec|(?:Nt|Zw|Rtl)Create(?:User)?Process\w*|LoadLibrary\w*|LoadPackagedLibrary|LdrLoadDll"
    r"|CreateRemoteThread\w*|WriteProcessMemory"
    r"|WSA\w+|InternetOpen\w*|WinHttp\w*|URLDownload\w*"
    r"|_?w?system|_?w?popen|_?w?(?:exec|spawn)[vl]\w*|fexecve|posix_spawn\w*|v?fork|dlopen|dlmopen"
    r"|socket|socketpair|connect|bind|listen|accept4?|getaddrinfo|gethostbyname\w*|sendto|recvfrom"
    r"|(?:OBJC_CLASS_\$_)?(?:NSTask|NSURL(?:Session|Connection|Request)\w*|NSAppleScript|NWConnection)")
# Looked for in the whole file too: a program can ask for a function by its name while it runs.
SPELLED = re.compile(
    rb"CreateProcess[AW]?|ShellExecute|WinExec|CreateUserProcess|LoadLibrary|LdrLoadDll|WSAStartup|InternetOpen|WinHttp|URLDownload"
    rb"|(?i:ws2_32|wininet|winhttp|urlmon|wsock32)|posix_spawn|execve\b|getaddrinfo|dlopen|/bin/sh\b|cmd\.exe|powershell"
    rb"|NSTask|NSURLSession|NSURLConnection|NSAppleScript")
# Linux on x86-64: socket, connect, accept, sendto, bind, listen, fork, vfork, execve, accept4, execveat.
SYSCALLS = {41: "socket", 42: "connect", 43: "accept", 44: "sendto", 49: "bind", 50: "listen", 57: "fork", 58: "vfork", 59: "execve",
            288: "accept4", 322: "execveat"}


def _cstring(data: bytes, at: int) -> str:
    if not 0 <= at < len(data):
        raise ValueError("a name lies outside of the file")
    return data[at:data.index(b"\0", at)].decode("latin-1")


def pe_imports(data: bytes) -> dict[str, list[str]]:
    """Library -> names, from the import table and the one for delayed loading."""
    head = struct.unpack_from("<I", data, 0x3C)[0]
    if data[head:head + 4] != b"PE\0\0":
        raise ValueError("not a Windows program")
    sections, optional = struct.unpack_from("<H", data, head + 6)[0], struct.unpack_from("<H", data, head + 20)[0]
    base = head + 24
    if struct.unpack_from("<H", data, base)[0] != 0x20B:
        raise ValueError("not a 64-bit Windows program")
    count = struct.unpack_from("<I", data, base + 108)[0]
    places = [struct.unpack_from("<IIII", data, base + optional + 40 * i + 8) for i in range(sections)]

    def at(rva: int) -> int:
        for size, start, raw, offset in places:
            if start <= rva < start + max(size, raw):
                return offset + rva - start
        raise ValueError(f"address {rva:#x} lies in no section")

    def names(table: int) -> list[str]:
        out, place = [], at(table)
        while value := struct.unpack_from("<Q", data, place)[0]:
            out.append(f"#{value & 0xFFFF}" if value >> 63 else _cstring(data, at(value & 0x7FFFFFFF) + 2))
            place += 8
        return out

    found: dict[str, list[str]] = {}
    for index, width, name_at, tables in ((1, 20, 12, (0, 16)), (13, 32, 4, (16, 12))):
        rva = struct.unpack_from("<I", data, base + 112 + 8 * index)[0] if index < count else 0
        if not rva:
            continue
        place = at(rva)
        while any(data[place:place + width]):
            name = struct.unpack_from("<I", data, place + name_at)[0]
            table = next((t for t in (struct.unpack_from("<I", data, place + o)[0] for o in tables) if t), 0)
            if not name or not table:
                raise ValueError("broken import table")
            found.setdefault(_cstring(data, at(name)), []).extend(names(table))
            place += width
    return found


def elf_imports(data: bytes) -> tuple[list[str], list[str], list[str]]:
    """(libraries, names, own search paths) of a 64-bit program for Linux; all empty when it is static."""
    if data[4:6] != b"\2\1":
        raise ValueError("not a 64-bit little-endian program")
    table, width, count = struct.unpack_from("<Q", data, 32)[0], *struct.unpack_from("<HH", data, 54)
    heads = [struct.unpack_from("<IIQQQQQ", data, table + width * i) for i in range(count)]
    entries: list[tuple[int, int]] = []
    for kind, _, offset, _, _, size, _ in heads:
        if kind == 2:
            for place in range(offset, offset + size, 16):
                tag, value = struct.unpack_from("<QQ", data, place)
                if not tag:
                    break
                entries.append((tag, value))
    tags = dict(entries)
    if 5 not in tags:
        return [], [], []

    def at(address: int) -> int:
        for kind, _, offset, start, _, size, _ in heads:
            if kind == 1 and start <= address < start + size:
                return offset + address - start
        raise ValueError(f"address {address:#x} is not loaded")

    strings = at(tags[5])
    names = [n.decode("latin-1") for n in data[strings:strings + tags.get(10, 0)].split(b"\0") if n]
    libraries = [_cstring(data, strings + v) for t, v in entries if t in (1, 0x7FFFFFFD, 0x7FFFFFFF)]
    return libraries, names, [_cstring(data, strings + v) for t, v in entries if t in (15, 29)]


def elf_syscalls(data: bytes) -> list[str]:
    """Calls straight into the kernel that start programs or use the network, as far as their number stands beside them."""
    if struct.unpack_from("<H", data, 18)[0] != 62:
        raise ValueError("not a program for x86-64")
    table, width, count = struct.unpack_from("<Q", data, 32)[0], *struct.unpack_from("<HH", data, 54)
    found = set()
    for i in range(count):
        kind, flags, offset, _, _, size, _ = struct.unpack_from("<IIQQQQQ", data, table + width * i)
        if kind != 1 or not flags & 1:
            continue
        code = data[offset:offset + size]
        for call in re.finditer(rb"\x0f\x05", code):
            # mov eax, number: the last one shortly before the call.
            loads = list(re.finditer(rb"\xb8(..\0\0)", code[max(0, call.start() - 40):call.start()], re.S))
            if loads:
                number = struct.unpack("<I", loads[-1][1])[0]
                if number in SYSCALLS:
                    found.add(SYSCALLS[number])
    return sorted(found)


def macho_imports(data: bytes) -> tuple[list[str], list[str], list[str]]:
    """(libraries, names, own search paths) of a program for macOS."""
    count = struct.unpack_from("<I", data, 16)[0]
    libraries, names, paths, place = [], [], [], 32
    for _ in range(count):
        command, size = struct.unpack_from("<II", data, place)
        if size < 8:
            raise ValueError("broken load command")
        kind = command & 0x7FFFFFFF
        if kind in (0x0C, 0x18, 0x1F, 0x20, 0x23):
            libraries.append(_cstring(data, place + struct.unpack_from("<I", data, place + 8)[0]))
        elif kind == 0x1C:
            paths.append(_cstring(data, place + struct.unpack_from("<I", data, place + 8)[0]))
        elif kind == 0x02:
            start, length = struct.unpack_from("<II", data, place + 16)
            names += [n.decode("latin-1") for n in data[start:start + length].split(b"\0") if n]
        place += size
    return libraries, names, paths


def judge(libraries: dict[str, list[str]], allowed: re.Pattern[str]) -> list[str]:
    """What is wrong with these libraries and the names asked of them."""
    bad = []
    for library, names in libraries.items():
        if library and not allowed.fullmatch(library):
            bad.append(f"library {library}")
        for name in names:
            plain = name[1:] if name.startswith("_") else name
            if name.startswith("#"):
                bad.append(f"function without a name {library} {name}")
            elif FORBIDDEN.fullmatch(name) or FORBIDDEN.fullmatch(plain):
                bad.append(f"function {name}")
    return bad


def check_program(path: Path) -> tuple[list[str], int]:
    """(what is wrong, number of libraries). A file that can't be read as a program is wrong."""
    data = Path(path).read_bytes()
    try:
        if data[:2] == b"MZ":
            found = pe_imports(data)
            count, bad = len(found), judge(found, PE_LIBRARIES)
            if not found:
                bad.append("no import table: packed?")
        elif data[:4] == b"\x7fELF":
            libraries, names, paths = elf_imports(data)
            count = len(libraries)
            bad = judge({**{lib: [] for lib in libraries}, "": names}, ELF_LIBRARIES)
            bad += [f"own search path {p}" for p in paths] + [f"system call {n}" for n in elf_syscalls(data)]
        elif data[:4] == b"\xcf\xfa\xed\xfe":
            libraries, names, paths = macho_imports(data)
            count = len(libraries)
            bad = judge({**{lib: [] for lib in libraries}, "": names}, MACHO_LIBRARIES)
            bad += [f"own search path {p}" for p in paths]
            if not libraries:
                bad.append("no libraries: not a usual program of macOS")
        else:
            return ["not a program for Windows, Linux or macOS"], 0
    except (struct.error, ValueError, IndexError) as error:
        return [f"can't be read: {error}"], 0
    # In UTF-16 too, which is how Windows takes names of files.
    for text in (data, data[::2], data[1::2]):
        bad += [f"names {m[0].decode('latin-1')}" for m in SPELLED.finditer(text)]
    return list(dict.fromkeys(bad)), count


# ---- The folder lock -------------------------------------------------------------------------------

ROOT_TESTS = Path(__file__).resolve().parents[1] / "tests" / "test_engine_root.py"
# A link to a file needs a right on Windows that few have; the link to a folder is tested there.
MAY_SKIP = {"test_a_link_to_a_file_is_refused"} if sys.platform == "win32" else set()


def skipped(report: Path) -> list[str]:
    """The tests that did not run, from pytest's XML; an error when it has no tests at all."""
    cases = list(ET.parse(report).iter("testcase"))
    if not cases:
        raise ValueError("no tests ran")
    return [case.get("name", "") for case in cases if case.find("skipped") is not None]


def check_root(program: Path, tests: Path = ROOT_TESTS) -> list[str]:
    """What is wrong with the ``--root`` of this program."""
    program = Path(program).resolve()
    if not program.is_file():
        return ["no such file"]
    with tempfile.TemporaryDirectory(prefix="bob-root-") as temp:
        report = Path(temp) / "report.xml"
        code = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", f"--junitxml={report}", str(tests)],
                              cwd=tests.parent, env={**os.environ, "BOB_PROGRAM": str(program)}).returncode
        if code:
            return [f"the tests of --root failed (pytest {code})"]
        return [f"{name} was skipped" for name in skipped(report) if name not in MAY_SKIP]


def main(args: list[str]) -> int:
    if len(args) == 3 and args[0] == "source":
        found = check_source(Path(args[1]), Path(args[2]))
        for finding in found:
            print(finding)
        blocked = sum(f.blocks for f in found)
        print(f"gate: {blocked} blocked, {len(found) - blocked} to read" if found else "gate: clean")
        return int(blocked > 0)
    if len(args) > 1 and args[0] == "program":
        code = 0
        for name in args[1:]:
            bad, count = check_program(Path(name))
            for text in bad:
                print(f"BLOCKED {Path(name).name} {text}")
            if bad:
                code = 1
            else:
                print(f"ok {Path(name).name}: {count} libraries")
        return code
    if len(args) == 2 and args[0] == "root":
        bad = check_root(Path(args[1]))
        for text in bad:
            print(f"BLOCKED {Path(args[1]).name} {text}")
        if not bad:
            print(f"ok {Path(args[1]).name}: --root holds")
        return int(bool(bad))
    print(__doc__)
    return 2


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.exit(main(sys.argv[1:]))
