---
name: bob-vehicles
description: Vehicles with Bob: cars, trucks, carts, with separate wheels, body, glass and lights. Dimensions, stance, parts with hinge pivots, LODs. Read with `bob` before modelling anything with wheels.
metadata:
  label: Bob Vehicles
  source_plugin_id: bob
---

# Vehicles with Bob

Read `bob` first. Vehicles are separate parts that a game moves: build them that way from the start.

## Rules

1. **Lock the block first.** Length, width, height, wheel size, ground clearance, before any panel detail. A car: 4.4 to 4.8 m long, 1.8 m wide, 1.4 to 1.6 m high, wheels 0.6 to 0.7 m across, clearance 0.12 to 0.18 m. Pickup 5.3 x 2.0 x 1.9 m. Bus 12 x 2.5 x 3.2 m. Kart 2.0 x 1.1 x 0.8 m.
2. **Axes.** Bob is Z up. Build the car pointing along +x, wheels on axis y (`axis=y`), left at +y. Check this in `bbox`.
3. **Silhouette order.** Cabin, wheelbase, mass distribution first. No interior detail before the outside reads. Wheel arches: `cut` a cylinder of 1.1 x the wheel's radius.
4. **Separate parts, separate materials.** body (paint), cabin (glass), lights (emissive), wheels (rubber), rims (metal). Each is a named part: 4 to 6 materials is normal for a car.
5. **Wheels are instances.** Make one wheel and place it with `inst(..., name="wheel")`, so a game can spin each. Pivot at the hub.
6. **Paint.** `mat("paint", color=..., clearcoat=1, roughness=0.25)`. Glass: `mat("glass")`. Lights: `mat("neon", emission=6)`.
7. **Panel gaps** 3 to 5 mm; only on a hero vehicle. A door is its own part with `pivot` at the hinge.
8. **Triangles.** Game car: LOD0 3,000 to 8,000, LOD1 about 30 % of that, LOD2 body wheels and glass only. Low poly: 800 to 2,500. Use `body_LOD1 = _b | decimate(0.3)` for LODs.
9. **Collision.** One convex box for the body, a cylinder per wheel: report the numbers of `bbox` to whoever builds it.

## Recipe: small car with wheels, glass and lights

Body block with arches, tapered cabin lofted between two outlines, wheels as instances.

```pipe
# Compact car 4.2 x 1.8 x 1.45 m, about 600 faces
flat()
_arches = cyl(0.4, 0.5, axis=y, segs=24, at=[(x, y, 0.34) for x in (-1.3, 1.3) for y in (-0.85, 0.85)])
body = box(4.2, 1.8, 0.7, z0=0.22) | bevel(vertical, 0.18, segs=3) | bevel(top_rim, 0.05, segs=2) | cut(_arches) | mat("paint", color="#b8322a", roughness=0.25, clearcoat=1)
cabin = loft([(0.9, rect2d(2.3, 1.62, at=(-0.2, 0), r=0.2)), (1.38, rect2d(1.6, 1.4, at=(-0.3, 0), r=0.25))]) | mat("glass")
roof = box(1.4, 1.36, 0.05, z0=1.38, at=(-0.3, 0, 0)) | bevel(all, 0.02, segs=2) | mat("paint", color="#b8322a", roughness=0.25, clearcoat=1)
lights = box(0.04, 0.3, 0.12, at=[(2.1, y, 0.62) for y in (-0.6, 0.6)]) | mat("neon", color="#ffe9a8", emission=5)
tail = box(0.04, 0.3, 0.1, at=[(-2.1, y, 0.64) for y in (-0.6, 0.6)]) | mat("neon", color="#ff2a1a", emission=3)
_wheel = cyl(0.33, 0.22, axis=y, segs=24) | add(cyl(0.2, 0.24, axis=y, segs=16)) | mat("rubber")
inst(_wheel, at=[(x, y, 0.33) for x in (-1.3, 1.3) for y in (-0.76, 0.76)], name="wheel")
camera((6.5, -5.5, 2.5), (0, 0, 0.7), fov=35)
```

## Recipe: LOD chain

Keep the full model in a helper and publish lower detail as extra parts named `_LODn` (game engines read the suffix).

```pipe
# Three LODs of one wheel
_hub = cyl(0.2, 0.24, axis=y, segs=24)
_tyre = torus(0.28, 0.11, segs=32, rings=12, axis=y)
_wheel = _tyre | add(_hub) | add(box(0.05, 0.25, 0.4, at=[(0, 0, 0)]) | radial(5, axis=y))
wheel_LOD0 = _wheel | mat("rubber")
wheel_LOD1 = _wheel | decimate(0.3) | mat("rubber")
wheel_LOD2 = cyl(0.33, 0.22, axis=y, segs=12) | mat("rubber")
camera((1.8, -2.2, 1.0), (0, 0, 0), fov=35)
```

## Checks

- Wheels: bottom of the tyre at z = 0 (`bbox` min z of a part with a wheel at `(x, y, 0.33)` and radius 0.33).
- The glass part must not coincide with the paint: where faces share a plane, the later part wins, so list glass after body.
- Look once with `bob_render(project, preview=true)` from 3/4 front.
