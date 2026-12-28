---
name: bob-lighting
description: Lighting a Bob scene: three-point studio, warm evening and night moods, light power in watts, sky and fog. Read with `bob` before any `bob_render` that has to look finished.
metadata:
  label: Bob Lighting
  source_plugin_id: bob
---

# Lighting with Bob

Read `bob` first. Bob renders with a path tracer: light behaves like light. Without any `light(...)` it uses studio lights and a ground, which is a fine start for a prop. Add your own for a mood. Materials: [bob-materials](../bob-materials/SKILL.md).

## Rules

1. **Three-point for objects.** Key about 45 degrees above and 30 degrees to the side, fill from the opposite side at 1/2 to 1/4 of the key, rim from behind for separation. Soft area lights (`size=1` to 2) look better than points.
2. **Watts and distance.** An area light needs about 10 W at 0.5 m from a small part, 40 W at 1 m, 300 W at 2 to 3 m, 1,000 W at 5 m. A sun is `power=3` along `dir=`. Keep lights outside solids. Lights set with `at=[...]` give each point the full power.
3. **Colour temperature.** Candle `(1, 0.57, 0.16)`, tungsten `(1, 0.72, 0.42)`, daylight `(1, 0.96, 0.9)`, overcast `(0.9, 0.95, 1)`, moonlight `(0.6, 0.7, 1)`. Warm key with a cool fill is the oldest trick that works.
4. **Every light has a source.** A visible lamp, a window, a sun. No flat ambient light: lower `world(strength=...)` instead and let the key do the work.
5. **Sky.** Outdoor: `world(physical=2, sun=(-0.5, -1, 0.35))` (low `z` is sunset). Studio backdrop or night: `world(color=(0.02, 0.03, 0.06), strength=0.5)`. HDRI strength 0.5 to 2: `world(hdri="f.hdr", rotation=deg)`.
6. **Fog for rays.** `fog(amount=0.02, height=m)` (or `world(fog=0.02)`): lamps and the sun then show beams. 0.01 to 0.1; above that it hides the scene.
7. **Glowing parts.** `mat("neon", color=..., emission=5)` lights its surroundings; emissive screens and signs need `emission` 2 to 6.
8. **Games read lighting differently.** A game engine does its own lights: only the materials and emissive parts travel in the GLB. Use this pack for the preview picture and for the look of the model.
9. **Exposure.** If the picture is flat or burnt, change the power, not the tonemap. `render(exposure=...)` for a last nudge, `tonemap=agx` for bright lights.
10. **Check.** One `--preview` per mood, then the final. `--fast` is a draft with no ray tracing; say so when you use it.

## One lamp, three moods

All three scenes use the same lamp: a revolved base, a conical shade, a glowing bulb.

### Studio: three-point

```pipe
# Lamp in a studio: key, fill at 1/4, rim
_base = revolve([(0, 0), (0.1, 0), (0.1, 0.03), (0.025, 0.08), (0.02, 0.4), (0, 0.4)], segs=32)
base = _base | mat("brass", roughness=0.35)
shade = revolve([(0.22, 0.4), (0.12, 0.62), (0.116, 0.62), (0.216, 0.4), (0.22, 0.4)], segs=32) | mat("fabric", color="#efe3c8", roughness=0.9)
bulb = sphere(0.03, at=(0, 0, 0.45)) | mat("neon", color="#fff0c8", emission=1.5)
light("area", at=(-1.6, -1.6, 1.8), look=(0, 0, 0.4), power=300, size=1.2, color=(1, 0.96, 0.9))
light("area", at=(1.8, -1.2, 0.9), look=(0, 0, 0.4), power=75, size=1.5, color=(0.9, 0.95, 1))
light("area", at=(0.5, 1.8, 1.5), look=(0, 0, 0.4), power=150, size=1)
camera((1.1, -1.4, 0.75), (0, 0, 0.35), fov=35)
```

### Warm evening: the lamp is the key

```pipe
# Lamp on at dusk: tungsten point light, cool window fill, low sky
_base = revolve([(0, 0), (0.1, 0), (0.1, 0.03), (0.025, 0.08), (0.02, 0.4), (0, 0.4)], segs=32)
base = _base | mat("brass", roughness=0.35)
shade = revolve([(0.22, 0.4), (0.12, 0.62), (0.116, 0.62), (0.216, 0.4), (0.22, 0.4)], segs=32) | mat("fabric", color="#efe3c8", roughness=0.9)
bulb = sphere(0.03, at=(0, 0, 0.45)) | mat("neon", color="#ffb766", emission=6)
wall = box(3, 0.05, 2, at=(0, 0.6, 1)) | mat("plaster", color="#c9b9a0", roughness=0.95)
table = box(1.2, 0.8, 0.04, z0=-0.04) | mat("walnut")
world(top=(0.08, 0.1, 0.25), horizon=(0.4, 0.3, 0.3), strength=0.4)
light("point", at=(0, 0, 0.53), power=40, color=(1, 0.72, 0.42))
light("area", at=(-2, -1.5, 1.4), look=(0, 0, 0.4), power=60, size=1.5, color=(0.6, 0.7, 1))
camera((1.1, -1.4, 0.75), (0, 0, 0.35), fov=35)
```

### Night: one lamp, fog, deep shadow

```pipe
# Lamp at night: nearly black sky, fog makes the light visible
_base = revolve([(0, 0), (0.1, 0), (0.1, 0.03), (0.025, 0.08), (0.02, 0.4), (0, 0.4)], segs=32)
base = _base | mat("brass", roughness=0.35)
shade = revolve([(0.22, 0.4), (0.12, 0.62), (0.116, 0.62), (0.216, 0.4), (0.22, 0.4)], segs=32) | mat("fabric", color="#efe3c8", roughness=0.9)
bulb = sphere(0.03, at=(0, 0, 0.45)) | mat("neon", color="#ffd9a0", emission=8)
world(color=(0.01, 0.015, 0.04), strength=0.3)
fog(amount=0.03, height=2)
light("point", at=(0, 0, 0.53), power=60, color=(1, 0.8, 0.5))
light("area", at=(2, 2, 3), look=(0, 0, 0.4), power=20, size=2, color=(0.45, 0.55, 1))
camera((1.1, -1.4, 0.6), (0, 0, 0.4), fov=35)
```

## Choosing

| Mood | Key | Fill | Sky | Use |
|---|---|---|---|---|
| Studio | area 300 W, neutral | area 75 W, cool | default | product, catalogue |
| Evening | lamp 40 W, tungsten | window 60 W, blue | dusk gradient | interiors, cosy |
| Night | lamp 60 W | moon 20 W, blue | black, fog 0.03 | horror, drama |
