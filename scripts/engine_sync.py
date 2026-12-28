#!/usr/bin/env python3
"""Brings the newest Bob into ``scripts/engine`` and keeps our own edits.

    python scripts/engine_sync.py update --out DIR [--reviewed COMMIT]
    python scripts/engine_sync.py body REPORT       the text of the pull request
    python scripts/engine_sync.py programs FOLDER --version V --release URL --out FILE [--root-option]
                                                    engine.json for the five built programs in FOLDER

``update`` takes upstream's changes since the commit in ``scripts/engine/upstream.json``, only for the
paths named there, and applies them with a three-way merge. Then the gate compares before and after.
DIR gets ``report.json`` and ``update.patch``. Nothing of upstream's is run and nothing is committed.
A conflict or a blocked line leaves ``scripts/engine`` as it was and ends with exit code 1.
``--reviewed`` names the one upstream commit whose blocked lines a person has read and accepts.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_gate  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ENGINE = "scripts/engine"
VERSION = re.compile(r'^const VERSION: &str = "([^"]+)";', re.M)
SHOWN = 60
PROGRAMS = {  # the platform's name in backend/engine.json, and the file that tools/native/build.py makes
    "windows-x64": "bob-windows-x86_64.exe",
    "windows-noavx": "bob-windows-x86_64-noavx.exe",
    "linux-x64": "bob-linux-x86_64-noavx",
    "macos-arm64": "bob-macos-arm64",
    "macos-x64": "bob-macos-x86_64",
}


def git(root: Path, *args: str, check: bool = True, data: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    done = subprocess.run(["git", "-c", "core.quotepath=off", "-c", "core.autocrlf=false", *args], cwd=root, input=data, capture_output=True)
    if check and done.returncode:
        raise RuntimeError(f"git {args[0]}: {done.stderr.decode('utf-8', 'replace').strip()}")
    return done


def text(root: Path, *args: str) -> str:
    return git(root, *args).stdout.decode("utf-8", "replace").strip()


def _version(root: Path, commit: str) -> str:
    found = VERSION.search(git(root, "show", f"{commit}:src/cli.rt", check=False).stdout.decode("utf-8", "replace"))
    return found[1] if found else ""


def _restore(root: Path) -> None:
    git(root, "restore", "--source=HEAD", "--staged", "--worktree", "--", ENGINE)


def _refused(errors: str) -> list[str]:
    """The files that ``git apply`` names when it can't even start a merge."""
    names = re.findall(r"^error: (?:patch failed: )?([^:\n]+?)(?::\d+)?(?:: .*)?$", errors, re.M)
    return sorted({n.removeprefix(ENGINE + "/") for n in names if "/" in n or "." in n})


def update(root: Path = ROOT, reviewed: str = "") -> tuple[dict[str, Any], bytes]:
    """(report, patch). ``report["ok"]`` is false for a conflict or a blocked line."""
    engine = root / ENGINE
    if git(root, "status", "--porcelain", "--", ENGINE).stdout.strip():
        raise RuntimeError(f"{ENGINE} has changes that are not committed")
    note = engine / "upstream.json"
    ours = json.loads(note.read_text(encoding="utf-8"))
    old = ours["commit"]
    git(root, "fetch", "--no-tags", "--quiet", ours["repo"], f"+refs/heads/{ours['branch']}:refs/bob/upstream")
    new = text(root, "rev-parse", "refs/bob/upstream")
    if git(root, "cat-file", "-e", old + "^{commit}", check=False).returncode:
        git(root, "fetch", "--no-tags", "--quiet", ours["repo"], old)
    report: dict[str, Any] = {
        "ok": True, "changed": False, "repo": ours["repo"], "from": ours["version"], "to": _version(root, new) or ours["version"],
        "from_commit": old, "to_commit": new, "commits": [], "files": [], "conflicts": [], "findings": [], "blocked": 0, "reviewed": False,
    }
    span = ["diff", "--no-ext-diff", "--no-textconv", old, new, "--", *ours["paths"]]
    if old == new or git(root, span[0], "--quiet", *span[1:], check=False).returncode == 0:
        return report, b""
    report["changed"] = True
    log = text(root, "log", "--format=%h %s", f"{old}..{new}", "--", *ours["paths"])
    report["commits"] = log.split("\n") if log else []
    findings = []
    if git(root, "merge-base", "--is-ancestor", old, new, check=False).returncode:
        findings.append(engine_gate.Finding("upstream.json", 0, "upstream rewrote its history"))
    for line in text(root, span[0], "--raw", "--no-renames", "--no-abbrev", *span[1:]).split("\n"):
        modes, name = line.split("\t", 1)
        report["files"].append(name)
        if modes.split()[1] in ("120000", "160000"):
            findings.append(engine_gate.Finding(name, 0, "link to another file or repository"))

    patch = git(root, span[0], "--binary", "--full-index", "-M", *span[1:]).stdout
    with tempfile.TemporaryDirectory(prefix="bob-sync-") as temp:
        before = Path(temp) / "engine"
        shutil.copytree(engine, before, ignore=shutil.ignore_patterns("target", "__pycache__"))
        applied = git(root, "apply", "--3way", "--whitespace=nowarn", f"--directory={ENGINE}", "-", check=False, data=patch)
        try:
            if applied.returncode:
                errors = applied.stderr.decode("utf-8", "replace")
                open_files = text(root, "diff", "--name-only", "--diff-filter=U").split("\n")
                report["conflicts"] = [n.removeprefix(ENGINE + "/") for n in open_files if n] or _refused(errors) or [errors.strip()[-300:]]
                report["ok"] = False
                return report, b""
            findings += engine_gate.check_source(before, engine)
            report["findings"] = [str(f) for f in findings]
            report["blocked"] = sum(f.blocks for f in findings)
            report["reviewed"] = bool(report["blocked"]) and reviewed == new
            if report["blocked"] and not report["reviewed"]:
                report["ok"] = False
                return report, b""
            value = note.read_text(encoding="utf-8")
            for key, now in (("commit", new), ("version", report["to"])):
                value = re.sub(rf'("{key}"\s*:\s*)"[^"]*"', lambda m, now=now: m[1] + json.dumps(now), value, count=1)
            note.write_text(value, encoding="utf-8", newline="\n")
            git(root, "add", "--", ENGINE + "/upstream.json")
            return report, git(root, "diff", "--cached", "--binary", "--full-index", "HEAD", "--", ENGINE).stdout
        finally:
            if not report["ok"]:
                _restore(root)


def title(report: dict[str, Any]) -> str:
    step = f"{report['from']} to {report['to']}"
    if report["from"] == report["to"]:
        step = f"{report['from']}, {report['from_commit'][:7]} to {report['to_commit'][:7]}"
    if not report["changed"]:
        return f"Bob {report['from']} is the newest"
    gate = f"{report['blocked']} lines blocked" if report["blocked"] else "gate clean"
    if report["reviewed"]:
        gate = f"{report['blocked']} blocked lines read and accepted"
    if report["conflicts"]:
        gate = "gate not run"
    return f"Bob {step}: {len(report['files'])} files, {gate}, {len(report['conflicts'])} conflicts"


def _list(head: str, lines: list[str]) -> list[str]:
    if not lines:
        return []
    # The words are a stranger's: as code they are neither links nor mentions.
    out = [f"### {head}", *("- `" + " ".join(line.replace("`", "'").split())[:200] + "`" for line in lines[:SHOWN])]
    return [*out, *([f"- and {len(lines) - SHOWN} more"] if len(lines) > SHOWN else []), ""]


def body(report: dict[str, Any]) -> str:
    link = f"{report['repo']}/compare/{report['from_commit']}...{report['to_commit']}"
    out = [title(report), ""]
    if report["changed"]:
        out += [f"Upstream's changes: {link}", ""]
        out += _list("Conflicts with our edits", report["conflicts"])
        out += _list("Gate", report["findings"])
        out += _list("Commits", report["commits"])
        out += _list("Files", report["files"])
    if report["conflicts"]:
        out += ["Merge the named files by hand in `scripts/engine` and set `commit` and `version` in `upstream.json`."]
    elif report["blocked"] and not report["reviewed"]:
        out += [f"Read the blocked lines. If they are fine, start this workflow by hand with `reviewed` = `{report['to_commit']}`."]
    elif report["changed"]:
        out += ["Nothing here is merged by itself. After the merge the `engine` workflow builds the new programs."]
    return "\n".join(out).rstrip() + "\n"


def programs(folder: Path, version: str, release: str, root_option: bool) -> str:
    """The text of ``backend/engine.json``. A missing program is an error, never a gap."""
    rows = []
    for key, name in PROGRAMS.items():
        data = (folder / name).read_bytes()
        entry = {"file": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        rows.append(f"    {json.dumps(key)}: {json.dumps(entry)}")
    head = {"version": version, "release": release.rstrip("/") + "/", "root_option": root_option}
    return "{\n" + "".join(f"  {json.dumps(k)}: {json.dumps(v)},\n" for k, v in head.items()) + '  "programs": {\n' + ",\n".join(rows) + "\n  }\n}\n"


def main(args: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("update")
    one.add_argument("--out", type=Path, required=True)
    one.add_argument("--reviewed", default="")
    two = commands.add_parser("body")
    two.add_argument("report", type=Path)
    three = commands.add_parser("programs")
    three.add_argument("folder", type=Path)
    three.add_argument("--version", required=True)
    three.add_argument("--release", required=True)
    three.add_argument("--out", type=Path, required=True)
    three.add_argument("--root-option", action="store_true")
    chosen = parser.parse_args(args)
    if chosen.command == "programs":
        made = programs(chosen.folder, chosen.version, chosen.release, chosen.root_option)
        chosen.out.write_text(made, encoding="utf-8", newline="\n")
        return 0
    if chosen.command == "body":
        print(body(json.loads(chosen.report.read_text(encoding="utf-8"))), end="")
        return 0
    report, patch = update(reviewed=chosen.reviewed.strip())
    chosen.out.mkdir(parents=True, exist_ok=True)
    (chosen.out / "report.json").write_text(json.dumps({**report, "title": title(report)}, indent=1), encoding="utf-8", newline="\n")
    (chosen.out / "update.patch").write_bytes(patch)
    for name in report["conflicts"]:
        print(f"CONFLICT {name}")
    for line in report["findings"]:
        print(line)
    print(title(report))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, RuntimeError, ValueError) as error:
        sys.exit(f"Sync failed: {error}")
