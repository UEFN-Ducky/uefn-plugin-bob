---
name: bob-materials
description: Materials in Bob: presets, roughness and metallic values, wear, dirt, glass, emissive, shaders, texture maps and how many materials a part may have. Read with `bob` when a model has to look like something.
metadata:
  label: Bob Materials
  source_plugin_id: bob
---

# Materials with Bob

Read `bob` first. `mat(...)` is the last step of a part; a part has exactly one material, so differently coloured pieces are separate parts. Light: [bob-lighting](../bob-lighting/SKILL.md). Values to start from: [values](references/values.md).

## Rules

1. **Start from a preset.** `steel brushed_steel chrome aluminum gold brass copper glass water plastic rubber ceramic wood walnut marble concrete fabric neon leather skin brick clay leaf`. A colour word tints it: `mat("red_plastic")`. Only then set `color=`, `roughness=`, `metallic=`.
2. **Metal or not.** Metals are `metallic=1` and take their colour from `color=`. Paint, plastic, rubber, wood and cloth are `metallic=0`: the paint colour goes in `color=`. Nothing in between except a dirty or rusty edge.
3. **Roughness decides realism.** Polished metal 0.1 to 0.3, brushed 0.4 to 0.6, painted metal 0.3 to 0.5, plastic 0.3 to 0.6, rubber 0.7 to 0.9, concrete 0.8 to 0.95, wood 0.5 to 0.7, fabric 0.7 to 0.9, skin 0.4 to 0.6. A perfectly smooth surface (0) looks CG; a little unevenness helps: `rough_var=0.3`.
4. **Colours are sRGB** as in CSS: `color="#c8a46e"` or `(r, g, b)` from 0 to 1. Never saturate albedo without a reference: dark 0.04 to 0.1 for coal, light 0.8 to 0.9 for snow, nothing above 0.9.
5. **Wear and dirt, not dents.** `wear=0.3` smudges, `dirt=0.4` grime in crevices, `grime=0.3` rain streaks (brick, windows, concrete), `aniso=0.6` with `brush=spun` for brushed metal, `plank=0.12` boards, `vary=0.4` makes copies differ. Protected faces stay cleaner than edges.
6. **Glass and water.** `mat("glass")`: IOR 1.45, no roughness; tinted glass `mat("glass", color=(0.85, 0.95, 0.9))`. Water: `mat("water", depth=1)`, sink it into its basin, no shared faces.
7. **Emissive.** `mat("neon", color=..., emission=5)` or `emissive=(r,g,b)`. Screens and signs use `texture="f.png", emissive=`. Emissive parts light their neighbours.
8. **Shaders.** `shader=checker|noise|marble|wood|gradient|brick|voronoi|wave|stripes|alpine|windows|ripple` with `color2=` and `scale=`. Photos: `texture="f.png", rough_tex=, bump_tex=, tscale=` (metres per tile).
9. **Budget.** Hero prop 3 to 5 materials, standard prop 1 to 2, modular piece 1, character 3 to 8. Reuse the same `mat(...)` arguments on every part that shares a look: a game merges them. Keep glass and emissive apart from opaque.
10. **For a game.** `--merge` joins parts to one mesh with colours in a small picture. Use it only for parts that never move.

## Recipe: a row of materials

Eight spheres to compare roughness and metal side by side. Copy the one you need.

```pipe
# Material row: roughness and metal at a glance
_s = sphere(0.45, segs=24, rings=12)
steel = _s | move(-4.2, 0, 0.5) | mat("steel", roughness=0.2)
brushed = _s | move(-3, 0, 0.5) | mat("brushed_steel", aniso=0.6, brush=spun)
gold = _s | move(-1.8, 0, 0.5) | mat("gold", roughness=0.15)
plastic = _s | move(-0.6, 0, 0.5) | mat("red_plastic", roughness=0.4)
rubber = _s | move(0.6, 0, 0.5) | mat("rubber", roughness=0.8)
ceramic = _s | move(1.8, 0, 0.5) | mat("ceramic", color="#e8e4da")
glass = _s | move(3, 0, 0.5) | mat("glass")
wood = _s | move(4.2, 0, 0.5) | mat("walnut", plank=0.1)
camera((0, -12, 3), (0, 0, 0.5), fov=36)
```

## Recipe: worn painted metal plate

Paint with wear and dirt on a steel plate: edges and crevices dirty, the flat stays cleaner.

```pipe
# Painted plate with wear and dirt
plate = box(1.4, 0.9, 0.04, z0=0) | bevel(all, 0.008, segs=2) | mat("paint", color="#2f6f9f", roughness=0.4, wear=0.5, dirt=0.6)
ribs = box(1.3, 0.04, 0.03, z0=0.04, at=[(0, y, 0) for y in (-0.25, 0, 0.25)]) | bevel(all, 0.005) | mat("steel", color="#6e6f72", roughness=0.5, wear=0.6, dirt=0.5)
bolts = cyl(0.025, 0.02, segs=6, z0=0.04, at=[(x, y, 0) for x in (-0.6, 0.6) for y in (-0.38, 0.38)]) | mat("steel", roughness=0.4, edge=(0.9, 0.8, 0.5))
camera((1.6, -1.8, 1.2), (0, 0, 0), fov=35)
```

## Recipe: night window with emissive lamps

A facade where each window shows a room behind it; `lit` makes the lamps glow.

```pipe
# Windows shader: floors/m, bay width, lit rooms
tower = box(2.4, 1.6, 7, z0=0) | mat("windows", scale=1/3.2, bay=2, lit=0.5, color="#bfb6a8", grime=0.3)
sign = box(1.0, 0.05, 0.3, z0=2.5, at=(0, -0.81, 0)) | mat("neon", color="#ffb04a", emission=4)
world(color=(0.01, 0.02, 0.05), strength=0.4)
light("area", at=(4, -6, 6), look=(0, 0, 3), power=300, size=3, color=(0.6, 0.7, 1))
camera((6, -9, 3.5), (0, 0, 3), fov=40)
```

## Checks

- `bob_build` reports no warnings and the part list names every material part.
- One `--preview`: compare highlights (metal reflects the sky) and edges (dirt where light is least).
- Props for UEFN: `bob_to_uefn(project)` keeps colour, metallic and roughness; shaders and photo maps become base colour only.
