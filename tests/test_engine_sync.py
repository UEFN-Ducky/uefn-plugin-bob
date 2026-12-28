"""The daily pull against a small upstream on this disk."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import engine_sync as sync  # noqa: E402

CLI = 'const VERSION: &str = "1.0.0";\n' + "".join(f"fn part{i}() {{}}\n" for i in range(20))


def run(folder: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.autocrlf=false", *args],
                          cwd=folder, check=True, capture_output=True, text=True).stdout.strip()


def commit(folder: Path, files: dict[str, str], message: str) -> str:
    for name, content in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")
        run(folder, "add", "--", name)
    run(folder, "commit", "-qm", message)
    return run(folder, "rev-parse", "HEAD")


@pytest.fixture
def repos(tmp_path: Path) -> tuple[Path, Path]:
    """(upstream, ours): ours has one edit of its own, in the last line of src/cli.rt."""
    upstream, ours = tmp_path / "upstream", tmp_path / "ours"
    for folder in (upstream, ours):
        folder.mkdir()
        run(folder, "init", "-qb", "main")
    first = commit(upstream, {"src/cli.rt": CLI, "README.md": "Bob\n", ".github/workflows/ci.yml": "on: push\n"}, "first")
    note = {"repo": upstream.as_posix(), "branch": "main", "commit": first, "version": "1.0.0", "paths": ["src", "examples"]}
    commit(ours, {"scripts/engine/src/cli.rt": CLI.replace("fn part19() {}", "fn part19() { root(); }"),
                  "scripts/engine/upstream.json": json.dumps(note, indent=2) + "\n"}, "ours")
    return upstream, ours


def clean(ours: Path) -> bool:
    return run(ours, "status", "--porcelain") == ""


def test_nothing_new(repos: tuple[Path, Path]) -> None:
    report, patch = sync.update(repos[1])
    assert report["ok"] and not report["changed"] and not patch
    assert sync.title(report) == "Bob 1.0.0 is the newest"


def test_change_outside_of_our_paths_is_nothing_new(repos: tuple[Path, Path]) -> None:
    commit(repos[0], {".github/workflows/ci.yml": "on: pull_request\n"}, "ci")
    assert not sync.update(repos[1])[0]["changed"]


def test_clean_change_keeps_our_edit(repos: tuple[Path, Path]) -> None:
    upstream, ours = repos
    new = commit(upstream, {"src/cli.rt": CLI.replace("1.0.0", "1.0.1"), "examples/a.pipe": "a = box(1, 1, 1)\n",
                            ".github/workflows/ci.yml": "on: pull_request\n"}, "Add `a` for @someone")
    report, patch = sync.update(ours)
    assert sync.title(report) == "Bob 1.0.0 to 1.0.1: 2 files, gate clean, 0 conflicts"
    source = (ours / "scripts/engine/src/cli.rt").read_text(encoding="utf-8")
    assert "1.0.1" in source and "root();" in source
    assert (ours / "scripts/engine/examples/a.pipe").exists() and not (ours / "scripts/engine/.github").exists()
    note = json.loads((ours / "scripts/engine/upstream.json").read_text(encoding="utf-8"))
    assert (note["commit"], note["version"], note["paths"]) == (new, "1.0.1", ["src", "examples"])

    # The patch alone gives the same tree: that is what the job with the right to write gets.
    want = run(ours, "write-tree")
    run(ours, "reset", "-q", "--hard")
    subprocess.run(["git", "-c", "core.autocrlf=false", "apply", "--index", "-"], cwd=ours, input=patch, check=True)
    assert run(ours, "write-tree") == want
    text = sync.body(report)
    assert "Add 'a' for @someone`" in text and "Nothing here is merged by itself" in text


def test_change_on_our_line_is_a_conflict(repos: tuple[Path, Path]) -> None:
    upstream, ours = repos
    commit(upstream, {"src/cli.rt": CLI.replace("fn part19() {}", "fn part19() { other(); }"), "examples/a.pipe": "a = box(1, 1, 1)\n"}, "clash")
    report, patch = sync.update(ours)
    assert not report["ok"] and report["conflicts"] == ["src/cli.rt"] and not patch
    assert "`src/cli.rt`" in sync.body(report)
    assert clean(ours) and not (ours / "scripts/engine/examples").exists()


def test_deleted_file_with_our_edit_is_a_conflict(repos: tuple[Path, Path]) -> None:
    upstream, ours = repos
    run(upstream, "rm", "-q", "src/cli.rt")
    commit(upstream, {"src/other.rt": "fn x() {}\n"}, "gone")
    report, _ = sync.update(ours)
    assert not report["ok"] and report["conflicts"] == ["src/cli.rt"] and clean(ours)


def test_blocked_change_stops_until_it_was_read(repos: tuple[Path, Path]) -> None:
    upstream, ours = repos
    new = commit(upstream, {"src/net.rt": "use std::net::TcpStream;\n"}, "net")
    report, patch = sync.update(ours)
    assert not report["ok"] and not patch and clean(ours)
    assert report["findings"][0].startswith("BLOCKED src/net.rt:1 network")
    assert new in sync.body(report)
    assert not sync.update(ours, reviewed="0" * 40)[0]["ok"]
    report, patch = sync.update(ours, reviewed=new)
    assert report["ok"] and report["reviewed"] and patch
    assert "1 blocked lines read and accepted" in sync.title(report)


def test_rewritten_history_is_blocked(repos: tuple[Path, Path]) -> None:
    upstream, ours = repos
    run(upstream, "config", "uploadpack.allowAnySHA1InWant", "true")
    run(upstream, "checkout", "-q", "--orphan", "fresh")
    commit(upstream, {"src/cli.rt": CLI.replace("1.0.0", "2.0.0")}, "again")
    run(upstream, "branch", "-D", "main")
    run(upstream, "branch", "-m", "main")
    report, _ = sync.update(ours)
    assert not report["ok"] and "rewrote its history" in report["findings"][0]


def test_programs_file_has_the_shape_the_plugin_reads(tmp_path: Path) -> None:
    now = json.loads((ROOT / "backend" / "engine.json").read_text(encoding="utf-8"))
    assert {k: v["file"] for k, v in now["programs"].items()} == sync.PROGRAMS
    for name in sync.PROGRAMS.values():
        (tmp_path / name).write_bytes(b"abc")
    made = json.loads(sync.programs(tmp_path, "1.3.3", "https://example.com/engine-1.3.3-d1", True))
    assert made.keys() == now.keys()
    assert made["release"] == "https://example.com/engine-1.3.3-d1/" and made["root_option"] is True
    assert made["programs"]["linux-x64"] == {
        "file": "bob-linux-x86_64-noavx", "size": 3, "sha256": "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"}
    (tmp_path / "bob-macos-arm64").unlink()
    with pytest.raises(FileNotFoundError):
        sync.programs(tmp_path, "1.3.3", "https://example.com", True)


def test_own_changes_are_never_lost(repos: tuple[Path, Path]) -> None:
    path = repos[1] / "scripts/engine/src/cli.rt"
    path.write_text("mine", encoding="utf-8")
    with pytest.raises(RuntimeError, match="not committed"):
        sync.update(repos[1])
    assert path.read_text(encoding="utf-8") == "mine"
