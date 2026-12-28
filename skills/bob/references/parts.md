---
description: "Read when you build the solid: shapes, cutting holes, bevels and fillets, round things, shells, arrays and mirrors, 2D sketches to extrusions"
metadata:
  label: "Bob parts and solids"
---

# Building solids

| Want | Use |
|---|---|
| box, cylinder, cone, ball | `box(sx,sy,sz)` `cyl(r,h)` `cone(r0,r1,h)` `sphere(r)` `icosphere(r,subdiv)` |
| ring, pipe | `torus(R,r)` `pipe(ro,ri,h)` |
| anything round | `revolve([(r,z),...], segs=32)` about z |
| a path with thickness | `tube(path, r=[r0,r1])` `arc_tube(...)` `sweep(profile, path)` |
| a plan with height | `extrude2d(rect2d(60,40), 0, 5)`; holes with `cut2d(circle2d(5))` |
| copies | `array(n,(dx,dy,dz))` `radial(n, r=)` `mirror(x)` (keeps the original) |
| hollow | `shell(t, open_top=true)` |
| soft edges | `bevel(all, w, segs=1)` (chamfer), `fillet(all, w, segs=4)` (round) |

Edge words: `vertical horizontal top_rim bottom_rim outer_rim rim convex all`.

## Rules that save builds

- A cutter must pass **right through** or it leaves a skin. Make it longer than the part.
- Pieces touching only along an edge leak: overlap them a little.
- Cut a hollow body's cavity **after** adding its handle.
- One `cut` with a list as `at=` drills a whole hole pattern.
- Round things: `revolve` a profile, then `shell` it and `smooth()`.

A bracket with a bolt pattern:

```pipe
plate = box(0.12, 0.08, 0.008, z0=0) | cut(cyl(0.004, 0.05), at=[(x,y,0) for x in (-0.04,0.04) for y in (-0.025,0.025)]) | bevel(vertical, 0.005, segs=4) | mat("steel")
```

A vase:

```pipe
vase = revolve(spline([(0,0), (0.09,0.06), (0.035,0.24), (0.045,0.28)], 8), segs=64) | shell(0.003) | smooth() | mat("ceramic")
```

A crate with panels (one part per material):

```pipe
frame = box(1, 1, 1, z0=0) | shell(0.04, open_top=false) | mat("wood")
lid = box(0.9, 0.9, 0.04, z0=1.0) | bevel(all, 0.01, segs=2) | mat("brushed_steel")
```

2D first, then up: a gear.

```pipe
g = gear(16, module=0.005, h=0.01) | mat("brass")
```

Part names become node names in GLB: `door_left`, never `part1`.
