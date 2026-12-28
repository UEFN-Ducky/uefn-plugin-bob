"""The 3D view's own light and its screen colors, as Bob's renderer has them (made by ``assets/look/make.py``)."""

from __future__ import annotations

import base64
import json
import math
import struct
import zlib
from pathlib import Path
from typing import Any

FOLDER = Path(__file__).resolve().parent.parent / "assets" / "look"
CURVES = ("aces", "agx", "filmic", "film", "none")


def _read(name: str) -> tuple[dict[str, Any], str]:
    raw = (FOLDER / f"{name}.look").read_bytes()  # not .bin: the Store's build leaves those out
    size = struct.unpack_from("<I", raw)[0]
    return json.loads(raw[4:4 + size]), base64.b64encode(zlib.decompress(raw[4 + size:])).decode("ascii")


def look(view: dict[str, Any] | None = None) -> dict[str, Any]:
    """``{ok, light: {w, h, soft, sun, data}, colors: {size, low, high, data}}`` for a scene's ``view``:
    ``transform`` is Bob's tone curve, ``exposure`` counts in stops. Never raises."""
    view = view or {}
    curve = str(view.get("transform") or "").lower()
    try:
        stops = float(view.get("exposure") or 0.0)
    except (TypeError, ValueError):
        stops = 0.0
    stops = max(-10.0, min(10.0, stops)) if math.isfinite(stops) else 0.0
    try:
        light, rays = _read("light")
        colors, cube = _read(curve if curve in CURVES else CURVES[0])
    except (OSError, ValueError, struct.error, zlib.error) as exc:
        return {"ok": False, "error": f"The view's light is missing: {exc}"}
    # A brighter picture is the same cube read further down.
    colors.update(low=colors["low"] - stops, high=colors["high"] - stops)
    return {"ok": True, "light": {**light, "data": rays}, "colors": {**colors, "data": cube}}
