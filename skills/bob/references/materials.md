---
description: "Read when you give parts a look: material presets, colours, metal and glass, wood, shaders, wear and dirt, texture files, fur"
metadata:
  label: "Bob materials"
---

# Materials

`mat("preset")` or `mat(color=(r,g,b), metallic=, roughness=)`. A part has **one** material: separate colours are separate parts.

Presets: `steel brushed_steel chrome aluminum gold brass copper glass water plastic rubber ceramic wood walnut marble concrete fabric neon leather skin brick clay leaf`. A colour word in the name tints it: `red_plastic`, `old_steel`.

- Colours are sRGB like CSS: `(r,g,b)` from 0 to 1, or `"#rrggbb"` in quotes.
- Extras: `transmission= ior= clearcoat= sheen= emissive=(r,g,b) emission=strength alpha= subsurface=`.
- Shaders: `shader="checker|noise|marble|wood|gradient|brick|voronoi|wave|stripes|alpine|windows|ripple"` with `color2=` and `scale=`.
- Age: `wear=0..1` smudges, `dirt=0..1` grime in crevices, `rough_var=`, `aniso=` for brushed metal, `plank=m` for wood boards.
- Round edges in shading only: `round=0.002`.
- Water: sink `mat("water", depth=1, shader="ripple", scale=3, bump=8)` a little into its basin so no faces coincide.
- Photo maps: `texture="f.png"`, `rough_tex=`, `bump_tex=`, `tscale=`. The files must be inside the project folder.
- Fur and grass: `part | mat(...) | fur(length=0.05, density=0.6)`, after `mat()`.

A painted prop and a worn metal one:

```pipe
barrel = cyl(0.3, 0.9, z0=0) | bevel(rim, 0.02, segs=2) | mat("steel", color="#3a5f8a", wear=0.6, dirt=0.4)
lamp = sphere(0.1, at=(0,0,1.2)) | mat("neon", emissive=(1,0.8,0.4), emission=4)
```

Glass over wood:

```pipe
table = box(1, 0.6, 0.04, z0=0.7) | mat("walnut")
top = box(0.9, 0.5, 0.01, z0=0.74) | mat("glass")
```

For games, keep the number of materials small: one per colour that matters, then see `uefn_export`.
