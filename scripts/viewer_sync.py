#!/usr/bin/env python3
"""Brings the Blender plugin's 3D view into this plugin, with Bob's name on it.

``viewer.json`` names the commit of the Blender plugin and Bob's brand. A fix goes into the Blender
plugin first, then ``--commit main`` brings it here: never edit the copies (``scripts/viewer/``,
``ui/boot.js``, ``ui/viewer.min.js``).

    python scripts/viewer_sync.py                  copy the commit in viewer.json again, and build
    python scripts/viewer_sync.py --commit main    move to a newer commit
    python scripts/viewer_sync.py --check          "same", or which files were edited here

Building needs Node.js; ``--check`` needs nothing.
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

ROOT = Path(__file__).resolve().parents[1]
VIEWER, BOOT, BUNDLE, BRAND = "scripts/viewer", "ui/boot.js", "ui/viewer.min.js", "scripts/viewer/brand.json"
BOOT_BRAND = re.compile(r"var BRAND = \{.*?\n  \};", re.S)
NOTICE = "/** Copied from the Blender plugin by scripts/viewer_sync.py: change it there. */\n"


def read_config(root: Path) -> dict:
    return json.loads((root / "viewer.json").read_text(encoding="utf-8"))


def write_config(root: Path, config: dict) -> None:
    (root / "viewer.json").write_bytes((json.dumps(config, indent=2, ensure_ascii=False) + "\n").encode())


def digest(data: bytes) -> str:
    """The same on every PC: git may have given a text file Windows line ends."""
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def brand_text(brand: dict) -> str:
    return json.dumps(brand, indent=2, ensure_ascii=False) + "\n"


def with_brand(boot: str, brand: dict) -> str:
    """boot.js with another plugin's brand at its top."""
    block = "var BRAND = " + brand_text(brand).rstrip().replace("\n", "\n  ") + ";"
    text, found = BOOT_BRAND.subn(lambda _m: block, boot, count=1)
    if not found:
        raise SystemExit("boot.js has no BRAND block: that commit is older than the brand setting")
    return NOTICE + text


def copies(root: Path) -> list[str]:
    """The files here that come from the Blender plugin."""
    found = [p.relative_to(root).as_posix() for p in (root / VIEWER).rglob("*")
             if p.is_file() and "node_modules" not in p.relative_to(root).parts]
    return sorted([*found, *(p for p in (BOOT, BUNDLE) if (root / p).is_file())])


def check(root: Path) -> list[str]:
    """What is not as the last sync left it."""
    config = read_config(root)
    synced = config.get("synced") or {}
    known = synced.get("files") or {}
    out = []
    if synced.get("commit") != config["commit"]:
        out.append("viewer.json: names another commit than the copies are from")
    if synced.get("brand") != digest(brand_text(config["brand"]).encode()):
        out.append("viewer.json: the brand is not the one that was built")
    here = copies(root)
    out += [f"{p}: missing" for p in known if p not in here]
    out += [f"{p}: not from the Blender plugin" for p in here if p not in known]
    out += [f"{p}: edited here" for p in here if p in known and digest((root / p).read_bytes()) != known[p]]
    return out


# ---------------------------------------------------------------- the Blender plugin
def git(repo: Path, *args: str) -> bytes:
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=False)
    if done.returncode:
        raise SystemExit(f"git {args[0]}: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout


def fetch_source(url: str, folder: Path) -> Path:
    """The Blender plugin's history without its files; git gets the few that are read."""
    repo = folder / "blender.git"
    done = subprocess.run(["git", "clone", "--quiet", "--bare", "--filter=blob:none", url, str(repo)], check=False)
    if done.returncode:
        raise SystemExit(f"{url} could not be cloned")
    return repo


def copy(root: Path, source: Path, commit: str, brand: dict) -> None:
    names = git(source, "ls-tree", "-r", "--name-only", commit, "--", VIEWER, BOOT).decode().split("\n")
    names = [n for n in names if n]
    if BOOT not in names or BRAND not in names:
        raise SystemExit(f"{commit[:7]} is older than the brand setting of the viewer")
    files = {n: git(source, "show", f"{commit}:{n}") for n in names}
    files[BOOT] = with_brand(files[BOOT].decode("utf-8"), brand).encode()
    files[BRAND] = brand_text(brand).encode()
    for old in copies(root):
        if old not in files and old != BUNDLE:
            (root / old).unlink()
    for name, data in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)


def bundle(root: Path) -> None:
    """Builds ui/viewer.min.js with the versions pinned in scripts/viewer/package.json."""
    node, npm = shutil.which("node"), shutil.which("npm")
    if not node or not npm:
        raise SystemExit("Node.js is needed to build the viewer")
    folder = root / VIEWER
    subprocess.run([npm, "install", "--no-package-lock", "--no-audit", "--no-fund"], cwd=folder, check=True)
    subprocess.run([node, "build.mjs"], cwd=folder, check=True)


def sync(root: Path, commit: str = "", source: Path | None = None, build=bundle) -> str:
    config = read_config(root)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        repo = source or fetch_source(config["repo"], Path(tmp))
        config["commit"] = git(repo, "rev-parse", "--verify", f"{commit or config['commit']}^{{commit}}").decode().strip()
        copy(root, repo, config["commit"], config["brand"])
    build(root)
    config["synced"] = {
        "commit": config["commit"], "brand": digest(brand_text(config["brand"]).encode()),
        "files": {p: digest((root / p).read_bytes()) for p in copies(root)},
    }
    write_config(root, config)
    return config["commit"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="only tell whether the copies were edited here")
    ap.add_argument("--commit", default="", help="a commit or branch of the Blender plugin")
    ap.add_argument("--source", type=Path, help="a clone of the Blender plugin to read instead of GitHub")
    args = ap.parse_args(argv)
    if args.check:
        found = check(ROOT)
        print("\n".join(found) or "same")
        return 1 if found else 0
    print(f"the viewer of {sync(ROOT, args.commit, args.source)[:7]}, built for Bob")
    return 0


if __name__ == "__main__":
    sys.exit(main())
