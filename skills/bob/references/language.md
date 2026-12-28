---
description: "Read before your first Bob script or when a line gives an error: the language in one page, names, units, list and function syntax"
metadata:
  label: "Bob language"
---

# The Bob language

Z up, metres, degrees, `#` comments. Run `bob_spec` for the full reference; this page is what you need to start.

- `name = shape(...) | op(...) | ...` makes a part. A line starting with `|` continues the line before. A name starting with `_` is a helper and is not exported.
- Variables: `x = 0.5`. Functions: `def f(a, b=a*2) = expr`. Lists: `[e for i in range(n) if c]`, `L[-1]`, `L[1:3]`. Points: `(x,y,z)`. `a if c else b`.
- Maths: `+ - * / // % **`, `sqrt sin cos tan` (radians: `sin(radians(90))`), `min max abs floor ceil round clamp`, `pi`, `range linspace zip len sum`, `rand(i, seed=0)`, `spline(pts, n=8)`.
- Arguments by position or by name. Shapes are centred on the origin and take `at=(x,y,z)` or a list of points (one copy at each), `z0=` (its bottom), `rot=(rx,ry,rz)`.
- No dicts, no step in a slice: `[xs[i] for i in range(0, len(xs), 2)]`.
- `cyl(1, 2)` spans z from -1 to 1. Use `z0=0` to stand it on the floor.

A whole script, a table: top-level `w` can be replaced later with a variant (`batch`).

```pipe
w = 1.2
_leg = cyl(0.03, 0.72, z0=0)
table = box(w, 0.8, 0.04, z0=0.7) | bevel(vertical, 0.05, segs=6)
  | add(_leg, at=[(x,y,0) for x in (-0.5,0.5) for y in (-0.3,0.3)]) | mat("walnut")
light("area", at=(-2,-3,4), look=(0,0,0), power=600, size=1)
camera((2,-2.5,1.8), (0,0,0.4), fov=35)
```

A function that makes parts you place several times:

```pipe
def post(h) = cyl(0.04, h, z0=0) | bevel(top_rim, 0.01)
fence = box(3, 0.05, 0.05, z0=0.8) | add(post(1.0), at=[(x,0,0) for x in linspace(-1.4, 1.4, 5)]) | mat("wood")
```

## Reading the answer

`bob_build` answers every part with `faces`, `watertight`, `holes`, `volume`, `min` and `max`. Watertight false means a leak: see `fixing_errors`. An `error` has `line` and `column`: fix exactly that place, then build again.
