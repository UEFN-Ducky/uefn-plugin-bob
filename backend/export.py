"""Models out of Bob: files for other programs, into UEFN, and to and from Blender."""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unicodedata
from array import array
from pathlib import Path
from typing import Any

from . import engine, glb_feed, projects, tools

FORMATS = ("glb", "stl", "obj", "3mf", "step", "usdz")
FROM_BLENDER = (".glb", ".obj", ".stl")
BLENDER_S = 600

_api: Any = None
_can_write: dict[str, tuple[str, ...]] = {}  # version of Bob -> the types it writes


def register(api: Any) -> None:
    """Registers ``export``, ``to_uefn``, ``to_blender`` and ``from_blender``."""
    global _api
    _api = api

    @api.action(name="export", label="Export a Bob model")
    def export(project: str, format: str = "glb") -> dict:
        """Write a Bob project's model, all parts, to a file and return its path. format: glb (materials, lights
        and camera, in metres), usdz, obj or stl (shapes), 3mf (3D printing) or step (CAD); 3mf and step take
        watertight parts only. For UEFN use bob_to_uefn, for Blender bob_to_blender."""
        return _export(project, format)

    @api.action(name="to_uefn", label="Send a Bob model to UEFN", listener=True)
    def to_uefn(project: str) -> dict:
        """Import a Bob project's model into the island that is open in UEFN, as one Static Mesh with its
        materials, in the right size (1 m = 100 units). Sending it again replaces it. Returns the assets, the
        size in units (cm) and the triangles."""
        return _to_uefn(project)

    @api.action(name="to_blender", label="Hand a Bob model to Blender")
    def to_blender(project: str) -> dict:
        """Make a .blend file of a Bob project with its parts, names, materials, lights and camera, and return its
        path. Runs a Blender without a window; needs Blender on this PC."""
        return _to_blender(project)

    @api.action(name="from_blender", label="Bring a Blender model into Bob")
    def from_blender(project: str, file: str) -> dict:
        """Copy a GLB, OBJ or STL file (full path) into a Bob project's folder, so its script can use it. Returns
        the line for the script, like seat = load("parts/seat.glb"). Best from Blender: GLB. Bringing a file of
        the same name again replaces it."""
        return _from_blender(project, file)


# --------------------------------------------------------------------------- files


def _words(text: str, other: str) -> str:
    """A name for files and assets: letters, digits and _."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "_", plain).strip("_")[:60] or other.replace("-", "_")


def _formats(cwd: Path) -> tuple[str, ...]:
    """The types that this Bob says it writes."""
    version = str(engine.status().get("version") or "")
    if version not in _can_write:
        said = re.search(r"TYPE:\s*([\w|]+)", engine.run(["--help"], cwd).out)
        if said is None:
            return FORMATS
        _can_write[version] = tuple(f for f in FORMATS if f in said[1].split("|"))
    return _can_write[version]


def _make(record: dict[str, Any], kind: str) -> tuple[Path, dict[str, Any]]:
    """Builds the project as it is into ``out/<name>.<kind>``: (file, what Bob says)."""
    folder = projects.folder(record["id"])
    name = f"out/{_words(record['name'], record['id'])}.{kind}"
    said = tools._bob(["eval", "--json", "--scene", "--out", name, projects.SCRIPT], folder)
    if not said["ok"]:
        raise ValueError(f"Bob couldn't write the {kind} file: {said['error']}")
    return folder / name, said


def _export(project: str, kind: str) -> dict[str, Any]:
    kind = str(kind or "").strip().lower().lstrip(".")
    kind = {"stp": "step"}.get(kind, kind)
    record = projects.get(project)
    try:
        there = _formats(projects.folder(record["id"]))
    except (RuntimeError, OSError) as exc:
        return {"ok": False, "error": str(exc)}
    if kind not in there:
        raise ValueError(f"Bob writes {', '.join(there)}, not {kind or 'nothing'!r}.")
    file, said = _make(record, kind)
    return {"ok": True, "project": record["id"], "format": kind, "file": str(file), "bytes": file.stat().st_size,
            "parts": len(said.get("parts") or {}), "warnings": said.get("warnings") or []}


# --------------------------------------------------------------------------- UEFN


def one_mesh(raw: bytes, name: str) -> tuple[bytes, int, list[float]]:
    """Bob's scene as one mesh in its place, with a slot for each material, no lamps and no camera.

    Returns (GLB, triangles, size in metres: x, y, z as Bob has them). The importer then makes one Static
    Mesh of it, and there is no scaled node above it that it could leave out."""
    glb = glb_feed.Glb(raw)
    slots: dict[int, tuple[array[Any], array[Any], array[Any], array[Any]]] = {}
    for node, place in glb.nodes():
        if "mesh" not in node:
            continue
        a, b, c, _, d, e, f, _, g, h, i, _, x0, y0, z0, _ = place
        # Normals turn with the cofactors, so a stretched copy keeps its shading.
        turn = (e * i - f * h, f * g - d * i, d * h - e * g, c * h - b * i, a * i - c * g, b * g - a * h, b * f - c * e, c * d - a * f, a * e - b * d)
        mirrored = a * turn[0] + b * turn[1] + c * turn[2] < 0
        if mirrored:
            turn = tuple(-v for v in turn)
        for part in glb.json["meshes"][node["mesh"]]["primitives"]:
            has = part["attributes"]
            pos, nor, uvs, idx = slots.setdefault(part.get("material", -1), (array("f"), array("f"), array("f"), array("I")))
            first, p, n = len(pos) // 3, glb.numbers(has["POSITION"]), glb.numbers(has["NORMAL"])
            for x, y, z in zip(p[0::3], p[1::3], p[2::3]):
                pos.extend((a * x + d * y + g * z + x0, b * x + e * y + h * z + y0, c * x + f * y + i * z + z0))
            for x, y, z in zip(n[0::3], n[1::3], n[2::3]):
                u, v, w = turn[0] * x + turn[3] * y + turn[6] * z, turn[1] * x + turn[4] * y + turn[7] * z, turn[2] * x + turn[5] * y + turn[8] * z
                long = math.sqrt(u * u + v * v + w * w) or 1.0
                nor.extend((u / long, v / long, w / long))
            uvs.extend(glb.numbers(has["TEXCOORD_0"]) if "TEXCOORD_0" in has else array("f", bytes(len(p) // 3 * 8)))
            corners = glb.numbers(part["indices"])
            if mirrored:
                corners[1::3], corners[2::3] = corners[2::3], corners[1::3]
            idx.extend([first + k for k in corners])
    if not slots:
        raise ValueError("The model has no parts to send.")
    old = glb.json
    materials = [{**{k: v for k, v in m.items() if k != "extras"}, "name": f"M_{_words(str(m.get('name') or ''), 'plain')}"} for m in old.get("materials", [])]
    doc: dict[str, Any] = {"asset": {"version": "2.0", "generator": "bob"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"name": name, "mesh": 0}],
                           "materials": materials, "accessors": [], "bufferViews": []}
    data = bytearray()

    def view(body: bytes) -> int:
        data.extend(bytes(-len(data) % 4))
        doc["bufferViews"].append({"buffer": 0, "byteOffset": len(data), "byteLength": len(body)})
        data.extend(body)
        return len(doc["bufferViews"]) - 1

    def rows(numbers: array[Any], wide: str, count: int, **more: Any) -> int:
        doc["accessors"].append({"bufferView": view(glb_feed._bytes(numbers)), "componentType": 5125 if numbers.typecode == "I" else 5126,
                                 "count": count, "type": wide, **more})
        return len(doc["accessors"]) - 1

    parts, triangles, lows, highs = [], 0, [math.inf] * 3, [-math.inf] * 3
    for material, (pos, nor, uvs, idx) in sorted(slots.items()):
        low, high, count = [min(pos[k::3]) for k in range(3)], [max(pos[k::3]) for k in range(3)], len(pos) // 3
        lows, highs, triangles = list(map(min, lows, low)), list(map(max, highs, high)), triangles + len(idx) // 3
        has = {"POSITION": rows(pos, "VEC3", count, min=low, max=high), "NORMAL": rows(nor, "VEC3", count)}
        if any(uvs):
            has["TEXCOORD_0"] = rows(uvs, "VEC2", count)
        parts.append({"attributes": has, "indices": rows(idx, "SCALAR", len(idx)), **({"material": material} if material >= 0 else {})})
    doc["meshes"] = [{"name": name, "primitives": parts}]
    if old.get("images"):
        doc["images"] = [{**row, "bufferView": view(bytes(glb.view(row["bufferView"])))} for row in old["images"]]
        doc["textures"] = old["textures"]
    used = [e for e in old.get("extensionsUsed", []) if e.startswith("KHR_materials_")]
    if used:
        doc["extensionsUsed"] = used
    data.extend(bytes(-len(data) % 4))
    doc["buffers"] = [{"byteLength": len(data)}]
    text = json.dumps(doc).encode()
    text += b" " * (-len(text) % 4)
    body = struct.pack("<I4s", len(text), b"JSON") + text + struct.pack("<I4s", len(data), b"BIN\0") + data
    x, y, z = (b - a for a, b in zip(lows, highs))
    return struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body, triangles, [x, z, y]


def _to_uefn(project: str) -> dict[str, Any]:
    record = projects.get(project)
    name = f"SM_{_words(record['name'], record['id'])}"
    scene, _said = _make(record, "glb")
    raw, triangles, size = one_mesh(scene.read_bytes(), name)
    file = scene.with_name(f"{name}.glb")
    projects._write(file, raw)
    out = {"project": record["id"], "file": str(file), "triangles": triangles, "size": [round(v * 100, 2) for v in size]}
    try:
        info = _api.call_tool("get_project_info", {})
    except Exception as exc:
        return {"ok": False, **out, "error": f"UEFN isn't open with an island, so nothing was imported. The model waits in the file. ({exc})"}
    root = str(info.get("content_root") or "").strip("/") if isinstance(info, dict) else ""
    if not root or root.split("/")[0].lower() in ("game", "engine"):
        return {"ok": False, **out, "error": "UEFN has no island open, so nothing was imported. The model waits in the file."}
    target = f"/{root}/Bob/{name[3:]}"
    try:
        done = _api.call_tool("import_asset", {"source_file": str(file), "destination_path": target, "replace_existing": True})
    except Exception as exc:
        return {"ok": False, **out, "error": f"UEFN didn't import the model: {exc}. It waits in the file."}
    assets = list(done.get("imported") or []) if isinstance(done, dict) else []
    if not assets:
        why = done.get("error") if isinstance(done, dict) else ""
        return {"ok": False, **out, "error": f"UEFN imported nothing{f': {why}' if why else ''}. The model waits in the file."}
    return {"ok": True, **out, "folder": done.get("destination_path") or target, "assets": assets}


# --------------------------------------------------------------------------- Blender

_INTO_BLENDER = """
import bpy, json, sys
from mathutils import Matrix
job = json.load(open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8"))
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
for kind in (bpy.data.meshes, bpy.data.lights, bpy.data.cameras, bpy.data.materials):
    for row in list(kind):
        kind.remove(row)
bpy.ops.import_scene.gltf(filepath=job["glb"])
for o in list(bpy.data.objects):  # a GLB has no area lamps: they are made anew
    if o.type == "LIGHT":
        bpy.data.objects.remove(o)
for row in job["lamps"]:
    lamp = bpy.data.lights.new(row["id"], row["type"])
    lamp.energy = max(row["power"])
    lamp.color = [v / (lamp.energy or 1) for v in row["power"]]
    if row["type"] == "AREA":
        lamp.shape, lamp.size, lamp.size_y = "RECTANGLE", *row["size"]
    elif row["type"] == "SUN":
        lamp.angle = row["angle"]
    else:
        lamp.shadow_soft_size = row["radius"]
    if row["type"] == "SPOT":
        lamp.spot_size, lamp.spot_blend = row["cone"], row["blend"]
    o = bpy.data.objects.new(row["id"], lamp)
    bpy.context.scene.collection.objects.link(o)
    o.matrix_world = Matrix([row["matrix"][r::4] for r in range(4)])
bpy.context.scene.camera = next((o for o in bpy.data.objects if o.type == "CAMERA"), None)
bpy.context.preferences.filepaths.save_version = 0
bpy.ops.wm.save_as_mainfile(filepath=job["blend"])
print("BOB_OK", len([o for o in bpy.data.objects if o.type == "MESH"]), bpy.app.version_string)
"""


def blender_exe(bases: list[Path] | None = None) -> str:
    """The newest Blender on this PC, or "". Looks only; starts nothing."""
    if bases is None:
        if sys.platform == "win32":
            homes = [os.environ.get(k) for k in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)", "LOCALAPPDATA")]
            bases = [Path(h) / "Blender Foundation" for h in homes if h]
            bases += [Path(h) / "Programs" / "Blender Foundation" for h in homes[-1:] if h]
        elif sys.platform == "darwin":
            bases = [Path("/Applications"), Path.home() / "Applications"]
        else:
            bases = []
    found = []
    for base in bases:
        for exe in (*base.glob("Blender */blender.exe"), *base.glob("Blender*.app/Contents/MacOS/Blender")):
            version = re.search(r"Blender (\d+)\.(\d+)", str(exe))
            found.append(((int(version[1]), int(version[2])) if version else (0, 0), str(exe)))
    if found:
        return max(found)[1]
    on_path = shutil.which("blender")
    if on_path:
        return on_path
    try:  # the Blender plugin knows more places
        said = _api.call_tool("blender_status", {})
        return str(said.get("blender_exe") or "") if isinstance(said, dict) else ""
    except Exception:
        return ""


def _to_blender(project: str) -> dict[str, Any]:
    record = projects.get(project)
    exe = blender_exe()
    if not exe:
        return {"ok": False, "error": "Blender isn't installed on this PC (blender.org). bob_export with glb gives a file that other programs open."}
    scene, _said = _make(record, "glb")
    blend = scene.with_suffix(".blend")
    before = blend.stat().st_mtime_ns if blend.is_file() else 0
    lamps = glb_feed.Light(glb_feed.Glb(scene.read_bytes()), record["script"]).lamps
    with tempfile.TemporaryDirectory(prefix="bob-") as work:
        job = Path(work) / "job.json"
        job.write_text(json.dumps({"glb": str(scene), "blend": str(blend), "lamps": lamps}), encoding="utf-8")
        try:
            # Factory settings: no add-ons of the person's, and no live view of its own.
            done = subprocess.run([exe, "--background", "--factory-startup", "--python-exit-code", "1", "--python-expr", _INTO_BLENDER, "--", str(job)],
                                  capture_output=True, stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", timeout=BLENDER_S,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": f"Blender was stopped after {BLENDER_S // 60} minutes. The model is in {scene}."}
        except OSError as exc:
            return {"ok": False, "error": f"Blender didn't start: {exc}. The model is in {scene}."}
    told = re.search(r"^BOB_OK (\d+) (.+)$", done.stdout, re.MULTILINE)
    if not told or not blend.is_file() or blend.stat().st_mtime_ns == before:
        last = (done.stderr.strip() or done.stdout.strip() or "it said nothing").splitlines()[-1]
        return {"ok": False, "error": f"Blender couldn't make the file: {last[:300]}. The model is in {scene}."}
    return {"ok": True, "project": record["id"], "file": str(blend), "parts": int(told[1]), "blender": told[2].strip()}


def _unit_mm(script: str) -> float:
    """Millimetres in one unit of the script, told by the first letters as Bob does."""
    said = re.search(r"^[ \t]*units\([ \t]*[\"'][ \t]*(\w+)", script, re.MULTILINE)
    unit = said[1].lower() if said else "m"
    for starts, size in (("u", 0.001), ("mic", 0.001), ("mm", 1.0), ("mi", 1.0), ("c", 10.0), ("i", 25.4), ("f", 304.8)):
        if unit.startswith(starts):
            return size
    return 1000.0


def _from_blender(project: str, file: str) -> dict[str, Any]:
    record = projects.get(project)
    text = str(file or "").strip().strip('"')
    source = Path(text)
    if text.startswith(("\\\\", "//")):
        raise ValueError("Copy the file to this PC first: Bob reads no network folders.")
    if source.suffix.lower() not in FROM_BLENDER:
        more = " Export it from Blender as GLB first." if source.suffix.lower() == ".blend" else ""
        raise ValueError(f"Bob takes {', '.join(e[1:].upper() for e in FROM_BLENDER)} from Blender.{more}")
    if not source.is_absolute() or not source.is_file():
        raise ValueError(f"There is no file {text}. Give its full path.")
    folder = projects.folder(record["id"])
    name = _words(source.stem, "part").lower()
    name = f"part_{name}" if name[0].isdigit() else name
    target = folder / "parts" / f"{name}{source.suffix.lower()}"
    replaced, inside = target.is_file(), f"parts/{target.name}"
    new = target.with_name(f"new-{target.name}")
    try:  # a file that Bob can't read never takes the place of one it can
        projects._write(new, source.read_bytes())
        said = tools._bob(["inspect", "--json", f"parts/{new.name}"], folder)
        if not said["ok"]:
            raise ValueError(f"Bob can't read {source.name}: {said['error']}")
        new.replace(target)
    finally:
        new.unlink(missing_ok=True)
    # A shape or op of Bob's can't lend its name to a part.
    if engine.run(["spec", name], folder).code == 0:
        name = f"{name}_part"
    call, note = f'load("{inside}")', ""
    if target.suffix == ".glb":
        # A GLB is in metres, and load() takes its numbers as they are.
        scale = 1000 / _unit_mm(record["script"])
        call += f" | scale({scale:.10g})" if scale != 1 else ""
    elif target.suffix == ".obj" and b"Blender" in target.read_bytes()[:200]:
        call = f'load("{inside}", yup=true)'
        note = "Blender writes OBJ with Y up; leave yup out if you exported it with Z up."
    out = {"ok": True, "project": record["id"], "file": str(target), "line": f"{name} = {call}", "parts": tools._parts(said), "replaced": replaced}
    return {**out, "note": note} if note else out
