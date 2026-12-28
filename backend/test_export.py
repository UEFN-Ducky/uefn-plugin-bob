"""Files out of Bob, into UEFN, and to and from Blender. ``BOB_EXE`` (a path to Bob) adds the trips with the
real program; the one through Blender also needs Blender."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from backend import engine, export, glb_feed, projects, tools
from backend.test_glb_feed import box, lit, mug
from backend.test_projects import FakeApi

HELP = "bob eval ... TYPE: glb|stl|obj|3mf|usdz|ply"
PART = {"faces": 12, "watertight": True, "bbox_min": [0, 0, 0], "bbox_max": [1, 1, 1]}


class FakeBob:
    def __init__(self):
        self.calls, self.glb, self.error = [], mug().glb(), ""

    def __call__(self, args, cwd, **_limits):
        self.calls.append(args)
        if args == ["--help"]:
            return engine.Result(0, HELP, "", 0.01)
        if args[0] == "spec":
            return engine.Result(0 if args[1] in ("gear", "box") else 1, "", "", 0.01)
        if self.error:
            return engine.Result(1, json.dumps({"ok": False, "error": self.error}), "", 0.01)
        if "--out" in args:
            (cwd / args[args.index("--out") + 1]).write_bytes(self.glb)
        return engine.Result(0, json.dumps({"ok": True, "parts": {"mug": PART}, "warnings": ["thin"]}), "", 0.01)


class Uefn:
    """Ducky's own tools as ``api.call_tool`` answers them."""

    def __init__(self):
        self.calls, self.root, self.closed = [], "/MyIsland/", False

    def __call__(self, name, arguments=None):
        self.calls.append((name, arguments))
        if self.closed:
            raise ValueError("the UEFN listener does not answer")
        if name == "get_project_info":
            return {"project_name": "MyIsland", "content_root": self.root}
        if name == "import_asset":
            return {**arguments, "imported": [f"{arguments['destination_path']}/SM_Mug.SM_Mug"], "count": 1}
        raise ValueError(f"no tool {name}")


@pytest.fixture
def api(tmp_path, monkeypatch):
    fake = FakeApi(tmp_path)
    fake.bob, fake.call_tool = FakeBob(), Uefn()
    monkeypatch.setattr(engine, "run", fake.bob)
    monkeypatch.setattr(engine, "status", lambda: {"ready": True, "version": "fake", "supported": True, "detail": ""})
    monkeypatch.setattr(export, "_can_write", {})
    projects.register(fake)
    tools.register(fake)
    export.register(fake)
    projects.save_script("Mug", "mug = box(1)\n")
    return fake


def test_export_writes_what_this_bob_can(api):
    out = api.tools["bob_export"](project="Mug", format=".USDZ")
    assert out["ok"] and out["file"].endswith("Mug.usdz") and out["bytes"] > 0 and out["warnings"] == ["thin"]
    assert api.bob.calls[-1] == ["eval", "--json", "--scene", "--out", "out/Mug.usdz", "main.pipe"]
    for wrong in ("step", "fbx", ""):
        out = api.tools["bob_export"](project="Mug", format=wrong)
        assert out["ok"] is False and out["error"].startswith("Bob writes glb, stl, obj, 3mf, usdz, not")
    api.bob.error = "line 1 col 7: no"
    assert "line 1 col 7" in api.tools["bob_export"](project="Mug", format="glb")["error"]


def test_names_make_good_files():
    assert export._words("Käse & Brot/../x", "id") == "Kase_Brot_x" and export._words("椅子", "a-1") == "a_1"


def bounds(glb):
    lows = [a["min"] for a in glb.json["accessors"] if "min" in a]
    highs = [a["max"] for a in glb.json["accessors"] if "max" in a]
    return [min(v[k] for v in lows) for k in range(3)], [max(v[k] for v in highs) for k in range(3)]


def test_one_mesh_has_all_parts_in_place():
    m = lit()
    m.node(name="copy", mesh=0, matrix=[-0.5, 0, 0, 0, 0, 0.5, 0, 0, 0, 0, 0.5, 0, 3, 0, 0, 1])  # mirrored, half as big
    m.doc["extensionsUsed"] = ["KHR_materials_clearcoat", "KHR_lights_punctual"]
    raw, triangles, size = export.one_mesh(m.glb(), "SM_Mug")
    glb = glb_feed.Glb(raw)
    assert triangles == 4 * 12 and [n["name"] for n in glb.json["nodes"]] == ["SM_Mug"] and len(glb.json["meshes"]) == 1
    assert len(glb.json["meshes"][0]["primitives"]) == 3, "one slot for each material"
    assert [x["name"] for x in glb.json["materials"]] == ["M_glaze", "M_oak", "M_bulb"]
    assert "KHR_lights_punctual" not in raw.decode("latin-1") and "KHR_materials_clearcoat" in glb.json["extensionsUsed"]
    assert bounds(glb) == (pytest.approx([-1.5, -0.1, -1.5]), pytest.approx([3.2, 1.6, 1.5]))
    assert size == pytest.approx([4.7, 3, 1.7])
    # Every triangle of the mirrored copy still looks the way its normal says.
    slot = glb.json["meshes"][0]["primitives"][0]
    pos, nor, idx = (glb.numbers(slot["attributes"]["POSITION"]), glb.numbers(slot["attributes"]["NORMAL"]), glb.numbers(slot["indices"]))
    sides = []
    for i in range(0, len(idx), 3):
        a, b, c = (pos[k * 3:k * 3 + 3] for k in idx[i:i + 3])
        u, v = [q - p for p, q in zip(a, b)], [q - p for p, q in zip(a, c)]
        cross = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        sides.append(sum(p * q for p, q in zip(cross, nor[idx[i] * 3:idx[i] * 3 + 3])) > 0)
    assert sides[:12] == sides[12:], "same winding for the part and its copy"
    empty = mug()
    empty.doc["scenes"][0]["nodes"] = []
    with pytest.raises(ValueError, match="no parts"):
        export.one_mesh(empty.glb(), "x")


def test_a_mug_of_80_cm_arrives_80_units_wide(api):
    m = mug()
    m.doc["scenes"][0]["nodes"] = [m.node(top=False, name="mug", mesh=m.mesh(box((-0.4, -0.4, 0), (0.4, 0.4, 1)), 0))]
    api.bob.glb = m.glb()
    out = api.tools["bob_to_uefn"](project="Mug")
    assert out["ok"] and out["size"] == [80, 80, 100] and out["triangles"] == 12
    assert out["assets"] == ["/MyIsland/Bob/Mug/SM_Mug.SM_Mug"]
    name, sent = api.call_tool.calls[-1]
    assert name == "import_asset" and sent["destination_path"] == "/MyIsland/Bob/Mug" and sent["source_file"] == out["file"]
    assert glb_feed.Glb(open(out["file"], "rb").read()).json["meshes"][0]["name"] == "SM_Mug"


def test_uefn_closed_or_without_an_island_keeps_the_file(api):
    api.call_tool.closed = True
    out = api.tools["bob_to_uefn"](project="Mug")
    assert out["ok"] is False and "UEFN isn't open" in out["error"] and os.path.isfile(out["file"])
    api.call_tool.closed = False
    for root in ("", "/", "/Game/", "/Engine/"):
        api.call_tool.root = root
        out = api.tools["bob_to_uefn"](project="Mug")
        assert out["ok"] is False and "no island" in out["error"]
    assert not any(name == "import_asset" for name, _ in api.call_tool.calls), "never into /Game"


def test_no_blender(api, monkeypatch):
    monkeypatch.setattr(export, "blender_exe", lambda: "")
    out = api.tools["bob_to_blender"](project="Mug")
    assert out["ok"] is False and "isn't installed" in out["error"]


def test_blender_runs_without_a_window_and_its_errors_come_back(api, monkeypatch, tmp_path):
    seen = []

    def run(command, **_options):
        seen.append(command)
        return subprocess.CompletedProcess(command, 1, "", "Traceback\nRuntimeError: no glTF add-on")

    monkeypatch.setattr(export, "blender_exe", lambda: "blender")
    monkeypatch.setattr(export.subprocess, "run", run)
    out = api.tools["bob_to_blender"](project="Mug")
    assert out["ok"] is False and "no glTF add-on" in out["error"]
    assert "--background" in seen[0] and "--factory-startup" in seen[0]


def test_the_newest_blender_is_found(tmp_path, monkeypatch):
    monkeypatch.setattr(export.shutil, "which", lambda name: None)
    monkeypatch.setattr(export, "_api", None)
    assert export.blender_exe([tmp_path]) == ""
    for version in ("4.5", "5.10", "5.2"):
        (tmp_path / f"Blender {version}").mkdir()
        (tmp_path / f"Blender {version}" / "blender.exe").touch()
    assert "5.10" in export.blender_exe([tmp_path])


def test_from_blender_gives_the_line_for_the_script(api, tmp_path):
    seat = tmp_path / "Seat.glb"
    seat.write_bytes(mug().glb())
    out = api.tools["bob_from_blender"](project="Mug", file=str(seat))
    assert out["ok"] and out["line"] == 'seat = load("parts/seat.glb")' and not out["replaced"]
    assert os.path.samefile(out["file"], projects.folder("Mug") / "parts" / "seat.glb")
    assert api.tools["bob_from_blender"](project="Mug", file=f'"{seat}"')["replaced"]
    projects.save_script("Mug", 'units("cm")\nmug = box(80)\n')
    assert api.tools["bob_from_blender"](project="Mug", file=str(seat))["line"] == 'seat = load("parts/seat.glb") | scale(100)'
    for name, line in (("Gear.stl", 'gear_part = load("parts/gear.stl")'), ("2 legs.obj", 'part_2_legs = load("parts/part_2_legs.obj", yup=true)')):
        (tmp_path / name).write_text("# Blender 5.2.0\n", encoding="utf-8")
        assert api.tools["bob_from_blender"](project="Mug", file=str(tmp_path / name))["line"] == line


def test_from_blender_refuses(api, tmp_path):
    good = tmp_path / "seat.stl"
    good.write_bytes(b"good")
    api.tools["bob_from_blender"](project="Mug", file=str(good))
    good.write_bytes(b"broken")
    api.bob.error = "not a mesh"
    out = api.tools["bob_from_blender"](project="Mug", file=str(good))
    parts = projects.folder("Mug") / "parts"
    assert "not a mesh" in out["error"] and [p.name for p in parts.iterdir()] == ["seat.stl"] and (parts / "seat.stl").read_bytes() == b"good"
    for file, says in (("//server/share/a.glb", "network"), (str(tmp_path / "no.glb"), "no file"), ("a.glb", "full path"), (str(tmp_path / "a.blend"), "as GLB first")):
        assert says in api.tools["bob_from_blender"](project="Mug", file=file)["error"]


# ------------------------------------------------------------------ with the real programs


@pytest.fixture
def real(tmp_path, monkeypatch):
    exe = os.environ.get("BOB_EXE")
    if not exe:
        pytest.skip("BOB_EXE names no Bob")

    def run(args, cwd, **_limits):
        done = subprocess.run([exe, *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8")
        return engine.Result(done.returncode, done.stdout, done.stderr, 0.0)

    fake = FakeApi(tmp_path)
    fake.call_tool = Uefn()
    monkeypatch.setattr(engine, "run", run)
    monkeypatch.setattr(engine, "status", lambda: {"version": "real"})
    monkeypatch.setattr(export, "_can_write", {})
    for part in (projects, tools, export):
        part.register(fake)
    projects.save_script("Shop", """units("cm")
_hole = cyl(34, 80, z0=6)
mug = cyl(40, 80, z0=0) | cut(_hole) | mat("glaze", color=(0.8,0.2,0.1), clearcoat=0.5)
shelf = box(200, 60, 4, z0=-4) | move(30,0,0) | mat("walnut")
light("area", at=(-100,-100,200), look=(0,0,0), power=300, size=50)
light("point", at=(100,-100,200), power=200)
camera((240,-260,180), (0,0,40))
""")
    return fake


def test_real_files(real):
    for kind in export.FORMATS:
        out = real.tools["bob_export"](project="Shop", format=kind)
        assert out["ok"] and out["bytes"] > 100, out
    out = real.tools["bob_to_uefn"](project="Shop")
    assert out["ok"] and out["size"] == pytest.approx([200, 80, 84], abs=0.2) and out["triangles"] > 100


CHECK = """
import bpy, json
rows = {}
for o in bpy.data.objects:
    if o.type == "MESH":
        at = [o.matrix_world @ v.co for v in o.data.vertices]
        rows[o.name] = [[min(p[k] for p in at) for k in range(3)], [max(p[k] for p in at) for k in range(3)], [m.name for m in o.data.materials]]
lamps = {o.name: [o.data.type, o.data.energy, list(o.matrix_world.translation), (o.matrix_world.to_scale()[0] * getattr(o.data, "size", 0))] for o in bpy.data.objects if o.type == "LIGHT"}
print("TOLD " + json.dumps({"parts": rows, "lamps": lamps, "camera": list(bpy.context.scene.camera.matrix_world.translation)}))
bpy.ops.export_scene.gltf(filepath=bpy.data.filepath.replace("Shop.blend", "Shelf.glb"))
"""


def test_size_and_place_survive_the_trip_through_blender(real):
    exe = export.blender_exe()
    if not exe:
        pytest.skip("no Blender here")
    out = real.tools["bob_to_blender"](project="Shop")
    assert out["ok"] and out["parts"] == 2, out
    done = subprocess.run([exe, "--background", "--factory-startup", out["file"], "--python-expr", CHECK], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0)
    told = json.loads(next(line for line in done.stdout.splitlines() if line.startswith("TOLD "))[5:])
    assert told["parts"]["mug"] == [pytest.approx([-0.4, -0.4, 0], abs=1e-5), pytest.approx([0.4, 0.4, 0.8], abs=1e-5), ["glaze"]]
    assert told["parts"]["shelf"] == [pytest.approx([-0.7, -0.3, -0.04], abs=1e-5), pytest.approx([1.3, 0.3, 0], abs=1e-5), ["walnut"]]
    area, point = told["lamps"]["area_0"], told["lamps"]["point_1"]
    assert area[0] == "AREA" and area[1] == pytest.approx(0.03, rel=1e-4) and area[2] == pytest.approx([-1, -1, 2]) and area[3] == pytest.approx(0.5, rel=1e-4)
    assert point[:2] == ["POINT", pytest.approx(0.02, rel=1e-4)] and told["camera"] == pytest.approx([2.4, -2.6, 1.8])
    back = real.tools["bob_from_blender"](project="Shop", file=out["file"].replace("Shop.blend", "Shelf.glb"))
    assert back["ok"] and back["line"] == 'shelf = load("parts/shelf.glb") | scale(100)', back
    projects.save_script("Shop", f'units("cm")\n{back["line"]}\n')
    model = tools._bob(["eval", "--json", "main.pipe"], projects.folder("Shop"))
    assert model["parts"]["shelf"]["bbox_min"] == pytest.approx([-70, -40, -4], abs=0.01)
    assert model["parts"]["shelf"]["bbox_max"] == pytest.approx([130, 40, 80], abs=0.01)
