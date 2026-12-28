---
description: "Read before you render a picture: lights and their power, sky and sun, camera, preview versus final, photo mode, fast drafts"
metadata:
  label: "Bob lighting, camera, renders"
---

# Lights, camera, pictures

Without any `light`, `camera` or `render` line Bob uses studio lights, a camera that frames all parts and a ground. Add them only when the picture needs it.

- `light("area"|"point"|"spot"|"sun", at=, look=|dir=, power=W, size=)`. Power is in watts and falls off with distance: about 10 W for an area light 0.5 m from a small part, 40 W at 1 m, 300 W at 2 to 3 m for a table, 1000 W at 5 m. A sun needs `power=3` and `dir=`. Keep lights outside solids.
- `camera(at, look, fov=40, aperture=, focus=)`.
- Outdoors: `world(physical=2, sun=(-0.5,-1,0.35))`; a low `z` of the sun is a sunset. `fog=`, `hdri="f.hdr"` (inside the project).
- `render(size=(w,h), spp=32, view=iso|front|back|left|right|top, ground=false, transparent=true)`.
- `photo()` is a photograph: depth of field on what `look=` points at, film tones, grain.

## Preview, then final

1. `bob_render(preview=true)`: 400 px, 8 samples, fast. Look with `view_image`.
2. Fix the worst thing. At most 3 to 5 passes.
3. The final: `bob_render` with `width`, `height`.
4. **Fast or draft wanted** (the person says quick, or it is a draft for a video): render with the fast mode and tell them so. Final or photoreal: leave it out.

A product shot:

```pipe
mug = cyl(0.045, 0.1, z0=0) | shell(0.004, open_top=true) | mat("ceramic", color="#d9e3ea")
light("area", at=(-0.4,-0.5,0.6), look=(0,0,0.05), power=40, size=0.3)
light("area", at=(0.5,-0.2,0.3), look=(0,0,0.05), power=10, size=0.2)
camera((0.25,-0.3,0.2), (0,0,0.05), fov=35)
render(size=(800,600), spp=32)
```

A sunset scene:

```pipe
ball = sphere(0.5, at=(0,0,0.5)) | mat("copper")
world(physical=2, sun=(-0.5,-1,0.15))
camera((3,-3,1.2), (0,0,0.5), fov=40)
```

Every picture you make: say what you check (silhouette, proportions, floating parts) and fix one thing.
