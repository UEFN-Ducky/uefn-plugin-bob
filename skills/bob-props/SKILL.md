---
name: bob-props
description: Game props with Bob: crates, barrels, benches, signs. Real sizes, bevelled edges, triangle budgets, one material per part. Read with `bob` before modelling any everyday object.
metadata:
  label: Bob Props
  source_plugin_id: bob
---

# Props with Bob

Read `bob` first (language, checks). This pack is the art side: what size, how much detail, how to dress a prop.

## Rules

1. **Scale before detail.** Bob is in metres. Door 2.0 to 2.1 m, chair seat 0.45 m, table top 0.75 m, crate 0.5 to 1 m, barrel 0.9 m high. Check with `bbox`, not by eye. See [sizes](references/sizes.md).
2. **Stand on z = 0.** Use `z0=0` so the pivot is at the floor. A hand-held prop sits with its grip at the origin instead.
3. **Triangle budget.** Hero prop 2,000 to 8,000, standard 500 to 2,000, background 100 to 500. `bob eval` prints `F` (faces) per part; stay inside the budget. Over budget: `decimate(faces=N)` or fewer `segs`.
4. **Bevel what the eye catches.** Primary edges 1 to 3 cm with `segs=2`, never a uniform bevel on every edge of a tiny part. A sharp 90 degree edge looks like a placeholder, a 2 cm one catches light.
5. **Silhouette first.** Hat, handle, lid, feet: a prop must read from a game camera 5 m away. Add panels and bolts only after the outline works.
6. **One part, one material.** Split wood from metal from glass into separate named parts. Hero prop 3 to 5 materials, standard 1 to 2. Names starting with `_` are helpers and are not exported.
7. **Wear lives in the material.** `mat(..., wear=0.3, dirt=0.4)` instead of modelled dents. Everyday props get no sci-fi greebles.
8. **Fix every warning.** Cutters must pass through, parts that only touch along an edge must overlap, every part `WT=ok`.

## Recipe: crate with panel lines and bolts

A 1 m supply crate: bevelled shell, raised panels on all four sides, bolts at the corners.

```pipe
# Supply crate, 1 m cube, about 250 faces
flat()
_shell = box(1, 1, 1, z0=0) | bevel(all, 0.025, segs=2)
_panels = box(1.02, 0.7, 0.7, z0=0.15) | add(box(0.7, 1.02, 0.7, z0=0.15)) | bevel(all, 0.01)
crate = _shell | add(_panels) | mat("steel", color="#5d6b4d", roughness=0.55, wear=0.3)
_front = [(x, -0.51, z) for x in (-0.4, 0.4) for z in (0.1, 0.9)]
_back = [(x, 0.51, z) for x in (-0.4, 0.4) for z in (0.1, 0.9)]
_side = [(0.51, y, z) for y in (-0.4, 0.4) for z in (0.1, 0.9)]
_left = [(-0.51, y, z) for y in (-0.4, 0.4) for z in (0.1, 0.9)]
bolts = cyl(0.022, 0.02, axis=y, segs=8, at=_front + _back) | add(cyl(0.022, 0.02, axis=x, segs=8, at=_side + _left)) | mat("steel", roughness=0.4)
camera((2.2, -2.6, 1.6), (0, 0, 0.5), fov=35)
```

## Recipe: barrel

`revolve` anything round: one profile of (radius, height) points, then hoops as thin tori.

```pipe
# Oil barrel 0.58 m wide, 0.9 m high, about 500 faces
_profile = [(0, 0), (0.27, 0), (0.29, 0.05), (0.29, 0.45), (0.29, 0.85), (0.27, 0.9), (0, 0.9)]
barrel = revolve(_profile, segs=24) | add(torus(0.29, 0.012, segs=24, rings=6, at=[(0, 0, 0.2), (0, 0, 0.45), (0, 0, 0.7)])) | mat("paint", color="#a33a2a", roughness=0.5, wear=0.4, dirt=0.3)
lid = cyl(0.2, 0.01, segs=24, z0=0.899) | add(cyl(0.035, 0.02, segs=12, z0=0.9, at=(0.1, 0, 0))) | mat("steel", roughness=0.4)
camera((1.8, -2.2, 1.4), (0, 0, 0.45), fov=35)
```

## Recipe: bench with slats

A shape with `at=[...]` makes one copy per point. Legs and frame are one steel part, the seat is one wood part.

```pipe
# Park bench, 1.6 m long, seat at 0.45 m
seat = box(1.6, 0.07, 0.03, z0=0.45, at=[(0, y, 0) for y in (-0.12, -0.04, 0.04, 0.12)]) | bevel(all, 0.008, segs=2) | mat("wood", color="#9b6a3c", roughness=0.7, wear=0.3)
frame = box(0.05, 0.4, 0.46, z0=0, at=[(-0.7, 0, 0), (0.7, 0, 0)]) | bevel(all, 0.006) | add(box(1.5, 0.04, 0.04, z0=0.43)) | mat("steel", color="#303338", roughness=0.5)
camera((2.6, -2.4, 1.3), (0, 0, 0.35), fov=35)
```

## Delivery

- `bob_build(project, script)` first, then look once with `bob_render(project, preview=true)`.
- UEFN: `bob_to_uefn(project)`. Keep the part count low: merge parts that share a material and never move.
- Colours are sRGB hex: `color="#9b6a3c"`.
