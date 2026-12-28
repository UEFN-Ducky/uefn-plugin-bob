---
name: bob-characters
description: Characters and creatures with Bob: proportions, one closed body mesh, a skeleton, walk and idle clips for games. Read with `bob` before modelling any figure, robot or animal that moves.
metadata:
  label: Bob Characters
  source_plugin_id: bob
---

# Characters with Bob

Read `bob` first, then `bob_spec("rig")` for `skeleton`, `pose`, `cycle`, `bind`. Proportions are in [proportions](references/proportions.md).

## Rules

1. **Block proportions first.** Heads tall: realistic adult 7.5 to 8, heroic 8 to 9, stylized 4 to 6 (head 25 to 40 % of the height). A Fortnite-sized figure is about 1.8 m tall. The eyes sit at half the head's height; the arms reach mid thigh; the elbows sit at the waist.
2. **Model around the skeleton at rest.** Make `rig = skeleton("biped", 1.8)`, `print(rig)` to read the joints, then build the body so limbs pass through those joints (feet 0.08 m up, knees 0.51, hips 0.90, shoulders 1.47). To fit a different body, give the joint: `skeleton("biped", 1.8, forearm_l=(0.36, 0, 1.13))`.
3. **One closed mesh to bind.** `bind(pose)` works best on one closed body: build limbs with `tube`, `join` them (no boolean), then `remesh(0.03)`. Every piece must overlap the next, or the result is several `pieces`. Fix until `pieces=1`.
4. **Separate parts stay separate.** Eyes, hats and weapons are their own parts with `bind(p, "head")` or a socket: `skeleton(..., add=[("weapon", head, tail, "hand_r", "socket")])`. Clothing and armour are separate parts with their own materials.
5. **Animation comes from `cycle`.** `cycle(rig, "walk")`, `run`, `idle` for biped and quadruped; `jump`, `turn`, `wave`, `attack` for a biped with `n` from 0 to 1; `flap` for a bird. For a game, put `clips("idle", "walk", "jump")` first in the script: the GLB then holds each clip by name. Feet are planted by `reach`, so they do not slide.
6. **Deformation.** Round the joints: tubes with a radius that shrinks at the knee and elbow. Even sized faces around the neck, shoulders and hips. Thin geometry tears: keep tube radii at 3 cm or more at the wrists and ankles.
7. **Triangles.** Game character 3,000 to 10,000, mobile or low poly 500 to 3,000. `body_LOD0 = _b | bind(p)`, `body_LOD1 = _b | decimate(0.3) | bind(p)`.
8. **Skin and materials.** Skin roughness 0.4 to 0.6 with `subsurface=0.2`; metal 0.3 to 0.5; cloth `mat("fabric")`. One material per part.
9. **To look at a still**, a script that has `clips(...)` renders every clip and may exceed memory: for a picture swap `cycle(rig, clip)` for `cycle(rig, "walk", 0.25)` (a quarter of a cycle) and drop the `clips` line.

## Recipe: walking robot with idle and walk clips

One remeshed body bound to the biped rig, glowing eyes bound to the head. `bob_build` gives a closed body with `pieces=1`; the GLB export carries both clips.

```pipe
# Robot 1.8 m, one body, clips idle and walk, about 3,000 faces
clips("idle", "walk")
rig = skeleton("biped", 1.8)
_legs = tube([(0.09, 0, 0.945), (0.094, -0.007, 0.513), (0.097, 0.011, 0.06)], [0.075, 0.06, 0.05], segs=12) | mirror(x)
_feet = box(0.11, 0.3, 0.07, at=(0.097, -0.05, 0.045)) | mirror(x)
_arms = tube([(0.08, 0, 1.45), (0.19, 0, 1.47), (0.405, 0.007, 1.217), (0.563, -0.018, 1.006)], 0.045, segs=12) | mirror(x)
_torso = tube([(0, 0, 0.95), (0, 0, 1.2), (0, 0, 1.45), (0, 0, 1.56)], [0.14, 0.18, 0.15, 0.07], segs=16)
_head = sphere(0.12, at=(0, 0, 1.64))
_body = join(_legs, _feet, _arms, _torso, _head) | remesh(0.03)
p = cycle(rig, clip)
body = _body | bind(p) | mat("steel", color="#8da2b5", roughness=0.4)
eyes = box(0.15, 0.03, 0.04, at=(0, -0.115, 1.65)) | bind(p, "head") | mat("neon", color="#2ee6ff", emission=5)
camera((3.2, -3.4, 1.6), (0, 0, 0.9), fov=35)
```

## Recipe: stylized hero without a rig

A 5 heads figure for a static prop or a statue: big head, tapered limbs, simple joints. `smooth` keeps it soft.

```pipe
# Stylized hero 1.7 m, 5 heads, about 1,500 faces
smooth(60)
_head = sphere(0.19, segs=20, rings=12, at=(0, 0, 1.52))
_neck = cyl(0.06, 0.1, z0=1.3, segs=12)
_torso = loft([(0.85, rect2d(0.3, 0.2, r=0.08)), (1.1, rect2d(0.34, 0.22, r=0.1)), (1.32, rect2d(0.44, 0.24, r=0.1))])
_arms = tube([(0.22, 0, 1.28), (0.3, 0, 1.0), (0.32, -0.04, 0.78)], [0.055, 0.05, 0.045], segs=10) | mirror(x)
_hands = sphere(0.06, at=(0.32, -0.05, 0.72)) | mirror(x)
_legs = tube([(0.1, 0, 0.88), (0.1, 0, 0.45), (0.1, 0, 0.1)], [0.085, 0.065, 0.055], segs=10) | mirror(x)
_boots = box(0.13, 0.3, 0.12, at=(0.1, -0.05, 0.06)) | bevel(all, 0.03, segs=2) | mirror(x)
skin = join(_head, _neck, _hands) | mat("skin", color="#e0ac84", roughness=0.5, subsurface=0.2)
shirt = join(_torso, _arms) | mat("fabric", color="#3b6ea5", roughness=0.8)
trousers = _legs | mat("fabric", color="#3a3a46", roughness=0.8)
boots = _boots | mat("leather", color="#5a3b22", roughness=0.6)
camera((2.6, -3.0, 1.2), (0, 0, 0.85), fov=35)
```

## Checks

- `body` is `pieces=1` and `WT=ok`; the eyes and other bound parts are their own parts.
- `bbox` height is the target (1.7 to 1.8 m); feet touch z = 0 in the idle clip.
- One render from 3/4 front at a walk pose, one from the side to see the silhouette.
