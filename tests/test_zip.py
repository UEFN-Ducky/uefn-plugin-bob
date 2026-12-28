"""The plain zip holds the plugin only: no build scripts, no tests, nothing hidden."""

from __future__ import annotations

import importlib.util
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_the_zip_holds_the_plugin_only(tmp_path, monkeypatch) -> None:
    spec = importlib.util.spec_from_file_location("bob_build_zip", ROOT / "scripts" / "build_zip.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    monkeypatch.setattr(build, "OUT_DIR", tmp_path)
    names = zipfile.ZipFile(build.build_zip()).namelist()
    assert {"plugin.json", "LICENSE", "THIRD_PARTY.md", "backend/engine.json"} <= set(names)
    assert {n.split("/")[0] for n in names if "/" in n} == {"assets", "backend", "skills", "ui"}
    assert not [n for n in names if n.split("/")[-1].startswith(("test_", "."))]
