"""The view's own light and screen colors."""

from __future__ import annotations

import base64
import math
import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import look  # noqa: E402

sys.path.insert(0, str(look.FOLDER))
import make  # noqa: E402


def halves(row):
    raw = base64.b64decode(row["data"])
    return struct.unpack(f"<{len(raw) // 2}e", raw)


def shown(colors, color):
    """What the view's shader reads out of the cube, at the nearest step."""
    n, low, high = colors["size"], colors["low"], colors["high"]
    r, g, b = (round((math.log2(c + 2 ** low) - low) / (high - low) * (n - 1)) for c in color)
    return halves(colors)[((b * n + g) * n + r) * 4:][:3]


def test_the_light_is_a_studio_with_a_shadow():
    out = look.look()
    light = out["light"]
    rays = halves(light)
    assert out["ok"] and len(rays) == light["w"] * light["h"] * 4 and min(rays) >= 0 and max(rays) <= 10
    # The brightest spot is where the shadow's lamp stands: up, to the left and in front.
    best = max(range(0, len(rays), 4), key=lambda i: rays[i])
    x, y = best // 4 % light["w"], best // 4 // light["w"]
    up, around = ((y + 0.5) / light["h"] - 0.5) * math.pi, math.pi - (x + 0.5) / light["w"] * 2 * math.pi
    way = (math.cos(up) * math.cos(around), math.cos(up) * math.sin(around), math.sin(up))
    assert sum(a * b for a, b in zip(way, light["sun"]["from"])) > 0.9
    assert light["sun"]["from"][0] < 0 and light["sun"]["from"][1] < 0 and light["sun"]["from"][2] > 0
    assert len(light["soft"]) == 4 and all(v > 0 for v in light["soft"][0]) and light["soft"][3][0] > 0, "more light from above"


@pytest.mark.parametrize("curve", look.CURVES)
def test_colors_are_bobs(curve):
    colors = look.look({"transform": curve})["colors"]
    assert shown(colors, (0, 0, 0)) == pytest.approx([0, 0, 0], abs=0.03)
    step = 2 ** (-12 + 20 * 28 / 47) - 2 ** -12
    want = [make.srgb(v) for v in make.CURVES[curve]((step, step, 0.0))]
    assert shown(colors, (step, step, 0.0)) == pytest.approx(want, abs=1e-3)


def test_exposure_and_odd_wishes():
    plain, up = look.look({"transform": "agx"})["colors"], look.look({"transform": "agx", "exposure": 1})["colors"]
    step = 2 ** (-12 + 20 * 30 / 47) - 2 ** -12
    assert shown(up, (step / 2,) * 3) == shown(plain, (step,) * 3), "one stop more shows half the light the same"
    assert look.look({"transform": "AgX"})["colors"] == plain
    odd = look.look({"transform": "../x", "exposure": "nan", "light": "forest", "camera": {}})
    assert odd["ok"] and odd["colors"] == look.look()["colors"]


def test_small_and_made_by_make(tmp_path):
    assert sum(p.stat().st_size for p in look.FOLDER.iterdir() if p.is_file()) < 2_000_000
    make.colors(tmp_path / "none.bin", make.CURVES["none"])
    make.light(tmp_path / "light.bin")
    for name in ("none", "light"):  # the numbers, not the bytes: zlib differs from one Python to the next
        kept, there = look._read(name), look.FOLDER
        look.FOLDER = tmp_path
        try:
            about, data = look._read(name)
        finally:
            look.FOLDER = there
        assert about.keys() == kept[0].keys()
        assert halves({"data": data}) == pytest.approx(halves({"data": kept[1]}), abs=1e-3)


def test_missing_files_are_told(tmp_path, monkeypatch):
    monkeypatch.setattr(look, "FOLDER", tmp_path)
    assert look.look()["ok"] is False
