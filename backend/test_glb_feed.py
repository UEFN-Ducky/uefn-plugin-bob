"""The feed that the 3D view reads. The GLBs are built here the way Bob writes them, so no program is needed;
``BOB_EXE`` (a path to Bob) adds the comparison with the boxes Bob itself reports."""

from __future__ import annotations

import json
import math
import os
import struct
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import glb_feed  # noqa: E402

PNG = (b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">IIBBBBB", 2, 3, 8, 2, 0, 0, 0) + b"rest")


def box(lo, hi):
    """(points, normals, corners) of a box in Bob's own space, Y up like the file."""
    pos, nor, idx = [], [], []
    for axis in range(3):
        for side in (0, 1):
            a, b = [k for k in range(3) if k != axis]
            first = len(pos)
            for u, v in ((0, 0), (1, 0), (1, 1), (0, 1)):
                p = [0.0] * 3
                p[axis], p[a], p[b] = (lo, hi)[side][axis], (lo, hi)[u][a], (lo, hi)[v][b]
                pos.append((p[0], p[2], -p[1]))
                n = [0.0] * 3
                n[axis] = 1.0 if side else -1.0
                nor.append((n[0], n[2], -n[1]))
            idx += [first, first + 1, first + 2, first, first + 2, first + 3]
    return pos, nor, idx


class Maker:
    def __init__(self):
        self.doc = {"asset": {"version": "2.0", "generator": "bob"}, "scene": 0, "scenes": [{"nodes": []}], "nodes": [], "meshes": [],
                    "materials": [], "accessors": [], "bufferViews": []}
        self.bin = b""

    def view(self, raw):
        self.bin += bytes(-len(self.bin) % 4)
        self.doc["bufferViews"].append({"buffer": 0, "byteOffset": len(self.bin), "byteLength": len(raw)})
        self.bin += raw
        return len(self.doc["bufferViews"]) - 1

    def rows(self, values, kind, width):
        flat = [v for row in values for v in (row if isinstance(row, tuple) else (row,))]
        self.doc["accessors"].append({"bufferView": self.view(struct.pack(f"<{len(flat)}{'f' if kind == 5126 else 'H'}", *flat)),
                                      "componentType": kind, "count": len(values), "type": width})
        return len(self.doc["accessors"]) - 1

    def mesh(self, shape, material, uv=None):
        pos, nor, idx = shape
        has = {"POSITION": self.rows(pos, 5126, "VEC3"), "NORMAL": self.rows(nor, 5126, "VEC3")}
        if uv:
            has["TEXCOORD_0"] = self.rows(uv, 5126, "VEC2")
        part = {"attributes": has, "indices": self.rows(idx, 5123, "SCALAR"), "material": material}
        self.doc["meshes"].append({"primitives": [part]})
        return len(self.doc["meshes"]) - 1

    def node(self, top=True, **row):
        self.doc["nodes"].append(row)
        if top:
            self.doc["scenes"][0]["nodes"].append(len(self.doc["nodes"]) - 1)
        return len(self.doc["nodes"]) - 1

    def material(self, name, color=(1, 1, 1, 1), **more):
        self.doc["materials"].append({"name": name, "pbrMetallicRoughness": {"baseColorFactor": list(color), "metallicFactor": 0, "roughnessFactor": 0.3}, **more})
        return len(self.doc["materials"]) - 1

    def light(self, at, **row):
        rows = self.doc.setdefault("extensions", {}).setdefault("KHR_lights_punctual", {"lights": []})["lights"]
        rows.append(row)
        self.node(name=f"light_{len(rows) - 1}", translation=[at[0], at[2], -at[1]], extensions={"KHR_lights_punctual": {"light": len(rows) - 1}})

    def glb(self):
        text = json.dumps(self.doc).encode()
        text += b" " * (-len(text) % 4)
        data = self.bin + bytes(-len(self.bin) % 4)
        body = struct.pack("<I4s", len(text), b"JSON") + text + struct.pack("<I4s", len(data), b"BIN\0") + data
        return struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body


BOXES = {"body": ((-0.4, -0.4, 0.0), (0.72, 0.4, 0.8)), "floor": ((-1.5, -1.5, -0.1), (1.5, 1.5, 0.0)), "lamp": ((0.9, 0.9, 1.4), (1.1, 1.1, 1.6))}


def mug(body_top=0.8, glaze=(0.6, 0.03, 0.01, 1)):
    m = Maker()
    paints = [m.material("glaze", glaze, extensions={"KHR_materials_clearcoat": {"clearcoatFactor": 0.6, "clearcoatRoughnessFactor": 0.05}}),
              m.material("oak", (0.2, 0.08, 0.02, 1), extras={"bob_shader": "wood", "bob_color": [0.3, 0.1, 0]}),
              m.material("bulb", emissiveFactor=[1, 0.6, 0.2], extensions={"KHR_materials_emissive_strength": {"emissiveStrength": 4}})]
    for (name, (lo, hi)), paint in zip(BOXES.items(), paints):
        hi = (*hi[:2], body_top) if name == "body" else hi
        m.node(name=name, mesh=m.mesh(box(lo, hi), paint))
    return m


def read(path):
    raw = path.read_bytes()
    size = struct.unpack_from("<I", raw)[0]
    return json.loads(raw[4:4 + size]), raw[4 + size:]


def head_of(run):
    return json.loads((run.runs / f"{run.name}.json").read_text(encoding="utf-8"))


def box_of(run, o):
    """The part's box in the view: its points where its matrix puts them."""
    about, body = read(run.blobs / glb_feed.blob_name(o["mesh"]))
    pos, m = struct.unpack_from(f"<{about['verts'] * 3}f", body), o["matrix"]
    points = [[sum(m[k * 4 + r] * p for k, p in enumerate((*pos[i:i + 3], 1.0))) for r in range(3)] for i in range(0, len(pos), 3)]
    return [min(p[k] for p in points) for k in range(3)], [max(p[k] for p in points) for k in range(3)]


def test_the_mug_stands_where_bob_says(tmp_path):
    run = glb_feed.Run(tmp_path, script="mug", agent="Potter")
    assert run.update(mug().glb()) == {"parts": ["body", "floor", "lamp"], "changed": ["body", "floor", "lamp"], "gone": []}
    head = head_of(run)
    assert head["agent"] == "Potter" and head["script"] == "mug" and not head["done"] and head["rev"] == 1
    for o in head["objects"]:
        lo, hi = box_of(run, o)
        assert lo == pytest.approx(BOXES[o["id"]][0], abs=1e-5) and hi == pytest.approx(BOXES[o["id"]][1], abs=1e-5)
    about, body = read(run.blobs / glb_feed.blob_name(head["objects"][0]["mesh"]))
    assert about["layers"] == [] and about["groups"] == [[0, 36, 0]]
    assert len(body) == about["verts"] * 20 + about["tris"] * 12
    up = [struct.unpack_from("<4h", body, about["verts"] * 12 + i * 8) for i in range(about["verts"])]
    assert (0, 0, 32767, 0) in up and (0, -32767, 0, 0) in up
    run.finish()
    assert head_of(run)["done"] and head_of(run)["rev"] == 2 and len(head_of(run)["objects"]) == 3


def test_one_changed_part_writes_one_mesh(tmp_path):
    run = glb_feed.Run(tmp_path, script="mug")
    run.update(mug().glb())
    before = {p.name for p in run.blobs.iterdir()}
    assert run.update(mug(body_top=0.9).glb()) == {"parts": ["body", "floor", "lamp"], "changed": ["body"], "gone": []}
    assert len({p.name for p in run.blobs.iterdir()} - before) == 1
    assert run.update(mug(body_top=0.9).glb())["changed"] == []
    assert run.update(mug(body_top=0.9, glaze=(0, 0, 1, 1)).glb())["changed"] == ["body"], "a new color counts too"
    lines = [json.loads(x) for x in (run.runs / f"{run.name}.log").read_text(encoding="utf-8").splitlines()]
    assert [[o["id"] for o in x["set"]] for x in lines] == [["body", "floor", "lamp"], ["body"], []] and list(lines[2]["materials"]) == ["glaze"]
    again = glb_feed.Run(tmp_path, script="mug")
    assert again.name != run.name
    count = len(list(run.blobs.iterdir()))
    again.update(mug().glb())
    assert len(list(run.blobs.iterdir())) == count, "an earlier run wrote these shapes"


def test_a_part_that_went(tmp_path):
    run = glb_feed.Run(tmp_path, script="mug")
    run.update(mug().glb())
    less = mug()
    less.doc["scenes"][0]["nodes"].pop()
    assert run.update(less.glb())["gone"] == ["lamp"]


def test_copies_share_a_mesh_and_groups_move_theirs(tmp_path):
    m = Maker()
    mesh = m.mesh(box((0, 0, 0), (1, 2, 3)), m.material("steel"))
    # Bob's inst(rot=(0,0,90), at=(5,0,0)): x -> y, written for Y up.
    turned = m.node(name="peg", mesh=mesh, matrix=[0, 0, -1, 0, 0, 1, 0, 0, 1, 0, 0, 0, 5, 0, 0, 1])
    m.node(name="peg", mesh=mesh)
    leaf = m.node(top=False, name="leaf", mesh=mesh, translation=[0, 1, 0])
    m.node(name="units", scale=[0.5] * 3, children=[leaf])
    run = glb_feed.Run(tmp_path, script="s")
    assert run.update(m.glb())["parts"] == ["peg", "peg.001", "leaf"] and turned == 0
    objects = head_of(run)["objects"]
    assert len({o["mesh"] for o in objects}) == 1 and len(list(run.blobs.iterdir())) == 1
    assert box_of(run, objects[0]) == (pytest.approx([3, 0, 0]), pytest.approx([5, 1, 3]))
    assert box_of(run, objects[2]) == (pytest.approx([0, 0, 0.5]), pytest.approx([0.5, 1, 2]))


def test_materials_are_principled_graphs_with_their_pictures(tmp_path):
    m = Maker()
    picture = m.view(PNG)
    m.doc["images"] = [{"mimeType": "image/png", "bufferView": picture}]
    m.doc["textures"] = [{"source": 0}]
    one = m.material("glaze", (0.5, 1, 1, 0.4), emissiveFactor=[1, 0.5, 0], normalTexture={"index": 0, "scale": 2}, extensions={
        "KHR_materials_emissive_strength": {"emissiveStrength": 4}, "KHR_materials_clearcoat": {"clearcoatFactor": 0.6, "clearcoatRoughnessFactor": 0.05},
        "KHR_materials_transmission": {"transmissionFactor": 0.9}, "KHR_materials_ior": {"ior": 1.33}})
    m.doc["materials"][one]["pbrMetallicRoughness"].update(baseColorTexture={"index": 0}, metallicRoughnessTexture={"index": 0})
    m.node(name="cup", mesh=m.mesh(box((0, 0, 0), (1, 1, 1)), one, uv=[(0.25, 0.0)] * 24))
    run = glb_feed.Run(tmp_path, script="s")
    run.update(m.glb())
    head = head_of(run)
    paint = head["materials"]["glaze"]
    nodes = paint["graph"]["nodes"]
    top = nodes[paint["graph"]["surface"]["n"]]
    inputs = {i["k"]: i for i in top["i"]}
    assert top["t"] == "BSDF_PRINCIPLED" and all(i["n"] < n for n, row in enumerate(nodes) for i in row["i"] if "n" in i)
    assert inputs["Alpha"]["v"] == 0.4 and inputs["Emission Strength"]["v"] == 4 and inputs["Coat Weight"]["v"] == 0.6
    assert inputs["IOR"]["v"] == 1.33 and inputs["Transmission Weight"]["v"] == 0.9
    assert nodes[inputs["Base Color"]["n"]]["p"]["blend_type"] == "MULTIPLY" and nodes[inputs["Normal"]["n"]]["t"] == "NORMAL_MAP"
    assert len(paint["images"]) == 2 and sum(k.endswith("|srgb") for k in paint["images"]) == 1
    about, body = read(run.blobs / glb_feed.blob_name(paint["images"][0]))
    assert (about["w"], about["h"], about["file"]) == (2, 3, True) and body == PNG
    about, body = read(run.blobs / glb_feed.blob_name(head["objects"][0]["mesh"]))
    assert about["layers"] == [{"names": [["uv", ""]], "width": 2, "half": False}]
    assert struct.unpack_from("<2f", body, about["verts"] * 20 + about["tris"] * 12) == (0.25, 1.0)


def test_bobs_own_patterns_show_as_their_color(tmp_path):
    run = glb_feed.Run(tmp_path, script="mug")
    run.update(mug().glb())
    oak = head_of(run)["materials"]["oak"]
    assert oak["color"] == [0.2, 0.08, 0.02] and [n["t"] for n in oak["graph"]["nodes"]] == ["BSDF_PRINCIPLED"]


def lit():
    m = mug()
    m.light((1, -1, 2), name="point_0", type="point", color=[1, 0.45, 0.13], intensity=300 / (4 * math.pi))
    m.light((-2, -2, 3), name="area_1", type="spot", color=[1, 1, 1], intensity=400 / (2 * math.pi), spot={"innerConeAngle": 0, "outerConeAngle": 1.5707})
    m.light((0, -3, 3), name="spot_2", type="spot", color=[1, 1, 1], intensity=500 / (4 * math.pi), spot={"innerConeAngle": 0.3, "outerConeAngle": 0.4})
    return m


SCRIPT = """
x = 5 # light("sun")
light("point", at=(1,-1,2), color=(1,0.7,0.4), power=300, radius=0.2)
light("area", at=(-2,-2,3), look=(0,0,0), power=400, size=(1.5, 0.5))
light("spot", at=(0,-3,3), angle=2*deg, power=500)
"""


def test_a_warm_lamp_keeps_place_color_and_power(tmp_path):
    run = glb_feed.Run(tmp_path, script="mug")
    run.update(lit().glb(), SCRIPT)
    head = head_of(run)
    point, area, spot = head["lamps"]
    assert point["type"] == "POINT" and point["matrix"][12:15] == [1, -1, 2] and point["radius"] == 0.2
    assert point["power"] == pytest.approx([300, 135, 39], rel=1e-4)
    assert area["type"] == "AREA" and area["power"][0] == pytest.approx(400) and area["size"] == [1.5, 0.5]
    assert spot["type"] == "SPOT" and spot["cone"] == pytest.approx(0.8) and spot["blend"] == pytest.approx(0.25)
    assert head["world"]["color"] == [0.55] * 3, "lamps of the script's own stand in Bob's gray studio"
    run.update(lit().glb())
    assert head_of(run)["lamps"][1]["size"] == [1.0, 1.0], "without the script: Bob's own size"


def test_lamps_shine_the_way_they_look(tmp_path):
    m = mug()
    half = math.sin(math.pi / 4)
    m.light((0, 0, 4), name="sun_0", type="directional", color=[1, 1, 1], intensity=3)
    m.doc["nodes"][-1]["rotation"] = [-half, 0, 0, half]  # straight down
    run = glb_feed.Run(tmp_path, script="s")
    run.update(m.glb())
    sun = head_of(run)["lamps"][0]
    assert sun["type"] == "SUN" and sun["power"] == [3, 3, 3] and [-v for v in sun["matrix"][8:11]] == pytest.approx([0, 0, -1], abs=1e-6)


def test_sky_camera_and_tone_curve(tmp_path):
    m = lit()
    m.light((0, 0, 0), name="sun_3", type="directional", color=[1, 0.95, 0.88], intensity=3)
    m.doc["cameras"] = [{"type": "perspective", "perspective": {"yfov": 0.61}}]
    m.node(name="camera", camera=0, translation=[2.4, 1.8, 2.6])
    run = glb_feed.Run(tmp_path, script="mug")
    run.update(m.glb(), SCRIPT + 'world(sun=(0.3,-0.4,0.8), top=(0,0,0), horizon="#ffffff", sun_size=4)\nrender(tonemap="agx", exposure=-0.5)')
    head = head_of(run)
    assert head["view"]["transform"] == "agx" and head["view"]["exposure"] == -0.5
    assert head["view"]["camera"]["fov"] == 0.61 and head["view"]["camera"]["matrix"][12:15] == [2.4, -2.6, 1.8]
    assert head["lamps"][3]["angle"] == pytest.approx(math.radians(4), abs=1e-5)
    graph = head["world"]["graph"]
    assert graph["nodes"][graph["surface"]["n"]]["t"] == "BACKGROUND" and len(graph["nodes"]) > 1
    ramp = next(n["p"]["ramp"] for n in graph["nodes"] if n["t"] == "VALTORGB")
    assert ramp[-1][1:4] == [0, 0, 0] and next(r for r in ramp if r[0] == 0.5)[1:4] == [1, 1, 1]
    run.update(m.glb(), SCRIPT + "sky(sun=(0.3,-0.4,0.8), physical=2)")
    ramp = next(n["p"]["ramp"] for n in head_of(run)["world"]["graph"]["nodes"] if n["t"] == "VALTORGB")
    assert ramp[-1][3] > ramp[-1][1] > 0, "a clear sky is blue"


def test_nobody_lit_it(tmp_path):
    run = glb_feed.Run(tmp_path, script="mug")
    run.update(mug().glb())
    head = head_of(run)
    assert head["lamps"] == [] and head["world"] is None and head["view"]["transform"] == "aces"


def test_old_files_go_and_a_broken_file_says_so(tmp_path):
    old = tmp_path / "blobs" / "old.bin"
    old.parent.mkdir()
    old.write_bytes(b"x")
    os.utime(old, (1, 1))
    run = glb_feed.Run(tmp_path, script="s")
    assert not old.exists()
    for raw in (b"", b"no model", mug().glb()[:200]):
        with pytest.raises(ValueError, match="whole GLB"):
            run.update(raw)
    run.finish()
    assert not list(run.runs.iterdir()), "nothing was shown yet"


@pytest.mark.skipif(not os.environ.get("BOB_EXE"), reason="BOB_EXE names no Bob")
def test_the_boxes_bob_reports(tmp_path):
    script = """
_cavity = cyl(0.34, 0.8, z0=0.06)
body = cyl(0.4, 0.8, z0=0) | add(torus(0.22, 0.05, rot=(90,0,0), at=(0.45,0,0.4))) | cut(_cavity) | pivot((1,0,0))
floor = box(3, 3, 0.1, z0=-0.1) | mat("oak", shader="wood")
lamp = sphere(0.1, at=(1,1,1.5))
group("shop/lamps", ["lamp"], pivot=(0,0,1))
lamp2 = inst(lamp, at=(-1,-1,0.2), rot=(0,30,40), scale=0.5)
units("cm")
"""
    (tmp_path / "mug.pipe").write_text(script, encoding="utf-8")
    done = subprocess.run([os.environ["BOB_EXE"], "eval", "--full", "--scene", "--out", "mug.glb", "mug.pipe"], cwd=tmp_path, capture_output=True, text=True)
    told = json.loads(done.stdout)
    assert told["ok"], told
    run = glb_feed.Run(tmp_path / "live", script="mug")
    assert set(run.update((tmp_path / "mug.glb").read_bytes())["parts"]) == set(told["parts"])
    for o in head_of(run)["objects"]:
        lo, hi = box_of(run, o)
        row = told["parts"][o["id"]]
        assert lo == pytest.approx([v / 100 for v in row["bbox_min"]], abs=1e-5) and hi == pytest.approx([v / 100 for v in row["bbox_max"]], abs=1e-5)
