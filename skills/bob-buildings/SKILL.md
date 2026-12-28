---
name: bob-buildings
description: Buildings and level kits with Bob: shops, houses, walls, doors, floors, stairs, modular pieces on a grid, in Fortnite-friendly sizes. Read with `bob` before modelling any structure or interior.
metadata:
  label: Bob Buildings
  source_plugin_id: bob
---

# Buildings with Bob

Read `bob` first. A building is a solid shell with holes cut through it, floors added and stairs that fit. Bob is metres; UEFN is centimetres (1 m = 100 uu), so exports land at the right size. More sizes in [sizes](references/sizes.md).

## Rules

1. **Pick one grid and keep it.** Exterior modules 4 m wide with a 1 m sub-grid, interior 2 m or 4 m with a 0.5 m sub-grid. Fortnite floor tiles are 5.12 m (512 uu): when the model has to snap to Creative pieces, use 5.12 m modules instead and say so. Never mix grids in one kit.
2. **Sizes that players feel.** Door 1.0 x 2.1 m (at least 0.9 wide). Window sill 0.9 m, window 1.2 to 1.6 m wide. Floor to floor 3.0 m (2.4 to 3.5 m ceiling). Corridor at least 1.5 m wide so a player and a vehicle-free path fit. Stair rise 0.17 to 0.2 m, run 0.28 m, width 1.0 m or more; a 3 m storey is 16 steps of 0.19 m. Railing 1.0 m, wall thickness 0.2 to 0.3 m. Brick 0.065 x 0.215 m.
3. **Shell, then cut.** `box(...)` minus an inner box that passes right through, then `cut` door and window boxes that are thicker than the wall. A cutter that stops short leaves a skin.
4. **One part per material** (plaster walls, floor slabs, glass, roof, door, stairs). Windows get a separate glass part (`mat("glass")`) set into the hole; that is also the cheapest way to get a frame.
5. **Do not model what can't be seen.** No unseen back sides, no interior behind a closed door. Modules: one material with detail in the texture where you can.
6. **Parameters at the top** (`w = 8; d = 6; h = 3`) so `--set w=10` or `bob_batch(sets=...)` makes variants.
7. **Kit coverage.** A good kit has 2 to 4 corner variants, 2 to 3 wall lengths, 3 to 5 fill pieces, 2 to 4 door or window pieces and one shared trim. Build each once and place with `inst`.
8. **Always put a human in the scene.** A 1.8 m capsule or the `bob-characters` figure: scale errors are the commonest mistake.
9. **Triangles.** Module 100 to 800, hero building 3,000 to 15,000, trees and plants separately.
10. **Composition.** One focal point, leading lines, a small number of materials with strong value contrast.

## Recipe: two-floor shop with stairs

Walls, floor slabs and roof are separate parts. The stair is an `extrude2d` of the stepped outline, so it is one closed solid; the upper slab is cut for its opening.

```pipe
# Two-floor shop, 8 x 6 m, 3 m storeys, door 1 x 2.1, stairs 0.28 x 0.19
w = 8
d = 6
h = 3
t = 0.25
_n = 16
_run = 0.28
_rise = (h + 0.1) / _n
_sx = -w / 2 + t
_sy = d / 2 - t
_shell = box(w, d, 2 * h, z0=0) | cut(box(w - 2 * t, d - 2 * t, 2 * h + 2, z0=-1))
_door = box(1.0, 2 * t + 0.2, 2.1, z0=0, at=(-1.5, -d / 2, 0))
_front = box(1.6, 2 * t + 0.2, 1.3, z0=0.9, at=[(1.5, -d / 2, 0), (1.5, -d / 2, h)])
_top = box(1.6, 2 * t + 0.2, 1.3, z0=0.9, at=[(-1.5, -d / 2, h)])
_side = box(2 * t + 0.2, 1.6, 1.3, z0=0.9, at=[(w / 2, 0, 0), (w / 2, 0, h), (-w / 2, 0, 0), (-w / 2, 0, h)])
walls = _shell | cut(_door) | cut(_front) | cut(_top) | cut(_side) | mat("plaster", color="#d9cdb8", roughness=0.9, grime=0.2)
_hole = box(_run * (_n - 1) + 0.1, 1.1, 0.6, z0=h - 0.3, at=(_sx + (_run * (_n - 1)) / 2, _sy - 0.5, 0))
floor0 = box(w, d, 0.2, z0=-0.2) | mat("concrete", color="#8f8f8f", roughness=0.9)
floor1 = box(w - 2 * t + 0.02, d - 2 * t + 0.02, 0.2, z0=h - 0.1) | cut(_hole) | mat("concrete", color="#8f8f8f", roughness=0.9)
_prof = [(0, 0)] + [p for i in range(_n) for p in [(i * _run, (i + 1) * _rise), ((i + 1) * _run, (i + 1) * _rise)]] + [(_n * _run, 0)]
stairs = extrude2d(_prof, 1.0) | rot(90, 0, 0) | move(_sx, _sy, 0) | mat("wood", color="#8b6d4a", roughness=0.7)
glass = box(1.6, 0.05, 1.3, z0=0.9, at=[(1.5, -d / 2, 0), (1.5, -d / 2, h), (-1.5, -d / 2, h)]) | add(box(0.05, 1.6, 1.3, z0=0.9, at=[(w / 2, 0, 0), (w / 2, 0, h), (-w / 2, 0, 0), (-w / 2, 0, h)])) | mat("glass")
door = box(1.04, 0.06, 2.12, z0=-0.02, at=(-1.5, -d / 2, 0)) | mat("wood", color="#5a3b22", roughness=0.6)
roof = box(w + 0.5, d + 0.5, 0.25, z0=2 * h) | bevel(top_rim, 0.03, segs=2) | mat("concrete", color="#5b5b5b", roughness=0.9)
camera((11, -10, 7), (0, 0, 3), fov=35)
```

## Recipe: modular wall kit on a 4 m grid

Each piece is modelled once at the origin and placed with `inst`; `group` makes a tidy tree for the GLB.

```pipe
# Wall kit, 4 m modules, 0.25 m thick, 3 m high
_wall = box(4, 0.25, 3, z0=0)
_trim = box(4, 0.3, 0.15, z0=0) | add(box(4, 0.3, 0.12, z0=2.88))
wall = _wall | add(_trim) | mat("plaster", color="#d9cdb8", roughness=0.9)
door = _wall | cut(box(1.0, 0.5, 2.1, z0=0)) | add(_trim) | mat("plaster", color="#d9cdb8", roughness=0.9)
window = _wall | cut(box(1.6, 0.5, 1.3, z0=0.9)) | add(_trim) | mat("plaster", color="#d9cdb8", roughness=0.9)
pillar = box(0.4, 0.4, 3, z0=0) | bevel(vertical, 0.03, segs=1) | mat("stone", color="#9a9488", roughness=0.9)
floor = box(4, 4, 0.2, z0=-0.2) | bevel(top_rim, 0.02) | mat("concrete", color="#8f8f8f", roughness=0.9)
inst(wall, at=[(0, 4, 0), (4, 4, 0)])
inst(door, at=(-4, 4, 0))
inst(window, at=(8, 4, 0))
inst(pillar, at=[(-6, 4, 0), (10, 4, 0)])
inst(floor, at=[(x, y, 0) for x in (-4, 0, 4, 8) for y in (0, -4)])
group("kit/walls", ["wall", "door", "window"])
group("kit/floor", ["floor"])
camera((10, -14, 8), (2, 0, 1), fov=40)
```

## Checks

- Every part `WT=ok`; no warnings; walls `pieces=1`.
- Doorway: `bbox` of the cutter is at least 1.0 x 2.1.
- Ground floor top at z = 0, slabs overlap walls by 1 cm.
- One `--preview` from 3/4 above, then from the front to see the openings.
