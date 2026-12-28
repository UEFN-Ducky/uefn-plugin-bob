---
description: "Read for trees, characters, water, buildings and whole scenes, and for game-ready parts with pivots and groups"
metadata:
  label: "Bob scenes and game assets"
---

# Trees, characters, water, scenes

- **Game-ready GLB:** one part per material or moving piece, named as the engine should see it. Model a repeated piece once at the origin, bottom on z=0, and place it with `inst(part, at=[...], name="tile")` (copies `tile_0`, `tile_1`, ...). `group("level/walls", ["wall","door"])` builds the node tree; `pivot=(x,y,z)` puts a node origin on a hinge. Low poly: `segs=6..10`, `icosphere(r, 1)`, `flat()`.
- **Trees:** limbs are `tube(path, [r0, r1], segs=8)`; stylised trees are stacked `cone`s (pine) or `icosphere` blobs. `join(parts)` keeps many overlapping pieces as one part without booleans (fast).
- **Characters:** limbs `tube([a, b], [r0, r1])` plus a sphere at each joint, torso `revolve`, head an `icosphere`. About 7.5 heads tall, hips at half height. For bones and moves read `rigs_animation`.
- **Water:** `sheet(rows=[...], t=0.02) | smooth() | mat("water")` with sines for the waves. A dark bed below, the bank overlapping the edge.
- **Terrain:** `terrain(sx, sy, height, res=128, seed=0)`.
- **Buildings:** boxes with `cut` for windows and doors, `array` for floors, a roof as `extrude2d` or `polygon`. Variants: see `batch`.

A pine, a rock and the ground:

```pipe
_trunk = cyl(0.12, 1.0, z0=0)
_c1 = cone(1.0, 0.0, 1.2, z0=0.8)
_c2 = cone(0.75, 0.0, 1.0, z0=1.6)
trunk = _trunk | mat("wood")
needles = join(_c1, _c2) | mat("leaf", color="#2f6b3a")
rock = icosphere(0.5, 2, at=(2, 0.5, 0.2)) | scale(1.4, 1, 0.7) | mat("concrete")
```

A small house with a door and a window:

```pipe
walls = box(4, 3, 2.5, z0=0) | cut(box(1, 1, 2.0, z0=0), at=[(0,-1.5,0)]) | cut(box(1, 1, 0.8, z0=1.2), at=[(1.2, -1.5, 0)]) | mat("brick")
roof = extrude2d([(-2.3,0),(2.3,0),(0,1.2)], -1.7, 1.7) | rot(90,0,0) | move(0,-1.7,2.5) | mat("clay")
```

Keep a model's origin and size honest: print the box in the answer, compare with the real size you mean.
