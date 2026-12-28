---
name: bob-realistic
description: Realistic and photoreal models with Bob: real-world scale, PBR values, material wear, `photo()` renders, detail by distance. Read with `bob` when the user wants a model that looks like a photograph.
metadata:
  label: Bob Realistic
  source_plugin_id: bob
---

# Realistic with Bob

Read `bob` first. Realism is mostly scale, believable materials and light, then small imperfections. Values: [bob-materials](../bob-materials/SKILL.md). Light: [bob-lighting](../bob-lighting/SKILL.md).

## Rules

1. **Real scale.** Door 2.03 to 2.13 m, eye height 1.6 to 1.7 m, hand width 0.08 to 0.1 m, brick 0.065 x 0.215 m, car height 1.4 to 1.6 m, table 0.75 m, cup 0.09 m. Put a scale reference in the scene, and read the sizes in `bbox`.
2. **PBR values.** Albedo (`color`) / roughness / metallic: fresh concrete 0.5 grey / 0.85 / 0; polished chrome 0.8 / 0.05 / 1; old iron 0.3 / 0.7 / 1; clean glass white / 0 / 0; skin photo colour / 0.4 to 0.6 / 0. No saturated albedo without a photo.
3. **Imperfection.** Nothing is spotless: `wear=0.2` to 0.4, `dirt`, `grime` on exteriors, `rough_var=0.3`, `vary=0.4` on copies, bevels 1 to 3 mm even on "sharp" edges (`bevel(all, 0.002)`). Real edges catch light.
4. **Detail by distance.** Close up: geometry plus maps; mid distance: normal and roughness only; far away: colour and roughness; background: cards. A hero prop gets texture maps (`texture=`, `rough_tex=`, `bump_tex=`, `tscale=`), a background prop gets a shader.
5. **Use `photo()`.** `photo(size=(1600, 1000))` renders like a camera: focus on what `look=` hits, film tones, grain, 96 samples, and by default a window light from the left. Set `camera(..., aperture=0)` for all sharp. Use `render(...)` only for studio looks.
6. **Light like the real world.** Outdoors a sun plus physical sky (`world(physical=3, sun=...)`); interiors a window area light plus fill; 24 to 35 mm lens for rooms (`fov` 50 to 70), 50 mm and up (`fov` 25 to 35) for objects. Keep verticals straight.
7. **Glass.** IOR about 1.45, no roughness, tinted by `color=`, with thickness; frame and glass as separate parts.
8. **Game use.** High poly is for baking or stills: a model for UEFN stays under the real budget (hero prop 5,000 to 15,000 triangles); pack roughness and metal into the maps and make LODs.
9. **Final render.** Leave out `--fast`. Preview with `--preview`, then render at the size the user needs.

## Recipe: brick wall with a door, as a photograph

A wall of real bricks with a door beside it to show scale; `photo()` makes the picture.

```pipe
# Brick wall 4 x 2.6 m with a 0.9 x 2.05 m door, lit by a low sun
wall = box(4, 0.22, 2.6, z0=0) | cut(box(0.9, 0.5, 2.05, z0=0, at=(1.2, 0, 0))) | mat("brick", shader="brick", scale=9, grime=0.3, wear=0.3)
frame = box(1.0, 0.26, 2.12, z0=0, at=(1.2, 0, 0)) | cut(box(0.9, 0.6, 2.05, z0=0, at=(1.2, 0, 0))) | mat("wood", color="#3b2a20", roughness=0.6)
door = box(0.92, 0.05, 2.04, z0=0, at=(1.2, 0.02, 0)) | mat("paint", color="#2f4b3c", roughness=0.5, wear=0.4)
step = box(1.2, 0.5, 0.15, z0=0, at=(1.2, -0.3, 0)) | bevel(top_rim, 0.003, segs=1) | mat("concrete", wear=0.4, grime=0.4)
world(physical=2, sun=(-0.6, -0.5, 0.35))
camera((2.2, -4.5, 1.5), (0.6, 0, 1.2), fov=35, aperture=0)
photo(size=(1200, 800))
```

## Recipe: PBR reference spheres

The five reference materials on one plate, lit from a window: use it to calibrate a scene before the real model.

```pipe
# Reference spheres: concrete, chrome, old iron, glass, skin
_s = sphere(0.3, segs=32, rings=16)
concrete = _s | move(-1.4, 0, 0.3) | mat("concrete", color="#808080", roughness=0.85)
chrome = _s | move(-0.7, 0, 0.3) | mat("chrome", roughness=0.05)
iron = _s | move(0, 0, 0.3) | mat("steel", color="#4d4b48", roughness=0.7, wear=0.5, dirt=0.5)
glass = _s | move(0.7, 0, 0.3) | mat("glass")
skin = _s | move(1.4, 0, 0.3) | mat("skin", color="#d9a68a", roughness=0.5, subsurface=0.2)
camera((0, -3.6, 0.9), (0, 0, 0.3), fov=35, aperture=0)
photo(size=(1200, 600))
```

## Checks

- `bbox` of every real thing matches the numbers above.
- No warnings; solid parts `WT=ok`.
- Look at one `--preview` for light and one detail crop of the render for edges and dirt.
- A scale reference is in the picture.
