"""Bob's GLB as the live scene of the 3D view.

The view reads ``<base>/runs/<ms>-<n>.json`` (+ ``.log``) and ``<base>/blobs/<hash>.bin``, the format
that headless Blender runs write too. Bob's GLB is Y up; the feed is Z up, in metres, with matrices
column by column.

Standard library only: the app has no numpy for sure. Shapes and pictures are named by a hash of what
is in them, so each one is converted and written once.
"""

from __future__ import annotations

import ast
import hashlib
import itertools
import json
import math
import os
import re
import struct
import sys
import threading
import time
from array import array
from collections.abc import Iterator
from pathlib import Path
from typing import Any

KEEP_S = 3 * 24 * 3600
KEEP_BYTES = 3 * 1024 * 1024 * 1024

_KINDS = {5120: "b", 5121: "B", 5122: "h", 5123: "H", 5125: "I", 5126: "f"}  # glTF number types
_WIDTHS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}
_UNIT = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
_TO_Z_UP = [1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, -1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0]
_TO_Y_UP = [1.0, 0.0, 0.0, 0.0, 0.0, 0.0, -1.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0]
_count = itertools.count()


# ----------------------------------------------------------------------------------- the file


class Glb:
    """One GLB: ``json`` and the numbers behind its accessors."""

    def __init__(self, raw: bytes) -> None:
        try:
            magic, _version, size = struct.unpack_from("<4sII", raw)
            if magic != b"glTF" or size > len(raw):
                raise ValueError
            at, self.json, self.bin = 12, {}, memoryview(b"")
            while at + 8 <= size:
                length, kind = struct.unpack_from("<I4s", raw, at)
                body = memoryview(raw)[at + 8:at + 8 + length]
                if kind == b"JSON":
                    self.json: dict[str, Any] = json.loads(bytes(body))
                elif kind == b"BIN\0":
                    self.bin = body
                at += 8 + length
            if not self.json:
                raise ValueError
        except (struct.error, ValueError) as exc:
            raise ValueError("This isn't a whole GLB file") from exc

    def view(self, index: int) -> memoryview:
        row = self.json["bufferViews"][index]
        at = row.get("byteOffset", 0)
        return self.bin[at:at + row["byteLength"]]

    def raw(self, index: int) -> bytes:
        """An accessor's numbers, one after the other."""
        row = self.json["accessors"][index]
        wide = struct.calcsize(_KINDS[row["componentType"]]) * _WIDTHS[row["type"]]
        step = self.json["bufferViews"][row["bufferView"]].get("byteStride", wide)
        body = self.view(row["bufferView"])[row.get("byteOffset", 0):]
        if step == wide:
            return bytes(body[:wide * row["count"]])
        return b"".join(bytes(body[i * step:i * step + wide]) for i in range(row["count"]))

    def numbers(self, index: int) -> array[Any]:
        out: array[Any] = array(_KINDS[self.json["accessors"][index]["componentType"]], self.raw(index))
        if sys.byteorder == "big":
            out.byteswap()
        return out

    def nodes(self) -> Iterator[tuple[dict[str, Any], list[float]]]:
        """Every node of the scene with its place in the world (Y up)."""
        doc = self.json
        todo = [(i, _UNIT) for i in reversed(doc["scenes"][doc.get("scene", 0)].get("nodes", ()))]
        while todo:
            index, above = todo.pop()
            node = doc["nodes"][index]
            place = multiply(above, _local(node))
            yield node, place
            todo += [(i, place) for i in reversed(node.get("children", ()))]


def multiply(a: list[float], b: list[float]) -> list[float]:
    """a * b, both column by column."""
    return [sum(a[k * 4 + r] * b[c * 4 + k] for k in range(4)) for c in range(4) for r in range(4)]


def _local(node: dict[str, Any]) -> list[float]:
    if "matrix" in node:
        return [float(v) for v in node["matrix"]]
    x, y, z, w = node.get("rotation", (0.0, 0.0, 0.0, 1.0))
    a, b, c = node.get("scale", (1.0, 1.0, 1.0))
    return [
        (1 - 2 * (y * y + z * z)) * a, 2 * (x * y + z * w) * a, 2 * (x * z - y * w) * a, 0.0,
        2 * (x * y - z * w) * b, (1 - 2 * (x * x + z * z)) * b, 2 * (y * z + x * w) * b, 0.0,
        2 * (x * z + y * w) * c, 2 * (y * z - x * w) * c, (1 - 2 * (x * x + y * y)) * c, 0.0,
        *node.get("translation", (0.0, 0.0, 0.0)), 1.0,
    ]


def _tidy_numbers(values: list[float]) -> list[float]:
    # 9 places: a script in mm has a matrix of thousandths. + 0.0: never -0.
    return [round(v, 9) + 0.0 for v in values]


# ---------------------------------------------------------------------------------- the shapes


def _bytes(numbers: array[Any]) -> bytes:
    if sys.byteorder == "big":
        numbers = numbers[:]
        numbers.byteswap()
    return numbers.tobytes()


def _z_up(points: array[Any]) -> array[Any]:
    out = array("f", points)
    out[1::3] = array("f", [-v for v in points[2::3]])
    out[2::3] = points[1::3]
    return out


def _shorts(normals: array[Any]) -> array[Any]:
    """Normals as the view has them: four shorts each, the last one 0."""
    out = array("h", bytes(len(normals) // 3 * 8))
    for k in range(3):
        row = normals[k::3]
        try:
            out[k::4] = array("h", [round(v * 32767) for v in row])
        except (ValueError, OverflowError):
            out[k::4] = array("h", [round(max(-1.0, min(1.0, v)) * 32767) if math.isfinite(v) else 0 for v in row])
    return out


def _half_colors(glb: Glb, index: int) -> bytes:
    row = glb.json["accessors"][index]
    most = {5121: 255.0, 5123: 65535.0}.get(row["componentType"], 1.0)
    values = [v / most for v in glb.numbers(index)]
    if row["type"] == "VEC3":
        values = [v for i in range(0, len(values), 3) for v in (*values[i:i + 3], 1.0)]
    return struct.pack(f"<{len(values)}e", *values)


def mesh_key(glb: Glb, mesh: dict[str, Any]) -> str:
    digest = hashlib.blake2b(b"bob1", digest_size=10)
    for part in mesh["primitives"]:
        for name in ("POSITION", "NORMAL", "TEXCOORD_0", "COLOR_0"):
            digest.update(name.encode())
            if name in part["attributes"]:
                digest.update(glb.raw(part["attributes"][name]))
        if "indices" in part:
            digest.update(glb.raw(part["indices"]))
    return "mesh:" + digest.hexdigest()


def pack_mesh(glb: Glb, mesh: dict[str, Any]) -> bytes:
    """One mesh as a blob. Each primitive is one group with its own material slot."""
    parts = mesh["primitives"]
    pos, nor, idx, groups = array("f"), array("h"), array("I"), []
    layers: list[tuple[str, dict[str, Any], list[bytes]]] = []
    if any("TEXCOORD_0" in p["attributes"] for p in parts):
        layers.append(("TEXCOORD_0", {"names": [["uv", ""]], "width": 2, "half": False}, []))
    if any("COLOR_0" in p["attributes"] for p in parts):
        layers.append(("COLOR_0", {"names": [["attr", ""], ["attr", "Color"]], "width": 4, "half": True}, []))
    for slot, part in enumerate(parts):
        has = part["attributes"]
        first, points = len(pos) // 3, glb.numbers(has["POSITION"])
        count = len(points) // 3
        corners = array("I", glb.numbers(part["indices"])) if "indices" in part else array("I", range(count))
        pos += _z_up(points)
        nor += _shorts(_z_up(glb.numbers(has["NORMAL"]))) if "NORMAL" in has else array("h", (0, 0, 32767, 0) * count)
        groups.append([len(idx), len(corners), slot])
        idx += array("I", [first + i for i in corners]) if first else corners
        for name, about, rows in layers:
            if name not in has:
                rows.append(bytes(count * about["width"] * (2 if about["half"] else 4)))
            elif name == "TEXCOORD_0":
                uv = array("f", glb.numbers(has[name]))
                uv[1::2] = array("f", [1.0 - v for v in uv[1::2]])
                rows.append(_bytes(uv))
            else:
                rows.append(_half_colors(glb, has[name]))
    about = {"verts": len(pos) // 3, "tris": len(idx) // 3, "layers": [a for _n, a, _r in layers], "simplified": False, "groups": groups}
    return _pack(about, [_bytes(pos), _bytes(nor), _bytes(idx), *(r for _n, _a, rows in layers for r in rows)])


def _pack(about: dict[str, Any], raw: list[bytes]) -> bytes:
    text = json.dumps(about).encode()
    return struct.pack("<I", len(text)) + text + b"".join(raw)


# ------------------------------------------------------------------------------- the materials


class _Nodes:
    """Blender's nodes as plain data, each after the ones it reads (the view makes shaders of them)."""

    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def add(self, kind: str, out: str, inputs: list[dict[str, Any]], out_type: str = "VALUE", **settings: Any) -> dict[str, Any]:
        self.rows.append({"t": kind, "p": settings, "i": inputs})
        return {"n": len(self.rows) - 1, "s": out, "t": out_type}

    def times(self, a: dict[str, Any], factor: float) -> dict[str, Any]:
        if factor == 1:
            return a
        return self.add("MATH", "Value", [_put("Value", a), _number("Value", factor), _number("Value", 0.0)], operation="MULTIPLY", use_clamp=False)


def _number(name: str, value: float) -> dict[str, Any]:
    return {"k": name, "v": float(value), "t": "VALUE"}


def _color(name: str, value: list[float]) -> dict[str, Any]:
    return {"k": name, "v": [round(v, 6) for v in [*value, 1.0][:4]], "t": "RGBA"}


def _put(name: str, ref: dict[str, Any]) -> dict[str, Any]:
    return {"k": name, **ref}


class _Paint:
    """One glTF material as the view's: a Principled shader with its pictures."""

    def __init__(self, glb: Glb, row: dict[str, Any]) -> None:
        self.glb, self.nodes, self.images = glb, _Nodes(), {}
        flat, more = row.get("pbrMetallicRoughness", {}), row.get("extensions", {})
        base = [float(v) for v in flat.get("baseColorFactor", (1, 1, 1, 1))]
        metal, rough = float(flat.get("metallicFactor", 1)), float(flat.get("roughnessFactor", 1))
        glow = [float(v) for v in row.get("emissiveFactor", (0, 0, 0))]
        power = float(more.get("KHR_materials_emissive_strength", {}).get("emissiveStrength", 1))
        self.inputs = [
            self._tinted("Base Color", flat.get("baseColorTexture"), base[:3]),
            _number("Metallic", metal), _number("Roughness", rough), _number("Alpha", base[3]),
        ]
        if "metallicRoughnessTexture" in flat:
            both = self._parts(flat["metallicRoughnessTexture"])
            self.inputs[1] = _put("Metallic", self.nodes.times({**both, "s": "Blue"}, metal))
            self.inputs[2] = _put("Roughness", self.nodes.times({**both, "s": "Green"}, rough))
        if any(glow):
            self.inputs += [self._tinted("Emission Color", row.get("emissiveTexture"), glow), _number("Emission Strength", power)]
        if "normalTexture" in row:
            seen = self._picture(row["normalTexture"], False)
            self.inputs.append(_put("Normal", self.nodes.add(
                "NORMAL_MAP", "Normal", [_number("Strength", row["normalTexture"].get("scale", 1)), _put("Color", seen)], "VECTOR", space="TANGENT", uv_map="")))
        coat = more.get("KHR_materials_clearcoat", {})
        if coat.get("clearcoatFactor"):
            weight = _number("Coat Weight", coat["clearcoatFactor"])
            if "clearcoatTexture" in coat:
                weight = _put("Coat Weight", self.nodes.times({**self._parts(coat["clearcoatTexture"]), "s": "Red"}, coat["clearcoatFactor"]))
            self.inputs += [weight, _number("Coat Roughness", coat.get("clearcoatRoughnessFactor", 0)), _number("Coat IOR", 1.5)]
        self.inputs.append(_number("IOR", more.get("KHR_materials_ior", {}).get("ior", 1.5)))
        through = more.get("KHR_materials_transmission", {}).get("transmissionFactor", 0)
        if through:
            self.inputs.append(_number("Transmission Weight", through))
        sheen = more.get("KHR_materials_sheen", {}).get("sheenColorFactor", (0, 0, 0))
        if max(sheen) > 0:
            self.inputs += [_number("Sheen Weight", max(sheen)), _color("Sheen Tint", [v / max(sheen) for v in sheen]),
                            _number("Sheen Roughness", more["KHR_materials_sheen"].get("sheenRoughnessFactor", 0.5))]
        surface = self.nodes.add("BSDF_PRINCIPLED", "BSDF", self.inputs, "SHADER")
        self.material = {
            "color": [round(v, 6) for v in base[:3]], "metal": metal, "rough": rough, "alpha": 1.0, "blend": False, "cull": False,
            "graph": {"nodes": self.nodes.rows, "surface": surface}, "images": sorted(self.images),
        }
        if any(glow):
            self.material["glow"] = [round(v * power, 6) for v in glow]

    def _picture(self, ref: dict[str, Any], srgb: bool) -> dict[str, Any]:
        doc = self.glb.json
        row = doc["images"][doc["textures"][ref["index"]]["source"]]
        raw = bytes(self.glb.view(row["bufferView"]))
        key = f"img:{hashlib.blake2b(raw, digest_size=12).hexdigest()}{'|srgb' if srgb else ''}"
        self.images[key] = (raw, srgb)
        return self.nodes.add("TEX_IMAGE", "Color", [], "RGBA", image=key, extension="REPEAT", interpolation="Linear", projection="FLAT", projection_blend=0.0)

    def _parts(self, ref: dict[str, Any]) -> dict[str, Any]:
        return self.nodes.add("SEPARATE_COLOR", "Red", [_put("Color", self._picture(ref, False))], mode="RGB")

    def _tinted(self, name: str, ref: dict[str, Any] | None, tint: list[float]) -> dict[str, Any]:
        """A color, or a picture times that color."""
        if ref is None:
            return _color(name, tint)
        seen = self._picture(ref, True)
        if all(v == 1 for v in tint):
            return _put(name, seen)
        return _put(name, self.nodes.add("MIX", "Result", [_number("Factor", 1.0), _put("A", seen), _color("B", tint)], "RGBA",
                                         data_type="RGBA", blend_type="MULTIPLY", factor_mode="UNIFORM", clamp_factor=True, clamp_result=False))


def pack_image(raw: bytes, srgb: bool) -> bytes:
    w, h = struct.unpack_from(">II", raw, 16)  # Bob writes PNG
    return _pack({"w": w, "h": h, "srgb": srgb, "file": True, "half": False}, [raw])


# ----------------------------------------------------------------- the light, from the script too
#
# A GLB has Bob's lamps and sun, but not the sky, the size of a lamp or the tone curve. Where the
# script says them in plain numbers they are read there; else Bob's own defaults count.


def _calls(source: str) -> Iterator[tuple[str, list[str], dict[str, str]]]:
    """(name, arguments by place, by name) of the script's light, sky and picture calls, as text."""
    names = {"light", "lamp", "sun", "world", "sky", "render", "settings", "photo"}
    quote, comment = "", False
    stack: list[list[Any]] = []  # open brackets, each [name, pieces, text so far]
    for at, c in enumerate(source):
        if comment:
            comment = c != "\n"
            continue
        if quote:
            quote = "" if c == quote else quote
        elif c in "\"'":
            quote = c
        elif c == "#":
            comment = True
            continue
        elif c in "([{":
            for row in stack:
                row[2] += c
            before = re.search(r"([A-Za-z_]\w*)\s*$", source[max(0, at - 40):at]) if c == "(" else None
            stack.append([before[1] if before else "", [], ""])
            continue
        elif c in ")]}" and stack:
            name, pieces, text = stack.pop()
            if name in names:
                by_place, by_name = [], {}
                for piece in filter(None, (p.strip() for p in [*pieces, text])):
                    key, eq, value = piece.partition("=")
                    if eq and key.strip().isidentifier():
                        by_name[key.strip()] = value.strip()
                    else:
                        by_place.append(piece)
                yield name, by_place, by_name
        elif c == "," and stack:
            stack[-1][1].append(stack[-1][2])
            stack[-1][2] = ""
            for row in stack[:-1]:
                row[2] += c
            continue
        for row in stack:
            row[2] += c


def _value(text: str | None, other: Any = None) -> Any:
    """What a plain number, text or tuple says; ``other`` for anything that has to be worked out."""
    try:
        return other if text is None else ast.literal_eval(text)
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        return {"true": True, "false": False}.get(str(text).lower(), other)


def _amount(row: dict[str, str], name: str, other: float) -> float:
    value = _value(row.get(name))
    return float(value) if isinstance(value, (int, float)) and math.isfinite(value) else other


def _light_color(text: str | None, other: list[float]) -> list[float]:
    """A color of the script (sRGB, or "#rrggbb") as light."""
    value = _value(text)
    if isinstance(value, str) and len(value) == 7 and value[0] == "#":
        try:
            value = [int(value[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        except ValueError:
            return other
    if not isinstance(value, (tuple, list)) or len(value) < 3 or not all(isinstance(v, (int, float)) for v in value[:3]):
        return other
    return [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in map(float, value[:3])]


class Light:
    """The lamps, the sky and the picture's settings: ``lamps``, ``world`` and ``view`` of the head."""

    def __init__(self, glb: Glb, source: str = "") -> None:
        calls = list(_calls(source))
        self.lamps: list[dict[str, Any]] = []
        self.view: dict[str, Any] = {"transform": "aces", "look": "None", "exposure": 0.0, "gamma": 1.0}
        self.world: dict[str, Any] | None = None
        rows = glb.json.get("extensions", {}).get("KHR_lights_punctual", {}).get("lights", [])
        said: dict[str, str] = {}
        for name, _by_place, by_name in calls:
            if name in ("world", "sky"):
                said.update(by_name)
            elif name in ("render", "settings", "photo"):
                self._picture(name, by_name)
        called = any(name in ("world", "sky") for name, _p, _n in calls)
        own = [(name, p, n) for name, p, n in calls if name in ("light", "lamp", "sun")]
        # The world's sun is the last lamp. With a lamp for each call, they are in the same order.
        skys = len(rows) == len(own) + 1 and rows[-1]["type"] == "directional"
        if not skys and len(rows) != len(own):
            own = []
        for node, place in glb.nodes():
            index = node.get("extensions", {}).get("KHR_lights_punctual", {}).get("light")
            # Lamps and cameras look along their own -Z in both worlds, so only the place turns.
            matrix = _tidy_numbers(multiply(_TO_Z_UP, place))
            if index is not None:
                hints = own[index][2] if index < len(own) else {"angle": said.get("sun_size", "2")}
                self.lamps.append(_lamp(rows[index], matrix, hints))
            elif "camera" in node:
                lens = glb.json["cameras"][node["camera"]].get("perspective", {})
                self.view["camera"] = {"matrix": matrix, "fov": round(lens.get("yfov", 0.7), 6)}
        sun = next((x for x in reversed(self.lamps) if x["type"] == "SUN"), None)
        if self.lamps or called:  # else nobody lit it: the view has its own studio
            self.world = _sky(said, called, sun)

    def _picture(self, name: str, row: dict[str, str]) -> None:
        if name == "photo" and self.view["transform"] == "aces":
            self.view["transform"] = "film"
        curve = _value(row.get("tonemap"), row.get("tonemap"))
        if curve in ("aces", "agx", "filmic", "none", "linear", "standard"):
            self.view["transform"] = "none" if curve in ("linear", "standard") else curve
        self.view["exposure"] = _amount(row, "exposure", self.view["exposure"])


def _lamp(row: dict[str, Any], matrix: list[float], hints: dict[str, str]) -> dict[str, Any]:
    kind = str(row.get("name") or row["type"]).rpartition("_")[0] or row["type"]
    kind = {"directional": "SUN", "spot": "AREA" if kind == "area" else "SPOT", "point": "POINT"}[row["type"]]
    # Bob writes watts per steradian: of a whole ball, or of half of it for its area lamps.
    power = row.get("intensity", 1.0) * {"SUN": 1.0, "AREA": 2 * math.pi}.get(kind, 4 * math.pi)
    unit = math.hypot(*matrix[:3])  # metres in one unit of the script
    out: dict[str, Any] = {
        "id": row.get("name") or kind.lower(), "type": kind, "power": [round(power * c, 6) for c in row.get("color", (1, 1, 1))],
        "matrix": matrix, "diffuse": 1.0, "shine": 1.0, "shadow": True, "even": True,
    }
    if kind == "SUN":
        out["angle"] = round(math.radians(_amount(hints, "angle", _amount(hints, "radius", 0.5))), 6)
    elif kind == "AREA":
        size = _value(hints.get("size"), 1.0)
        size = list(size) if isinstance(size, (tuple, list)) and len(size) == 2 else [size, size]
        out.update(round=False, size=[float(v) if isinstance(v, (int, float)) and v > 0 else 1.0 for v in size])
    else:
        out["radius"] = round(_amount(hints, "radius", 0.1) * unit, 6)
        if kind == "SPOT":
            spot = row.get("spot", {})
            outer = spot.get("outerConeAngle", math.pi / 4)
            out.update(cone=round(2 * outer, 6), blend=round(1 - spot.get("innerConeAngle", 0.0) / max(outer, 1e-9), 6))
    return out


def _sky(said: dict[str, str], called: bool, sun: dict[str, Any] | None) -> dict[str, Any]:
    """Bob's sky as a world: a ramp of colors from straight down to straight up."""
    if called or sun:
        flat = _light_color(said.get("color"), [])
        top, horizon, bottom = (_light_color(said.get(name), flat or other) for name, other in (
            ("top", [0.35, 0.5, 0.85]), ("horizon", [0.85, 0.88, 0.95]), ("bottom", [0.25, 0.23, 0.22])))
    else:  # lamps of the script's own stand in a gray studio
        top, horizon, bottom = [0.25] * 3, [0.55] * 3, [0.55] * 3
    strength, haze = _amount(said, "strength", 1.0), _amount(said, "physical", 0.0)
    glow, high = _light_color(said.get("glow"), [0.0] * 3), max(_amount(said, "glow_height", 0.12), 1e-3)
    ramp = []
    for z in (-1.0, -0.6, -0.3, -0.1, -0.03, -0.005, 0.0, 0.005, 0.02, 0.06, 0.13, 0.25, 0.45, 0.7, 1.0):
        if haze > 0 and sun:
            c = _air(z, sun, haze, strength, bottom)
        else:
            t, to = (z ** 0.6, top) if z >= 0 else ((-z) ** 0.4, bottom)
            c = [(a + (b - a) * t) * strength for a, b in zip(horizon, to)]
        lift = math.exp(-max(z, 0.0) / high)
        ramp.append([round(z / 2 + 0.5, 6), *(round(v + g * lift, 6) for v, g in zip(c, glow)), 1.0])
    nodes = _Nodes()
    way = nodes.add("TEX_COORD", "Generated", [], "VECTOR")
    up = nodes.add("SEPXYZ", "Z", [_put("Vector", way)])
    at = nodes.add("MATH", "Value", [_put("Value", up), _number("Value", 0.5), _number("Value", 0.5)], operation="MULTIPLY_ADD", use_clamp=True)
    color = nodes.add("VALTORGB", "Color", [_put("Fac", at)], "RGBA", ramp=ramp, ramp_mode="LINEAR", ramp_colors="RGB")
    surface = nodes.add("BACKGROUND", "Background", [_put("Color", color), _number("Strength", 1.0)], "SHADER")
    return {"color": [round(v * strength, 6) for v in horizon], "graph": {"nodes": nodes.rows, "surface": surface}, "images": []}


def _air(z: float, sun: dict[str, Any], haze: float, strength: float, bottom: list[float]) -> list[float]:
    """Bob's clear sky at this height, a quarter turn away from the sun."""
    blue, dust = (0.046, 0.108, 0.265), 0.021 * haze
    high, power = sun["matrix"][10], max(sun["power"])

    def clear(up: float, share: float) -> list[float]:
        up = max(up, 0.0) * 800
        air = math.sqrt(up * up + 1601) - up
        return [math.exp(-air * ((b + 0.023 * haze) * share + o)) for b, o in zip(blue, (0.03, 0.035, 0.002))]

    facing = z * high
    bend = 1.5776 - 1.52 * facing
    far = 1 - max(0.0, min(1.0, z))
    seen, lit, dusk = clear(z, 1.0), clear(high, far ** 4), clear(high, 0.15)
    t = max(0.0, min(1.0, (high + 0.12) / 0.12))
    bright = 4 * power * strength * t * t * (3 - 2 * t)
    c = [(b * 0.0597 * (1 + facing * facing) + dust * 0.0337 / bend ** 1.5) / (b + dust * 1.1) * (1 - s) * (a + d * 0.2) * bright
         for b, s, a, d in zip(blue, seen, lit, dusk)]
    level = 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    down = math.sqrt(max(-z, 0.0))
    return [a + (b * level - a) * down for a, b in zip(c, bottom)]


# ------------------------------------------------------------------------------------- the run


def blob_name(key: str) -> str:
    return hashlib.blake2b(key.encode(), digest_size=16).hexdigest() + ".bin"


def _write(path: Path, data: bytes) -> None:
    tmp = path.with_suffix(f".tmp{os.getpid()}-{threading.get_ident()}")
    tmp.write_bytes(data)
    for _ in range(50):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:  # Windows: the view is reading it this instant
            time.sleep(0.01)
    tmp.unlink(missing_ok=True)
    if not path.exists():
        raise OSError(f"{path.name} can't be written")


def _tidy(base: Path) -> None:
    files = []
    for folder in (base / "blobs", base / "runs"):
        with os.scandir(folder) as rows:
            for row in rows:
                try:
                    at = row.stat()
                except OSError:  # another run tidied it away
                    continue
                files.append((at.st_mtime, at.st_size, row.path))
    total, now = 0, time.time()
    for at, size, path in sorted(files, reverse=True):
        total += size
        if now - at > KEEP_S or total > KEEP_BYTES:
            try:
                os.unlink(path)
            except OSError:
                pass


class Run:
    """One agent's build in the view. Only meshes and pictures that are new are written."""

    def __init__(self, base: Path, *, script: str, agent: str = "") -> None:
        self.base, self.script, self.agent = Path(base), script, agent
        self.blobs, self.runs = self.base / "blobs", self.base / "runs"
        for folder in (self.blobs, self.runs):
            folder.mkdir(parents=True, exist_ok=True)
        _tidy(self.base)
        self.name = f"{int(time.time() * 1000)}-{os.getpid()}{next(_count):04d}"
        self.rev = 0
        self.head: dict[str, Any] = {}
        self._seen: set[str] = set()
        self._objects: dict[str, dict[str, Any]] = {}
        self._materials: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()

    def _missing(self, key: str) -> bool:
        if key in self._seen:
            return False
        self._seen.add(key)
        try:
            os.utime(self.blobs / blob_name(key))  # still in use: keep it
            return False
        except OSError:
            return True

    def update(self, glb: bytes, source: str = "") -> dict[str, Any]:
        """Shows this model now. Returns {parts: [names], changed: [names], gone: [names]}.

        ``source``: the script. What a GLB can't hold (the sky's colors, the size of lamps, the tone
        curve) is read from it."""
        with self._lock:
            return self._update(Glb(glb), source)

    def _update(self, glb: Glb, source: str) -> dict[str, Any]:
        doc = glb.json
        names, materials = [], {}
        for row in doc.get("materials", ()):
            paint = _Paint(glb, row)
            for key, (raw, srgb) in paint.images.items():
                if self._missing(key):
                    _write(self.blobs / blob_name(key), pack_image(raw, srgb))
            names.append(_free(row.get("name") or "material", materials))
            materials[names[-1]] = paint.material
        keys: dict[int, str] = {}
        objects: dict[str, dict[str, Any]] = {}
        for node, place in glb.nodes():
            index = node.get("mesh")
            if index is None:
                continue
            mesh = doc["meshes"][index]
            if index not in keys:
                keys[index] = mesh_key(glb, mesh)
                if self._missing(keys[index]):
                    _write(self.blobs / blob_name(keys[index]), pack_mesh(glb, mesh))
            name = _free(node.get("name") or mesh.get("name") or "part", objects)
            objects[name] = {
                "id": name, "mesh": keys[index], "wire": False,
                "materials": [names[p["material"]] if "material" in p else None for p in mesh["primitives"]],
                "matrix": _tidy_numbers(multiply(multiply(_TO_Z_UP, place), _TO_Y_UP)),
            }
        light = Light(glb, source)
        painted = {n for n, m in materials.items() if self._materials.get(n) != m}
        moved = [o for i, o in objects.items() if self._objects.get(i) != o]
        changed = [i for i, o in objects.items() if self._objects.get(i) != o or painted.intersection(o["materials"])]
        gone = [i for i in self._objects if i not in objects]
        if moved or gone or painted:
            line = {"at": time.time(), "set": moved, "gone": gone, "materials": {n: materials[n] for n in materials if n in painted}}
            with open(self.runs / f"{self.name}.log", "a", encoding="utf-8") as fh:
                fh.write(json.dumps(line) + "\n")
        self.head = {
            "view": light.view, "file": "", "scene": "Scene", "lamps": light.lamps, "world": light.world,
            "rays": {"thick": 0.2} if light.world else None,
            "objects": list(objects.values()), "materials": materials, "pending": 0, "skipped": 0,
        }
        self._objects, self._materials = objects, materials
        self._put(False)
        return {"parts": list(objects), "changed": changed, "gone": gone}

    def finish(self) -> None:
        """The agent is done; the model stays in the view."""
        with self._lock:
            if self.head:
                self._put(True)

    def _put(self, done: bool) -> None:
        self.rev += 1
        head = {**self.head, "rev": self.rev, "script": self.script, "agent": self.agent, "done": done, "at": time.time()}
        _write(self.runs / f"{self.name}.json", json.dumps(head).encode())


def _free(name: str, taken: dict[str, Any]) -> str:
    """``name``, or with a number behind it when another one has it."""
    if name not in taken:
        return name
    return next(n for n in (f"{name}.{i:03d}" for i in itertools.count(1)) if n not in taken)
