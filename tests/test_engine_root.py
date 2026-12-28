"""``--root``, our change in Bob: a script reads only files in its project folder.

The first tests look at the source and run anywhere. The others need a program built from
``scripts/engine`` by ``tools/native/build.py``: the one in its ``target`` folder, or ``BOB_PROGRAM``.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parents[1] / "scripts" / "engine"
STL = "solid a\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendloop\nendfacet\nendsolid a\n"


def _program() -> Path | None:
    names = {"win32": ["bob-windows-x86_64.exe", "bob-windows-x86_64-noavx.exe"],
             "darwin": ["bob-macos-arm64", "bob-macos-x86_64"]}.get(sys.platform, ["bob-linux-x86_64-noavx", "bob-linux-rust"])
    named = os.environ.get("BOB_PROGRAM")
    paths = [Path(named).resolve()] if named else [ENGINE / "target" / n for n in names]
    return next((p for p in paths if p.is_file()), None)


# -- the source ------------------------------------------------------------------------------


@pytest.fixture
def cli(tmp_path, monkeypatch) -> str:
    """cli.rs as the build has it."""
    monkeypatch.setattr(sys, "path", [str(ENGINE / "tools" / "native"), *sys.path])
    import build

    build.translate(tmp_path)
    build.host(tmp_path)
    return (tmp_path / "cli.rs").read_text(encoding="utf-8")


@pytest.mark.parametrize("name", ["read_image", "load_file"])
def test_the_check_is_the_first_thing(cli, name):
    body = cli.split(f"\nfn {name}(", 1)[1].split("{\n", 1)[1]
    assert body.lstrip().startswith("crate::host::inside(")


def test_nothing_else_reads_files(cli):
    """A new place upstream that reads a file needs the check too: look at it, then change the number."""
    assert cli.count("read_bytes(") == 6  # itself, the script, a picture, a mesh, beside a glTF, /proc
    assert cli.count('.and_then(|()| read_bytes("reading ", &p))') == 1
    others = [p.name for p in (ENGINE / "src").rglob("*.rt") if "std::fs" in p.read_text(encoding="utf-8")]
    assert others == ["cli.rt"]


# -- the program -----------------------------------------------------------------------------


@pytest.fixture
def project(tmp_path):
    """A project folder with a mesh in it and one beside it."""
    folder, away = tmp_path / "project", tmp_path / "away"
    (folder / "parts").mkdir(parents=True)
    away.mkdir()
    for p in (folder / "in.stl", folder / "parts" / "in.stl", away / "x.stl", tmp_path / "x.stl"):
        p.write_text(STL)
    return folder


@pytest.fixture
def linked(project):
    """The same with ``link``, which leads out of it."""
    away = project.parent / "away"
    if sys.platform == "win32":
        import _winapi

        try:
            _winapi.CreateJunction(str(away), str(project / "link"))
        except PermissionError:
            pytest.skip("no right to make a link here")
    else:
        (project / "link").symlink_to(away, target_is_directory=True)
        (project / "one.stl").symlink_to(away / "x.stl")
    return project


def bob(folder: Path, script: str, *args: str, root: bool = True) -> str:
    """"" when Bob took the script, else its error."""
    program = _program()
    if program is None:
        pytest.skip("no program built from scripts/engine")
    command = [str(program), *(args or ("eval", "-")), "--json", *(["--root", "."] if root else [])]
    r = subprocess.run(command, cwd=folder, input=script.encode(), capture_output=True, timeout=60)
    row = json.loads(r.stdout)
    assert row["ok"] is (r.returncode == 0)
    return row.get("error", "")


@pytest.mark.parametrize("path", ["in.stl", "./in.stl", "parts/in.stl"])
def test_files_inside_are_read(project, path):
    assert bob(project, f'a = load("{path}")') == ""


OUTSIDE = ["../x.stl", "parts/../../x.stl", "//localhost/x.stl", "\\\\localhost\\x.stl", "\\x.stl", "/x.stl", "C:/x.stl",
           "C:x.stl", "in.stl:x.stl", "NUL.stl", "parts/nul .stl", "com1.stl", ".. /x.stl"]


@pytest.mark.parametrize("path", OUTSIDE)
def test_files_outside_are_refused(project, path):
    assert bob(project, f'a = load("{path}")').startswith(f"line 1: {path} is outside the project folder")


def test_a_whole_path_is_refused_also_into_the_project(project):
    path = (project / "in.stl").as_posix()
    assert "is outside the project folder" in bob(project, f'a = load("{path}")')


@pytest.mark.skipif(sys.platform == "win32", reason="a link to a file needs a right there")
def test_a_link_to_a_file_is_refused(linked):
    assert "one.stl is a link" in bob(linked, 'a = load("one.stl")')


def test_a_link_to_a_folder_is_refused(linked):
    assert bob(linked, 'a = load("link/x.stl")', root=False) == ""
    assert "link is a link" in bob(linked, 'a = load("link/x.stl")')
    (linked / "a.gltf").write_text(json.dumps({"asset": {"version": "2.0"}, "buffers": [{"uri": "link/a.bin", "byteLength": 4}]}))
    assert "link is a link" in bob(linked, 'a = load("a.gltf")')


@pytest.mark.parametrize("path", ["../x.hdr", "//localhost/x.hdr"])
def test_pictures_are_checked(project, path):
    script = f'a = box(1, 1, 1) | mat(texture="{path}")\nrender(size=(8, 8), spp=1)'
    assert f"{path} is outside the project folder" in bob(project, script, "render", "-", "--out", "a.png")


def test_the_files_of_a_gltf_are_checked(project):
    for uri, where in (("NUL.bin", "NUL.bin is outside the project folder"), ("none.bin", "none.bin")):
        (project / "a.gltf").write_text(json.dumps({"asset": {"version": "2.0"}, "buffers": [{"uri": uri, "byteLength": 4}]}))
        assert where in bob(project, 'a = load("a.gltf")')


def test_inspect_is_checked(project):
    program = _program()
    if program is None:
        pytest.skip("no program built from scripts/engine")
    for path, code in (("in.stl", 0), ("../x.stl", 1)):
        r = subprocess.run([str(program), "inspect", path, "--root", "."], cwd=project, capture_output=True, timeout=60)
        assert r.returncode == code


def test_without_root_nothing_changes(project):
    assert bob(project, 'a = load("../x.stl")', root=False) == ""


def test_a_root_elsewhere_is_an_error(project):
    program = _program()
    if program is None:
        pytest.skip("no program built from scripts/engine")
    for args, says in ((["--root", "parts"], b"the current folder is not in it"), (["--root"], b"--root needs a value"),
                       (["--root", "nowhere"], b"--root nowhere")):
        r = subprocess.run([str(program), "version", *args], cwd=project, capture_output=True, timeout=60)
        assert r.returncode == 1 and says in r.stderr
