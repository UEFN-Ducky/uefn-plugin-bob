---
description: "Read when a Bob model must go into UEFN: part naming, scale, pivots, material count, bob_to_uefn, what to check after the import"
metadata:
  label: "Bob → UEFN"
---

# Bob → UEFN

`bob_to_uefn(project)` writes the model as GLB and imports it into the island's content. It never needs the person to click.

## Prepare the script

- **Metres.** One Bob metre is one real metre. UEFN uses centimetres: the import converts. Check: a door is about 2.0 m, a person 1.8 m.
- **Origin:** model each prop with its bottom on z=0 and the centre on the origin, unless a pivot is meant (`pivot("base")`, or `pivot=(x,y,z)` in `group`).
- **Names:** one part per material or moving piece, named as you want to see it (`door_left`). Names starting with `_` are not exported.
- **Few materials:** a prop has 1 to 4. Many tiny parts of one material: `join(...)` them into one part.
- **Repeats:** `inst(part, at=[...], name="pillar")` gives `pillar_0`, `pillar_1`.
- **Triangles:** read `faces` per part from `bob_build`; props stay within a few thousand. `decimate(0.3)` reduces. Keep `smooth()` off hard-surface parts.
- **UVs:** `unwrap()` last, after the cuts and bevels, only when the material uses a texture file.
- **Collision:** a simple box part named `UCX_<name>` hull is better than a complex shape.
- Parts that move: see `rigs_animation`; a GLB with clips holds them.

## Send

1. `bob_build` clean (no `warnings`, every part watertight).
2. `bob_to_uefn(project)`. The answer lists the assets it made.
3. Place with the UEFN tools of the job, not by hand. Look at the result with a screenshot and compare its size to the Bob box.

A prop ready for UEFN:

```pipe
pillar = cyl(0.3, 3.0, z0=0) | bevel(rim, 0.03, segs=2) | mat("concrete")
cap = box(0.8, 0.8, 0.15, z0=3.0) | bevel(all, 0.02, segs=1) | mat("concrete", wear=0.5)
```

If Blender should finish it (sculpt, simulation): `bob_to_blender(project)`.
