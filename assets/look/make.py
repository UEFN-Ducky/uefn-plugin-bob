"""Makes the files next to this one: ``py -3 make.py [folder]``.

``light.look``: the studio that Bob puts around a model nobody lit (``studio_rig`` and the gray sky in
Bob's render.rt), as a picture of all directions. ``<curve>.look``: a cube of what the screen shows for
a scene color, one for each tone curve Bob's renderer has. Everything is worked out here from Bob's
own numbers; nothing comes from another program's files.
"""

from __future__ import annotations

import json
import math
import struct
import sys
import zlib
from collections.abc import Callable
from pathlib import Path

SIZE, LOW, HIGH = 48, -12.0, 8.0  # the cube covers 2^LOW .. 2^HIGH, in even steps of brightness
WIDE, HIGH_UP = 256, 128
SKY_TOP, SKY_LOW, FLOOR = 0.03, 0.38, 0.3
# (place, watts, width, color) of the lamps around a model of radius 1.
LAMPS = (
    ((-2.6, -2.0, 2.6), 120.0, 2.0, (1.0, 0.97, 0.92)),
    ((3.0, -1.6, 1.2), 3.0, 2.0, (0.88, 0.93, 1.0)),
    ((0.6, 3.0, 2.4), 40.0, 1.6, (1.0, 1.0, 1.0)),
)
DIRECT = 0.4  # the part of the first lamp that comes from one direction, so the model casts a shadow

Vector = tuple[float, float, float]


def write(path: Path, about: dict[str, object], values: list[float]) -> None:
    head = json.dumps(about).encode()
    path.write_bytes(struct.pack("<I", len(head)) + head + zlib.compress(struct.pack(f"<{len(values)}e", *values), 9))


# ----------------------------------------------------------------------------------- the light


def _dot(a: Vector, b: Vector) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _unit(a: Vector) -> Vector:
    long = math.sqrt(_dot(a, a))
    return (a[0] / long, a[1] / long, a[2] / long)


def _cross(a: Vector, b: Vector) -> Vector:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _panels() -> list[tuple[Vector, Vector, Vector, float, float, Vector]]:
    """(toward it, across, up, half its width at distance 1, brightness, color) of each lamp."""
    out = []
    for n, (at, watts, wide, color) in enumerate(LAMPS):
        way = _unit(at)
        across = _unit(_cross((0.0, 0.0, 1.0), way))
        bright = watts / (math.pi * wide * wide) * (1 - DIRECT if n == 0 else 1)
        out.append((way, across, _cross(way, across), wide / 2 / math.sqrt(_dot(at, at)), bright, color))
    return out


def seen(way: Vector, panels: list[tuple[Vector, Vector, Vector, float, float, Vector]]) -> Vector:
    z = way[2]
    gray = SKY_LOW + (SKY_TOP - SKY_LOW) * z ** 0.6 if z >= 0 else SKY_LOW + (FLOOR - SKY_LOW) * (-z) ** 0.4
    for toward, across, up, half, bright, color in panels:
        far = _dot(way, toward)
        if far > 0 and abs(_dot(way, across)) < half * far and abs(_dot(way, up)) < half * far:
            return (bright * color[0], bright * color[1], bright * color[2])
    return (gray, gray, gray)


def light(path: Path) -> None:
    panels, values = _panels(), []
    soft = [[0.0] * 3 for _ in range(4)]
    for y in range(HIGH_UP):
        for x in range(WIDE):
            total = [0.0] * 3
            for sub in range(9):  # soft edges
                up = ((y + (sub // 3 + 0.5) / 3) / HIGH_UP - 0.5) * math.pi
                around = math.pi - (x + (sub % 3 + 0.5) / 3) / WIDE * 2 * math.pi
                c = seen((math.cos(up) * math.cos(around), math.cos(up) * math.sin(around), math.sin(up)), panels)
                total = [a + b / 9 for a, b in zip(total, c)]
            values += [*total, 1.0]
            up, around = ((y + 0.5) / HIGH_UP - 0.5) * math.pi, math.pi - (x + 0.5) / WIDE * 2 * math.pi
            share = math.cos(up) * (math.pi / HIGH_UP) * (2 * math.pi / WIDE)
            way = (math.cos(up) * math.cos(around), math.cos(up) * math.sin(around), math.sin(up))
            for k in range(3):
                soft[0][k] += total[k] * share / 4
                for axis in range(3):
                    soft[axis + 1][k] += total[k] * share * way[axis] / 3
    at, watts, _wide, color = LAMPS[0]
    falls = DIRECT * watts / math.pi / _dot(at, at)
    write(path, {"w": WIDE, "h": HIGH_UP, "soft": soft, "sun": {"from": _unit(at), "color": [falls * c for c in color]}}, values)


# ---------------------------------------------------------------------------------- the colors


def _aces(x: float) -> float:
    return min(max(x * (2.51 * x + 0.03) / (x * (2.43 * x + 0.59) + 0.14), 0.0), 1.0)


def _contrast(x: float) -> float:
    v = min(max((math.log(max(x, 1e-10)) * 1.442695 + 12.47393) / 16.5, 0.0), 1.0)
    return ((((15.5 * v - 40.14) * v + 31.96) * v - 6.868) * v + 0.4298) * v * v + 0.1191 * v - 0.00232


def agx(c: Vector) -> Vector:
    r = _contrast(_dot(c, (0.8425, 0.0784, 0.0792)))
    g = _contrast(_dot(c, (0.0423, 0.8785, 0.0792)))
    b = _contrast(_dot(c, (0.0424, 0.0784, 0.8791)))
    return (max(1.1969 * r - 0.098 * g - 0.099 * b, 0.0) ** 2.2, max(-0.0529 * r + 1.1519 * g - 0.099 * b, 0.0) ** 2.2,
            max(-0.053 * r - 0.098 * g + 1.1511 * b, 0.0) ** 2.2)


def aces(c: Vector) -> Vector:
    return (_aces(c[0] * 0.8), _aces(c[1] * 0.8), _aces(c[2] * 0.8))


def filmic(c: Vector) -> Vector:
    return (1 - math.exp(-1.2 * c[0]), 1 - math.exp(-1.2 * c[1]), 1 - math.exp(-1.2 * c[2]))


def film(c: Vector) -> Vector:
    printed = agx((0.18 * (c[0] * 6) ** 1.3, 0.18 * (c[1] * 6) ** 1.3, 0.18 * (c[2] * 6) ** 1.3))
    screen = aces(c)
    return (0.5 * (printed[0] + screen[0]), 0.5 * (printed[1] + screen[1]), 0.5 * (printed[2] + screen[2]))


def srgb(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return 12.92 * x if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055


CURVES: dict[str, Callable[[Vector], Vector]] = {"aces": aces, "agx": agx, "filmic": filmic, "film": film, "none": lambda c: c}


def colors(path: Path, curve: Callable[[Vector], Vector]) -> None:
    steps = [2.0 ** (LOW + (HIGH - LOW) * i / (SIZE - 1)) - 2.0 ** LOW for i in range(SIZE)]
    values: list[float] = []
    for blue in steps:
        for green in steps:
            for red in steps:
                values += [round(srgb(v), 4) for v in curve((red, green, blue))]  # finer than a screen shows
                values.append(1.0)
    write(path, {"size": SIZE, "low": LOW, "high": HIGH}, values)


if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
    light(folder / "light.look")
    for name, shape in CURVES.items():
        colors(folder / f"{name}.look", shape)
