"""The Bob skill: layout, frontmatter, every ```pipe block builds clean with the pinned Bob, and the
Bob-or-Blender table is the same in both plugins.

Bob comes from ``BOB_EXE`` or, when that is not set, from ``backend/engine.json`` (downloaded once into
the temp folder and checked by SHA-256).
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"
BOB_SKILL = SKILLS / "bob"
REFERENCES = [
    "language", "parts", "materials", "scenes", "lighting_camera", "rigs_animation", "batch",
    "live_view", "teams", "uefn_export", "printing", "fixing_errors",
]
BLENDER_SKILL = Path(os.environ.get("BLENDER_REPO") or ROOT.parent / "uefn-plugin-blender") / "skills" / "blender" / "SKILL.md"
TABLE = re.compile(r"<!-- tool-choice:start -->\n(.*?)\n<!-- tool-choice:end -->", re.S)
PIPE = re.compile(r"^```pipe[ \t]*\n(.*?)^```[ \t]*$", re.S | re.M)


def _frontmatter(text: str) -> dict[str, str]:
    assert text.startswith("---\n"), "frontmatter missing"
    head = text.split("\n---", 1)[0]
    return {m.group(1): m.group(2).strip() for m in re.finditer(r"^(\w+):\s*(.*)$", head, re.M)}


def _markdown_files() -> list[Path]:
    return sorted(p for p in SKILLS.rglob("*.md"))


def test_layout() -> None:
    assert (BOB_SKILL / "SKILL.md").is_file()
    for name in REFERENCES + ["bob_or_blender"]:
        assert (BOB_SKILL / "references" / f"{name}.md").is_file(), name


def test_frontmatter_and_routing() -> None:
    skill = (BOB_SKILL / "SKILL.md").read_text(encoding="utf-8")
    meta = _frontmatter(skill)
    assert meta["name"] == "bob"
    assert meta["description"]
    for name in REFERENCES + ["bob_or_blender"]:
        text = (BOB_SKILL / "references" / f"{name}.md").read_text(encoding="utf-8")
        assert _frontmatter(text).get("description"), f"{name}: description says when to read it"
        assert f"`{name}`" in skill, f"SKILL.md does not route to {name}"


def test_first_call_is_live_view() -> None:
    skill = (BOB_SKILL / "SKILL.md").read_text(encoding="utf-8")
    assert "bob_live_view(item=" in skill
    assert "same `item`" in skill


def test_no_personal_paths() -> None:
    for path in _markdown_files():
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"[A-Za-z]:[\\/]Users[\\/]", text), path
        assert "AppData" not in text, path


def _bob_exe() -> Path:
    env = os.environ.get("BOB_EXE")
    if env:
        return Path(env)
    engine = json.loads((ROOT / "backend" / "engine.json").read_text(encoding="utf-8"))
    machine = platform.machine().lower()
    if sys.platform == "win32":
        key = "windows-x64"
    elif sys.platform == "darwin":
        key = "macos-arm64" if machine in ("arm64", "aarch64") else "macos-x64"
    else:
        key = "linux-x64"
    program = engine["programs"][key]
    target = Path(tempfile.gettempdir()) / "bob-skill-tests" / engine["version"] / program["file"]
    if not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest() != program["sha256"]:
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with urllib.request.urlopen(engine["release"] + program["file"], timeout=120) as r:
                data = r.read()
        except OSError as e:
            pytest.skip(f"Bob cannot be downloaded: {e}")
        assert hashlib.sha256(data).hexdigest() == program["sha256"], "Bob program does not match engine.json"
        target.write_bytes(data)
        target.chmod(0o755)
    return target


def _blocks() -> list[tuple[str, int, str]]:
    found = []
    for path in _markdown_files():
        text = path.read_text(encoding="utf-8")
        for m in PIPE.finditer(text):
            line = text[: m.start()].count("\n") + 2
            found.append((f"{path.relative_to(ROOT).as_posix()}:{line}", line, m.group(1)))
    return found


def test_there_are_pipe_blocks() -> None:
    assert len(_blocks()) >= 12


@pytest.mark.parametrize("where,line,code", _blocks(), ids=[b[0] for b in _blocks()])
def test_pipe_block_builds_clean(where: str, line: int, code: str, tmp_path: Path) -> None:
    exe = _bob_exe()
    script = tmp_path / "block.pipe"
    script.write_text(code, encoding="utf-8")
    run = subprocess.run([str(exe), "eval", "--json", str(script)], cwd=tmp_path, capture_output=True,
                         text=True, timeout=120)
    assert run.stdout.strip(), f"{where}: no answer: {run.stderr}"
    answer = json.loads(run.stdout.strip().splitlines()[-1])
    assert answer.get("ok") is True, f"{where}: {answer.get('error')}"
    assert not answer.get("warnings"), f"{where}: warnings {answer.get('warnings')}"
    for name, part in answer.get("parts", {}).items():
        assert part.get("watertight", True), f"{where}: part {name} leaks"


def _table(path: Path) -> str:
    m = TABLE.search(path.read_text(encoding="utf-8"))
    assert m, f"no tool-choice table in {path}"
    return m.group(1).strip()


def test_choice_table_in_bob_skills() -> None:
    assert _table(BOB_SKILL / "SKILL.md") == _table(BOB_SKILL / "references" / "bob_or_blender.md")


def test_choice_table_matches_blender() -> None:
    if not BLENDER_SKILL.is_file():
        pytest.skip("Blender's repo is not beside this one")
    assert _table(BLENDER_SKILL) == _table(BOB_SKILL / "SKILL.md")
