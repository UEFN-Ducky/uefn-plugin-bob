"""The plain zip holds the plugin only: no build scripts, no tests, nothing hidden."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_the_zip_holds_the_plugin_only(tmp_path, monkeypatch) -> None:
    spec = importlib.util.spec_from_file_location("bob_build_zip", ROOT / "scripts" / "build_zip.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    monkeypatch.setattr(build, "OUT_DIR", tmp_path)
    packed = zipfile.ZipFile(build.build_zip())
    names = packed.namelist()
    assert {"plugin.json", "LICENSE", "THIRD_PARTY.md", "backend/engine.json"} <= set(names)
    assert {n.split("/")[0] for n in names if "/" in n} == {"assets", "backend", "skills", "ui"}
    assert not [n for n in names if n.split("/")[-1].startswith(("test_", "."))]
    # The Store's build leaves these out without a word, so nothing the plugin needs may end like that.
    assert not [n for n in names if n.lower().endswith((".bin", ".zip", ".pyc", ".pyo"))]
    assert {f"assets/look/{n}.look" for n in ("light", "aces", "agx", "filmic", "film", "none")} <= set(names)
    # Bob for every system, exactly as the plugin will check them.
    rows = json.loads(packed.read("backend/engine.json"))["programs"].values()
    assert {n for n in names if n.startswith("backend/programs/")} == {f"backend/programs/{r['file']}" for r in rows} and len(rows) == 5
    for row in rows:
        data = packed.read(f"backend/programs/{row['file']}")
        assert (len(data), hashlib.sha256(data).hexdigest()) == (row["size"], row["sha256"])
