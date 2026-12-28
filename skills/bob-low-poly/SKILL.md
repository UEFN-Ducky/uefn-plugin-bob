---
name: bob-low-poly
description: Low-poly game models with Bob: tight triangle budgets, flat shading, few segments, flat colours per part. Read with `bob` when the user wants a low poly, PS2, mobile or chunky look.
metadata:
  label: Bob Low Poly
  source_plugin_id: bob
---

# Low poly with Bob

Read `bob` first. Low poly means every triangle is chosen. `bob eval` prints `F` per part: that number is the budget.

## Rules

1. **Budgets** (triangles): character 500 to 3,000, prop 50 to 500, environment module 100 to 800, tree 200 to 800, vehicle 800 to 2,500 (up to 8,000 for a hero). Never go over; `decimate(faces=N)` brings a model down to a number.
2. **`flat()` at the top.** Flat shading shows every facet on purpose. Or `smooth(60)` for a soft look with only the sharpest creases kept.
3. **Low `segs`.** `cyl(..., segs=6)` to 8, `sphere(r, segs=8, rings=5)`, `icosphere(r, 1)`. A 12 sided cylinder is already round at game distance.
4. **No micro bevels.** `bevel(..., segs=1)` is a chamfer and enough, or none. No `subsurf`. Merge coplanar faces: one big box beats five small ones.
5. **Colour carries the detail.** One flat colour per part, `mat(color=..., roughness=0.9)`. Fewer than 6 materials in a scene, ideally one kit palette of 5 to 8 colours reused. `--merge` writes one mesh with the colours in a small picture, the cheapest form for a game.
6. **Silhouette test.** Render the model in one flat colour from the game camera distance. If it is not readable, simplify, don't add detail.
7. **Atmosphere does the rest.** High contrast, fog, one directional light plus a little ambient: `world(physical=3, sun=(0.6, -0.8, 0.5))`. Emissive parts for lamps and screens.
8. **Props are chunky.** Over-size what matters (handle, door, sword), cut what doesn't. Textures stay 256 to 512 px if you use any.
9. **Era check.** PS2 and mobile: 512 to 1024 px textures, vertex colour, one light. PSX: fewer than 500 triangles, no smoothing.

## Recipe: house and tree

A cottage, a tree and a rock on one grid, all flat shaded with a 6 colour palette.

```pipe
# Low poly set: cottage + tree + rock, under 200 faces each
flat()
cottage = box(4, 3, 2.2, z0=0) | mat("plaster", color="#e3d3b0", roughness=0.95)
roof = extrude2d([(-2.3, 0), (2.3, 0), (0, 1.3)], 3.6) | rot(90, 0, 0) | move(0, 1.8, 2.15) | mat("clay", color="#b24a36", roughness=0.9)
door = box(0.8, 0.1, 1.6, z0=0, at=(0.8, -1.52, 0)) | mat("wood", color="#6b4a2b", roughness=0.9)
window = box(0.7, 0.1, 0.7, z0=1.0, at=(-0.9, -1.52, 0)) | mat("glass", color="#9fd2e8")
trunk = cyl(0.18, 1.2, segs=6, z0=0, at=(5, 0, 0)) | mat("wood", color="#6b4a2b", roughness=0.95)
crown = cone(1.0, 0.0, 2.2, z0=1.0, segs=7, at=(5, 0, 0)) | add(cone(0.8, 0.0, 1.8, z0=2.2, segs=7, at=(5, 0, 0))) | mat("leaf", color="#3f8a4d", roughness=0.95)
rock = icosphere(0.7, 1, at=(-3.5, -1.5, 0.4)) | scale(1.2, 1, 0.7) | mat("concrete", color="#8a8d92", roughness=0.95)
world(physical=3, sun=(0.6, -0.8, 0.5))
camera((9, -10, 5), (1, 0, 1.5), fov=35)
```

## Recipe: low poly sword

A prop that reads from far away: oversized crossguard, a chamfered blade, 6 sided grip.

```pipe
# Sword 1 m long, about 100 faces
flat()
blade = box(0.09, 0.02, 0.7, z0=0.3) | bevel(vertical, 0.015, segs=1) | add(cone(0.045, 0.0, 0.12, z0=1.0, segs=4)) | mat("steel", color="#c9d0d8", roughness=0.4)
guard = box(0.32, 0.05, 0.06, z0=0.27) | mat("gold", color="#d9a441", roughness=0.5)
grip = cyl(0.025, 0.2, segs=6, z0=0.07) | mat("leather", color="#5a3b22", roughness=0.9)
pommel = icosphere(0.04, 1, at=(0, 0, 0.05)) | mat("gold", color="#d9a441", roughness=0.5)
camera((0.9, -1.4, 0.6), (0, 0, 0.5), fov=35)
```

## LOD ladder

Make the cheaper ones from the full model, so they match: `tree_LOD0 = _t`, `tree_LOD1 = _t | decimate(0.4)`, `tree_LOD2 = _t | decimate(faces=40)`.

## Checks

- `F` of each part is inside its budget.
- `flat()` gives faceted shading; if edges look rounded, you used `smooth`.
- Pieces and watertight as expected; no warnings.
