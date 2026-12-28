---
description: "Read for anything that moves: spinning and bouncing parts, paths, bones and poses, walk cycles, clips for a game, frames and videos"
metadata:
  label: "Bob rigs and animation"
---

# Moving things

`render(frames=N, fps=24)` runs the script once per frame with `t` (seconds), `frame`, `frames`, `fps`. A still has `t=0`.

- Turn: `rot(0,0,90*t)`. Move along a curve: `part | follow(path, t/3, bank=3)`.
- Values over time: `keys(t, [(0,v0),(0.5,v1),(2,v2,"in")], ease="smooth", loop=true)`. Easings: `smooth linear hold in out bounce spring`.
- Motion blur: `render(shutter=0.5)`.
- Pictures: a name ending in `.png` writes `f_0000.png ...`, `.gif` loops. A GLB has a clip of the frames.
- Each frame is a full render: try the fast mode or `bob_render(preview=true, frames=4)` first.

## Bones

```text
rig = skeleton("biped", 1.7)          # also "bird", "quadruped"
p = pose(rig, arm_l=(0,-60,0))        # degrees about the joint
p = cycle(rig, "walk", t)             # walk run idle; biped also jump turn wave attack
body = _body | bind(p)                # bends one closed mesh with automatic weights
clips("idle","walk","jump")           # first line, for games: the GLB has these clips by name
```

Model the body **around the skeleton at rest** (arms down, facing -y, left at +x). `remesh()` makes one closed mesh that binds well. Bind after every change of shape. Feet that must not slide: `reach(pose, "foot_l", point)`.

A spinning gear and a bouncing ball:

```pipe
render(frames=24, fps=24)
g = gear(12, module=0.01, h=0.02) | rot(0, 0, 360*t/1)
ball = sphere(0.05) | move(0.3, 0, keys(t, [(0,0.4),(0.5,0.05,"bounce"),(1,0.4)]))
```

A figure that waves:

```pipe
render(frames=12, fps=12)
rig = skeleton("biped", 1.7)
_body = join(tube([(0,0,0.9),(0,0,1.5)], [0.14,0.1]), sphere(0.11, at=(0,0,1.6))) | remesh(0.03)
w = sin(2*pi*t)
p = pose(rig, arm_l=(0,-60+20*w,0))
body = _body | bind(p) | mat("skin")
```

Game clips only play in the engine as named: keep names like `walk_loop` for Godot.
