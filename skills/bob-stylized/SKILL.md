---
name: bob-stylized
description: Stylized game art with Bob: exaggerated proportions, shape language, soft puffy forms, bold saturated palettes, painted-looking materials. Read with `bob` when the user wants cartoon, hand-painted, chibi or toy-like models.
metadata:
  label: Bob Stylized
  source_plugin_id: bob
---

# Stylized with Bob

Read `bob` first. Stylized art trades accuracy for readable shapes and a strong palette. Low triangle counts: [bob-low-poly](../bob-low-poly/SKILL.md). Lights: [bob-lighting](../bob-lighting/SKILL.md).

## Rules

1. **Shape language.** Circles are friendly, squares are stable, triangles are dangerous. Keep one language per character, faction or kit: round hero, square guard, spiky villain.
2. **Exaggerate.** Head 25 to 40 % of the height; big hands, eyes and weapons; thin tapered limbs; simple joints. Oversized doors and windows, thick trunks, leaning towers. Exaggerate verticality in forests and mountains.
3. **Palette.** 3 to 5 core colours plus neutrals. Background desaturated, foreground saturated; reserve the loudest colour for what the player can touch. Warm light, cool shadow: the key `(1, 0.93, 0.8)` and fill `(0.7, 0.8, 1)`.
4. **Soft and chunky.** Bevels 2 to 4 cm bigger than realistic (`bevel(all, 0.04, segs=3)`), `smooth(60)`, `round=0.03` on a material, puffy foliage from joined spheres, `remesh` then `smooth`. Sharp 90 degree edges are for the enemy.
5. **Paint, don't measure.** Flat or nearly flat roughness (0.6 to 0.9), no metal unless it's a shiny gold coin. Colour first: `mat(color="#e86a4c", roughness=0.8)`. `wear=0` for clean, spotless surfaces.
6. **Detail goes in the colour, not the geometry.** Stripes, patches and eyes are extra thin parts or `shader=stripes` and `shader=checker`, not micro bevels.
7. **Toon-ish light.** A strong sun, 2 to 3 bands of tone in the colour choice, a bright rim: `light("area", ...)` from behind. Emissive accents with `bloom`: `render(bloom=0.3)`.
8. **Silhouette test.** Flat shading and a single colour: the silhouette must say what it is.
9. **Vegetation** reads as puff or cloud shapes: join spheres of three sizes, never single leaves.
10. **Budget.** Stylized props 500 to 3,000 triangles, characters 3,000 to 8,000.

## Recipe: puffy tree

Joined spheres, rebuilt as one soft mesh, on a tapered trunk. One warm and one cool green for highlights.

```pipe
# Puffy tree 3.2 m, one canopy mesh
smooth(60)
trunk = tube([(0, 0, 0), (0.04, 0, 0.8), (0, 0.03, 1.6)], [0.22, 0.16, 0.1], segs=10) | mat("wood", color="#8a5a36", roughness=0.85)
canopy = join(sphere(0.9, at=(0, 0, 2.3)), sphere(0.65, at=(0.7, 0.1, 1.95)), sphere(0.65, at=(-0.7, -0.1, 2.0)), sphere(0.6, at=(0.1, 0.6, 2.8)), sphere(0.55, at=(-0.2, -0.55, 2.75))) | remesh(0.12) | smooth(60) | mat("leaf", color="#58b84e", roughness=0.85)
fruit = sphere(0.1, at=[(0.5, -0.78, 2.1), (-0.55, -0.7, 2.5), (0.75, 0.2, 2.5)]) | mat("plastic", color="#e8453c", roughness=0.5)
light("sun", dir=(-0.5, 0.6, -0.7), power=3, color=(1, 0.93, 0.8))
light("area", at=(2.5, 3, 3), look=(0, 0, 1.8), power=150, size=2, color=(0.7, 0.8, 1))
camera((5, -6, 2.8), (0, 0, 1.7), fov=35)
```

## Recipe: chunky toadstool house

A round house with an oversized door, a curved cap roof revolved from one profile, thick bevels and a saturated palette.

```pipe
# Toadstool house: 3 m wide, door 1.4 m (oversized on purpose)
smooth(50)
stem = revolve([(0, 0), (1.15, 0), (1.05, 0.5), (1.0, 1.5), (1.2, 2.2), (0, 2.2)], segs=28) | mat("clay", color="#f2e2c4", roughness=0.9)
cap = revolve([(0, 3.5), (0.8, 3.4), (1.7, 2.9), (2.0, 2.3), (1.9, 2.15), (1.2, 2.2), (0, 2.2)], segs=28) | mat("plastic", color="#e8453c", roughness=0.7)
spots = sphere(0.22, segs=10, rings=6, at=[(0.9, -1.0, 3.2), (-0.8, -1.2, 3.1), (0.1, -1.7, 2.7), (-1.5, 0.2, 2.8)]) | scale(1, 0.4, 1) | mat("plastic", color="#fff4e0", roughness=0.7)
door = box(0.9, 0.2, 1.4, z0=0, at=(0, -0.98, 0)) | bevel(vertical, 0.2, segs=4) | mat("wood", color="#7a4c2a", roughness=0.8)
window = sphere(0.28, segs=14, rings=8, at=(1.0, -0.62, 1.4)) | mat("glass", color="#a8e0ff")
camera((6, -7, 3.5), (0, 0, 1.8), fov=35)
```

## Checks

- Silhouette reads in one colour; shapes follow one language.
- The palette has at most 5 colours plus neutrals; the loudest one marks what is interactive.
- No warnings; parts `WT=ok`.
- One `--preview` in daylight; then one with the rim light only.
