---
name: bob-hard-surface
description: Hard-surface models with Bob: machines, panels, hatches, generators, gear. Bevel tiers, panel lines, bolts, vents, detail hierarchy. Read with `bob` for any manufactured, mechanical or sci-fi object.
metadata:
  label: Bob Hard Surface
  source_plugin_id: bob
---

# Hard surface with Bob

Read `bob` first. Hard surface is cut, bevelled solids: Bob's strong side, since booleans and bevels are one line each.

## Rules

1. **Three bevel tiers, never one for all.**
   - Primary edges (outer silhouette): 5 to 20 mm, `segs=2` or 3.
   - Secondary (panel borders, plate edges): 1 to 3 mm, `segs=1` or 2.
   - Micro (bolt heads, vent slots): 0.5 to 1 mm, `segs=1`, or none.
   Keep the width the same inside a tier. Bevelling the whole mesh uniformly looks like soft plastic.
2. **Hierarchy.** Primary mass first, then secondary (panels, hatches, handles), then tertiary (bolts, vents), then micro. Greebles must not dominate the face count: `bob eval` prints `F` per part.
3. **Panel breaks follow construction.** Seams go where a real part would end: an access hatch, a material change, a structural edge. A panel line is a cut of 2 to 4 mm width and 1 to 3 mm depth, never a random scratch.
4. **Real fasteners.** A bolt is a 6 sided `cyl` (`segs=6`) or a short cylinder with a bevel, placed with `at=[...]` from a list. Weld seams are thin raised strips.
5. **Mirror early.** Model half, `mirror(x)`, then add what is not symmetric. Check the outline from `--preview` at the front and side.
6. **Shading.** `smooth(35)` at the top of the script gives crisp edges where the angle is above 35 degrees. `flat()` for chunky game assets.
7. **Moving parts are their own parts.** A slide, lid, magazine, door: separate named part, origin at its hinge (`pivot((x,y,z))`), so a game can animate it.
8. **Low poly variant:** skip micro bevels and bolts, use big flat panels (`bevel(..., segs=1)`). **Stylized variant:** bolder bevels (20 to 40 mm) and fewer details.
9. **Triangles.** Hero 3,000 to 10,000, standard 500 to 3,000.

## Recipe: access hatch with panel line, handle and bolts

A 0.8 x 0.6 m plate. Tier 1 plate edge, tier 2 handle, panel line cut as a thin ring, tier 3 bolts.

```pipe
# Access hatch 0.8 x 0.6 m, about 300 faces
flat()
_plate = extrude2d(rect2d(0.8, 0.6, r=0.03), 0, 0.03) | bevel(outer_rim, 0.006, segs=2)
_line = extrude2d(rect2d(0.64, 0.44) | cut2d(rect2d(0.634, 0.434)), 0.02, 0.04)
_pts = [(x, y, 0.03) for x in (-0.34, 0.34) for y in (-0.24, 0.24)]
hatch = _plate | cut(_line) | mat("steel", color="#6e7480", roughness=0.45, wear=0.25)
bolts = cyl(0.016, 0.012, segs=6, at=_pts) | mat("steel", roughness=0.35)
handle = box(0.24, 0.03, 0.025, z0=0.03) | bevel(all, 0.005, segs=2) | add(box(0.02, 0.03, 0.03, z0=0.03, at=[(-0.11, 0, 0), (0.11, 0, 0)])) | mat("aluminum", roughness=0.3)
camera((0.9, -1.2, 0.9), (0, 0, 0), fov=35)
```

## Recipe: generator unit with vents and inset panels

One shell with a tier 1 bevel, an inset front panel, a bank of vent slots cut with one `cut` and a list.

```pipe
# Generator 0.9 x 0.5 x 0.6 m, about 180 faces
flat()
body = box(0.9, 0.5, 0.6, z0=0) | inset(front, 0.04, depth=0.008) | bevel(vertical, 0.025, segs=3) | bevel(top_rim, 0.012, segs=2) | cut(box(0.3, 0.06, 0.012, at=[(-0.22, -0.25, 0.1 + 0.035 * i) for i in range(6)])) | mat("steel", color="#c9a227", roughness=0.5, wear=0.3)
tank = cyl(0.12, 0.18, z0=0.6, segs=16) | bevel(rim, 0.01, segs=2) | mat("steel", color="#3b3f46", roughness=0.4)
camera((1.8, -2.0, 1.4), (0, 0, 0.35), fov=35)
```

## Checks before you finish

- Every part `WT=ok`; cutters pass right through or end in the solid on purpose (a panel line stops at 1 to 3 mm).
- The warning list is empty. Parts that almost touch: overlap them by 1 mm.
- One `--preview` render from the front and one from 3/4 above: the outline must read without the bolts.
